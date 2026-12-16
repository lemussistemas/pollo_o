import calendar
import hashlib
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.permissions import validar_no_auto_aprobacion
from libros.motor_contable import (
    ZERO,
    _d2,
    contabilizar_baja_activo_fijo,
    contabilizar_depreciacion_mensual,
)

from .models import (
    ActivoFijo,
    BajaActivoFijo,
    DepreciacionMensual,
    EstadoActivoFijo,
    EstadoBajaActivo,
)


def _validar_periodo(anio: int, mes: int):
    if anio < 2000 or anio > 2100:
        raise ValidationError({"anio": "El año debe estar entre 2000 y 2100."})
    if mes < 1 or mes > 12:
        raise ValidationError({"mes": "El mes debe estar entre 1 y 12."})


def ejecutar_depreciacion_mensual(anio: int, mes: int, usuario=None) -> dict:
    """
    Calcula y contabiliza en línea recta la depreciación mensual de todos los activos
    vigentes hasta el último día del mes indicado. Es idempotente por (activo, anio, mes).
    """
    _validar_periodo(anio, mes)
    ultimo_dia_mes = date(anio, mes, calendar.monthrange(anio, mes)[1])

    with transaction.atomic():
        activos = list(
            ActivoFijo.objects.select_for_update()
            .select_related(
                "categoria",
                "categoria__cuenta_gasto_depreciacion",
                "categoria__cuenta_depreciacion_acumulada",
            )
            .filter(estado=EstadoActivoFijo.ACTIVO, fecha_adquisicion__lte=ultimo_dia_mes)
            .order_by("id")
        )

        ya_depreciados_ids = set(
            DepreciacionMensual.objects.filter(anio=anio, mes=mes, activo_id__in=[a.id for a in activos])
            .values_list("activo_id", flat=True)
        )

        por_depreciar = []
        omitidos_ya_depreciados = 0
        omitidos_depreciados_total = 0

        for activo in activos:
            if activo.id in ya_depreciados_ids:
                omitidos_ya_depreciados += 1
                continue

            costo = _d2(activo.costo_adquisicion)
            residual = _d2(activo.valor_residual)
            dep_acum = _d2(activo.depreciacion_acumulada)
            base_depreciable = max(ZERO, costo - residual)
            restante = max(ZERO, base_depreciable - dep_acum)

            if restante <= ZERO or activo.vida_util_meses <= 0:
                omitidos_depreciados_total += 1
                continue

            cuota = (base_depreciable / Decimal(activo.vida_util_meses)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            monto = min(cuota, restante)
            if monto <= ZERO:
                omitidos_depreciados_total += 1
                continue

            por_depreciar.append((activo, monto))

        if not por_depreciar:
            return {
                "anio": anio,
                "mes": mes,
                "fecha_contable": ultimo_dia_mes.isoformat(),
                "procesados": 0,
                "omitidos_ya_depreciados": omitidos_ya_depreciados,
                "omitidos_depreciados_total": omitidos_depreciados_total,
                "total_depreciado": "0.00",
                "partida_id": None,
                "partida_numero": None,
                "detalle": [],
            }

        ids_str = ",".join(str(a.id) for a, _ in por_depreciar)
        hash_corto = hashlib.sha256(ids_str.encode("utf-8")).hexdigest()[:12]
        clave_unica = f"depreciacion_activos:{anio}-{mes:02d}:{hash_corto}"

        partida = contabilizar_depreciacion_mensual(
            anio=anio,
            mes=mes,
            fecha=ultimo_dia_mes,
            items=por_depreciar,
            usuario=usuario,
            clave_unica=clave_unica,
        )

        total_depreciado = ZERO
        detalle = []
        ejecutor = usuario if getattr(usuario, "is_authenticated", False) else None

        for activo, monto in por_depreciar:
            nueva_dep = _d2(_d2(activo.depreciacion_acumulada) + monto)
            nuevo_valor_libros = max(ZERO, _d2(_d2(activo.costo_adquisicion) - nueva_dep))
            activo.depreciacion_acumulada = nueva_dep
            activo.valor_en_libros = nuevo_valor_libros
            activo.save(update_fields=["depreciacion_acumulada", "valor_en_libros", "actualizado_en"])

            DepreciacionMensual.objects.create(
                activo=activo,
                anio=anio,
                mes=mes,
                monto_depreciado=monto,
                partida_contable=partida,
                ejecutado_por=ejecutor,
            )

            total_depreciado += monto
            detalle.append(
                {
                    "activo_id": activo.id,
                    "codigo": activo.codigo,
                    "nombre": activo.nombre,
                    "monto_depreciado": f"{monto:.2f}",
                    "depreciacion_acumulada": f"{nueva_dep:.2f}",
                    "valor_en_libros": f"{nuevo_valor_libros:.2f}",
                }
            )

        return {
            "anio": anio,
            "mes": mes,
            "fecha_contable": ultimo_dia_mes.isoformat(),
            "procesados": len(por_depreciar),
            "omitidos_ya_depreciados": omitidos_ya_depreciados,
            "omitidos_depreciados_total": omitidos_depreciados_total,
            "total_depreciado": f"{_d2(total_depreciado):.2f}",
            "partida_id": partida.id if partida else None,
            "partida_numero": partida.numero if partida else None,
            "detalle": detalle,
        }


def solicitar_baja_activo(
    *,
    activo: ActivoFijo,
    fecha: date,
    motivo: str,
    valor_venta=None,
    usuario=None,
) -> BajaActivoFijo:
    motivo_limpio = (motivo or "").strip()
    if not motivo_limpio:
        raise ValidationError({"motivo": "Debe indicar el motivo de la baja del activo."})

    if activo.estado != EstadoActivoFijo.ACTIVO:
        raise ValidationError({"activo": "Solo se pueden dar de baja activos en estado Activo."})

    if BajaActivoFijo.objects.filter(
        activo=activo, estado__in=[EstadoBajaActivo.PENDIENTE, EstadoBajaActivo.APROBADA]
    ).exists():
        raise ValidationError(
            {"activo": "Este activo ya tiene una solicitud de baja pendiente o aprobada."}
        )

    venta_d = None
    if valor_venta is not None and str(valor_venta).strip() != "":
        venta_d = _d2(valor_venta)
        if venta_d < ZERO:
            raise ValidationError({"valor_venta": "El valor de venta no puede ser negativo."})

    valor_libros = max(ZERO, _d2(_d2(activo.costo_adquisicion) - _d2(activo.depreciacion_acumulada)))
    ganancia_perdida = _d2((venta_d if venta_d is not None else ZERO) - valor_libros)

    return BajaActivoFijo.objects.create(
        activo=activo,
        fecha=fecha,
        motivo=motivo_limpio,
        valor_venta=venta_d,
        ganancia_perdida=ganancia_perdida,
        estado=EstadoBajaActivo.PENDIENTE,
        solicitado_por=usuario if getattr(usuario, "is_authenticated", False) else None,
    )


def aprobar_baja_activo(
    *,
    baja: BajaActivoFijo,
    usuario,
    modo_emergencia: bool = False,
    motivo_emergencia: str = "",
) -> BajaActivoFijo:
    validar_no_auto_aprobacion(
        baja.solicitado_por_id,
        usuario,
        entidad="baja de activo fijo",
        emergencia_flag=modo_emergencia,
        motivo_emergencia=motivo_emergencia,
    )

    with transaction.atomic():
        baja_locked = (
            BajaActivoFijo.objects.select_for_update()
            .select_related(
                "activo",
                "activo__categoria",
                "activo__categoria__cuenta_activo",
                "activo__categoria__cuenta_depreciacion_acumulada",
            )
            .get(pk=baja.pk)
        )
        activo = ActivoFijo.objects.select_for_update().get(pk=baja_locked.activo_id)

        if baja_locked.estado != EstadoBajaActivo.PENDIENTE:
            raise ValidationError({"estado": "Solo se pueden aprobar bajas en estado Pendiente."})
        if activo.estado != EstadoActivoFijo.ACTIVO:
            raise ValidationError({"activo": "El activo ya no se encuentra vigente."})

        costo = _d2(activo.costo_adquisicion)
        dep_acum = _d2(activo.depreciacion_acumulada)
        valor_libros = max(ZERO, _d2(costo - dep_acum))
        valor_venta = _d2(baja_locked.valor_venta) if baja_locked.valor_venta is not None else ZERO
        ganancia_perdida = _d2(valor_venta - valor_libros)

        baja_locked.ganancia_perdida = ganancia_perdida
        baja_locked.aprobado_por = usuario
        baja_locked.aprobado_en = timezone.now()

        partida = contabilizar_baja_activo_fijo(
            baja_locked,
            costo=costo,
            depreciacion_acumulada=dep_acum,
            valor_venta=valor_venta,
            ganancia_perdida=ganancia_perdida,
            usuario=usuario,
        )

        baja_locked.estado = EstadoBajaActivo.APROBADA
        baja_locked.partida_contable = partida
        baja_locked.save(
            update_fields=[
                "estado",
                "ganancia_perdida",
                "aprobado_por",
                "aprobado_en",
                "partida_contable",
                "actualizado_en",
            ]
        )

        activo.estado = (
            EstadoActivoFijo.VENDIDO if valor_venta > ZERO else EstadoActivoFijo.DADO_DE_BAJA
        )
        activo.valor_en_libros = ZERO
        activo.save(update_fields=["estado", "valor_en_libros", "actualizado_en"])

        return baja_locked
