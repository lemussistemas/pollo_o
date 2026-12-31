from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria, verificar_no_duplicado
from accounts.permissions import validar_no_auto_aprobacion
from clientes.models import Cliente, PuntoVenta
from config.file_validation import COMPROBANTE_EXTENSIONS, validate_uploaded_file
from libros.accounting import registrar_trazabilidad
from libros.models import CuentaContable

from .billetes import (
    alertas_sencillo_globales,
    alertas_sencillo_turno,
    aplicar_movimiento_desglose,
    normalizar_desglose,
    tiene_desglose,
    total_desglose,
    umbrales_para_punto,
)
from .models import (
    DENOMINACIONES_BILLETES,
    BancoHonduras,
    CuentaBancaria,
    EstadoFactura,
    EstadoNota,
    EstadoTurnoCaja,
    Factura,
    FormaPago,
    MonedaCuenta,
    MovimientoCaja,
    Pago,
    TurnoCaja,
    UmbralDenominacion,
)


def _d2(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Monto inválido: {val}"}) from exc


def _totales_turno(turno):
    movs = list(turno.movimientos.all())
    ing_efectivo = sum(
        (m.monto for m in movs if m.tipo in ("ingreso_venta", "abono_cxc") and m.forma == FormaPago.EFECTIVO),
        Decimal("0.00"),
    )
    ing_transfer = sum(
        (
            m.monto
            for m in movs
            if m.tipo in ("ingreso_venta", "abono_cxc")
            and m.forma == FormaPago.TRANSFERENCIA
            and (m.factura_id is None or m.factura.estado == EstadoFactura.VIGENTE)
        ),
        Decimal("0.00"),
    )
    egresos_ef = sum((m.monto for m in movs if m.tipo == "egreso" and m.forma == FormaPago.EFECTIVO), Decimal("0.00"))
    esperado_ef = turno.monto_inicial + ing_efectivo - egresos_ef
    return ing_efectivo, ing_transfer, egresos_ef, esperado_ef


_MEDIOS_CAJA = (
    FormaPago.EFECTIVO,
    FormaPago.TRANSFERENCIA,
    FormaPago.DEPOSITO,
    FormaPago.VOUCHER,
    FormaPago.CHEQUE,
)


def resumen_medios_y_cuentas_pagos(items):
    """Agrupa ingresos por medio de pago y por cuenta bancaria del depósito."""
    medios = {m: Decimal("0.00") for m in _MEDIOS_CAJA}
    cuentas_map = {}
    bancos_labels = dict(BancoHonduras.choices)

    for forma, monto, banco, cuenta_bancaria in items:
        monto_d = Decimal(str(monto or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if forma in medios:
            medios[forma] += monto_d
        if forma == FormaPago.EFECTIVO:
            continue

        if cuenta_bancaria is not None:
            key = ("cb", cuenta_bancaria.id)
            if key not in cuentas_map:
                cuentas_map[key] = {
                    "cuenta_bancaria_id": cuenta_bancaria.id,
                    "nombre": cuenta_bancaria.nombre,
                    "banco": cuenta_bancaria.banco,
                    "numero_cuenta": cuenta_bancaria.numero_cuenta,
                    "total": Decimal("0.00"),
                    "cantidad_pagos": 0,
                }
        elif (banco or "").strip():
            banco_code = banco.strip()
            key = ("banco", banco_code)
            if key not in cuentas_map:
                label = bancos_labels.get(banco_code, banco_code)
                cuentas_map[key] = {
                    "cuenta_bancaria_id": None,
                    "nombre": f"Sin cuenta específica ({label})",
                    "banco": banco_code,
                    "numero_cuenta": "",
                    "total": Decimal("0.00"),
                    "cantidad_pagos": 0,
                }
        else:
            key = ("sin_cuenta", "")
            if key not in cuentas_map:
                cuentas_map[key] = {
                    "cuenta_bancaria_id": None,
                    "nombre": "Sin cuenta especificada",
                    "banco": "",
                    "numero_cuenta": "",
                    "total": Decimal("0.00"),
                    "cantidad_pagos": 0,
                }

        cuentas_map[key]["total"] += monto_d
        cuentas_map[key]["cantidad_pagos"] += 1

    desglose_medios = {k: f"{v:.2f}" for k, v in medios.items()}
    ingresos_por_cuenta = [
        {
            **row,
            "total": f"{row['total']:.2f}",
        }
        for _k, row in sorted(
            cuentas_map.items(),
            key=lambda kv: (kv[1]["cuenta_bancaria_id"] is None, kv[1]["nombre"]),
        )
    ]
    return desglose_medios, ingresos_por_cuenta


def _desglose_turno(turno):
    items = []
    for m in turno.movimientos.all():
        if m.tipo not in ("ingreso_venta", "abono_cxc"):
            continue
        if m.factura_id is not None and m.factura.estado != EstadoFactura.VIGENTE:
            continue
        pago = getattr(m, "pago", None)
        if pago is None and m.factura_id is not None and m.forma != FormaPago.EFECTIVO:
            pago = (
                Pago.objects.select_related("cuenta_bancaria")
                .filter(factura_id=m.factura_id, forma=m.forma, monto=m.monto)
                .order_by("id")
                .first()
            )
        items.append(
            (
                m.forma,
                m.monto,
                pago.banco if pago is not None else "",
                pago.cuenta_bancaria if pago is not None else None,
            )
        )
    return resumen_medios_y_cuentas_pagos(items)


def _serializar_turno(turno):
    ing_ef, ing_tr, egr_ef, esp_ef = _totales_turno(turno)
    desglose_medios, ingresos_por_cuenta = _desglose_turno(turno)
    desglose_ini = normalizar_desglose(turno.desglose_inicial)
    desglose_act = normalizar_desglose(turno.desglose_actual)
    desglose_cie = normalizar_desglose(turno.desglose_cierre) if turno.desglose_cierre else None
    alertas = alertas_sencillo_turno(turno)
    return {
        "id": turno.id,
        "punto_id": turno.punto_id,
        "punto_nombre": turno.punto.name,
        "estado": turno.estado,
        "estado_label": turno.get_estado_display(),
        "usuario_apertura": turno.usuario_apertura.get_full_name().strip() or turno.usuario_apertura.username,
        "fecha_apertura": turno.fecha_apertura.isoformat(),
        "monto_inicial": f"{turno.monto_inicial:.2f}",
        "desglose_inicial": desglose_ini,
        "desglose_actual": desglose_act,
        "desglose_actual_total": f"{total_desglose(desglose_act):.2f}",
        "desglose_cierre": desglose_cie,
        "umbrales": umbrales_para_punto(turno.punto_id),
        "alertas_sencillo": alertas,
        "tiene_alerta_sencillo": len(alertas) > 0,
        "ingresos_efectivo": f"{ing_ef:.2f}",
        "egresos_efectivo": f"{egr_ef:.2f}",
        "efectivo_esperado": f"{(turno.efectivo_esperado if turno.estado in (EstadoTurnoCaja.CERRADA, EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE) else esp_ef):.2f}",
        "efectivo_contado": f"{turno.efectivo_contado:.2f}" if turno.efectivo_contado is not None else None,
        "transferencias_verificadas": f"{(turno.transferencias_verificadas if turno.estado in (EstadoTurnoCaja.CERRADA, EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE) else ing_tr):.2f}",
        "desglose_medios": desglose_medios,
        "ingresos_por_cuenta": ingresos_por_cuenta,
        "diferencia_efectivo": f"{turno.diferencia_efectivo:.2f}",
        "mantener_abierto_siguiente_dia": turno.mantener_abierto_siguiente_dia,
        "cierre_automatico": turno.cierre_automatico,
        "usuario_cierre": (
            (turno.usuario_cierre.get_full_name().strip() or turno.usuario_cierre.username)
            if turno.usuario_cierre_id
            else ""
        ),
        "fecha_cierre": turno.fecha_cierre.isoformat() if turno.fecha_cierre else None,
        "notas_cierre": turno.notas_cierre,
        "movimientos": [
            {
                "id": m.id,
                "tipo": m.tipo,
                "tipo_label": m.get_tipo_display(),
                "forma": m.forma,
                "monto": f"{m.monto:.2f}",
                "desglose_entrada": m.desglose_entrada or {},
                "desglose_salida": m.desglose_salida or {},
                "referencia": m.referencia,
                "nota": m.nota,
                "creado_en": m.creado_en.isoformat(),
            }
            for m in turno.movimientos.all()[:30]
        ],
    }


def _es_gerencia_o_admin(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia"))


def _es_gerencia_o_contabilidad(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


def _puede_ver_caja(user):
    if user.has_access("caja.ver"):
        return True
    role_code = getattr(getattr(user, "role", None), "code", "")
    if user.is_superuser or role_code in ("admin", "gerencia", "contador"):
        return True
    return role_code == "facturacion" and "caja.ver" not in user.access_map()


def _puede_operar_caja(user):
    if user.has_access("caja.operar", "operate"):
        return True
    role_code = getattr(getattr(user, "role", None), "code", "")
    if user.is_superuser or role_code in ("admin", "gerencia"):
        return True
    return role_code == "facturacion" and "caja.operar" not in user.access_map()


class TurnoCajaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_caja(request.user):
            raise PermissionDenied("No tienes permiso para acceder a Caja y Cuentas por Cobrar.")
        from libros.cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(request.user)
        from accounts.permissions import filtrar_queryset_por_punto_venta

        turnos = filtrar_queryset_por_punto_venta(
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .order_by("-fecha_apertura", "-id"),
            request.user,
            "punto_id",
        )[:30]
        puntos_qs = filtrar_queryset_por_punto_venta(PuntoVenta.objects.filter(activo=True), request.user, "id")
        puntos = [{"id": p.id, "code": p.code, "name": p.name} for p in puntos_qs]
        return Response(
            {
                "denominaciones": list(DENOMINACIONES_BILLETES),
                "umbrales_globales": umbrales_para_punto(None),
                "alertas_globales": alertas_sencillo_globales(),
                "puntos": puntos,
                "turnos": [_serializar_turno(t) for t in turnos],
            }
        )

    def post(self, request):
        if not _puede_operar_caja(request.user):
            raise PermissionDenied("No tienes permiso para abrir caja.")
        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        from accounts.permissions import validar_acceso_punto_venta

        validar_acceso_punto_venta(request.user, punto.id, operar=True)

        raw_desglose = request.data.get("desglose_inicial")
        desglose = normalizar_desglose(raw_desglose)
        if tiene_desglose(raw_desglose):
            monto_inicial = total_desglose(desglose)
        else:
            monto_inicial = _d2(request.data.get("monto_inicial") or "0.00")

        if monto_inicial < 0:
            raise ValidationError({"monto_inicial": "El fondo inicial no puede ser negativo."})

        from libros.cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(request.user)

        try:
            with transaction.atomic():
                if TurnoCaja.objects.select_for_update().filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).exists():
                    raise ValidationError({"detail": f"Ya existe una caja abierta en {punto.name}. Ciérrala antes de abrir un nuevo turno."})
                if TurnoCaja.objects.select_for_update().filter(
                    punto=punto, estado=EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE
                ).exists():
                    raise ValidationError(
                        {
                            "detail": (
                                f"Existe un turno con cierre automático pendiente de arqueo/conciliación en {punto.name}. "
                                "Concílialo antes de abrir un nuevo turno."
                            )
                        }
                    )
                turno = TurnoCaja.objects.create(
                    punto=punto,
                    usuario_apertura=request.user,
                    monto_inicial=monto_inicial,
                    desglose_inicial=desglose,
                    desglose_actual=dict(desglose),
                    estado=EstadoTurnoCaja.ABIERTA,
                    mantener_abierto_siguiente_dia=bool(request.data.get("mantener_abierto_siguiente_dia", False)),
                )
                registrar_trazabilidad(
                    usuario=request.user,
                    modulo="caja",
                    accion="apertura_caja",
                    referencia=f"CAJA-{turno.id}",
                    detalle=f"Apertura de caja en {punto.name} con fondo inicial de L {monto_inicial:.2f}.",
                    datos_nuevos={"turno_id": turno.id, "punto": punto.name, "monto_inicial": f"{monto_inicial:.2f}"},
                )
                registrar_auditoria(
                    usuario=request.user,
                    modulo="CAJA",
                    accion="CAJA_ABIERTA",
                    detalle=f"Apertura de caja en {punto.name} con fondo inicial L {monto_inicial:.2f}.",
                    referencia=f"CAJA-{turno.id}",
                    monto=monto_inicial,
                    origen="WEB",
                )
        except IntegrityError as exc:
            raise ValidationError({"detail": f"Ya existe una caja abierta en {punto.name}. Ciérrala antes de abrir un nuevo turno."}) from exc

        try:
            from libros.cierre_diario_views import asegurar_fotografia_apertura

            asegurar_fotografia_apertura(timezone.localdate(), request.user)
        except Exception:
            pass

        turno = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .get(pk=turno.pk)
        )
        return Response({"turno": _serializar_turno(turno)}, status=status.HTTP_201_CREATED)


class TurnoCajaEgresoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_caja(request.user):
            raise PermissionDenied("No tienes permiso para registrar egresos de caja.")
        raw_salida = request.data.get("desglose_salida")
        desglose_salida = normalizar_desglose(raw_salida) if tiene_desglose(raw_salida) else {}
        if desglose_salida:
            monto = total_desglose(desglose_salida)
        else:
            monto = _d2(request.data.get("monto"))
        if monto <= 0:
            raise ValidationError({"monto": "El egreso debe ser mayor que cero."})
        nota = (request.data.get("nota") or "").strip()
        if len(nota) < 3:
            raise ValidationError({"nota": "Indica el motivo del egreso."})

        idem = request.headers.get("Idempotency-Key") or request.data.get("idempotency_key") or ""
        verificar_no_duplicado(
            scope="caja_egreso",
            usuario_id=request.user.id,
            firma=f"{pk}:{monto}:{nota}",
            idempotency_key=str(idem),
        )

        with transaction.atomic():
            turno = get_object_or_404(TurnoCaja.objects.select_for_update().prefetch_related("movimientos"), pk=pk)
            if turno.estado != EstadoTurnoCaja.ABIERTA:
                raise ValidationError({"detail": "Esta caja ya está cerrada."})
            _ing_ef, _ing_tr, _egr_ef, efectivo_disponible = _totales_turno(turno)
            if monto > efectivo_disponible:
                raise ValidationError(
                    {
                        "monto": (
                            f"El egreso (L {monto:.2f}) excede el efectivo disponible en el turno "
                            f"(L {efectivo_disponible:.2f})."
                        )
                    }
                )
            if desglose_salida:
                turno.desglose_actual = aplicar_movimiento_desglose(turno.desglose_actual, salida=desglose_salida)
                turno.save(update_fields=["desglose_actual"])
            MovimientoCaja.objects.create(
                turno=turno,
                tipo="egreso",
                forma=FormaPago.EFECTIVO,
                monto=monto,
                desglose_salida=desglose_salida,
                referencia=(request.data.get("referencia") or "").strip()[:80],
                nota=nota[:200],
                creado_por=request.user,
            )
            registrar_trazabilidad(
                usuario=request.user,
                modulo="caja",
                accion="egreso_caja",
                referencia=f"CAJA-{turno.id}",
                detalle=f"Egreso de efectivo por L {monto:.2f} en {turno.punto.name}: {nota}",
                datos_nuevos={"turno_id": turno.id, "punto": turno.punto.name, "monto": f"{monto:.2f}"},
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA",
                accion="EGRESO_CAJA",
                detalle=f"Egreso en {turno.punto.name}: {nota}",
                referencia=f"CAJA-{turno.id}",
                monto=monto,
                origen="WEB",
            )
        turno = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .get(pk=pk)
        )
        return Response({"turno": _serializar_turno(turno)}, status=status.HTTP_201_CREATED)


class TurnoCajaCambioView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_caja(request.user):
            raise PermissionDenied("No tienes permiso para ajustar billetes en caja.")
        raw_ent = request.data.get("desglose_entrada")
        raw_sal = request.data.get("desglose_salida")
        ent = normalizar_desglose(raw_ent) if tiene_desglose(raw_ent) else {}
        sal = normalizar_desglose(raw_sal) if tiene_desglose(raw_sal) else {}
        if not ent and not sal:
            raise ValidationError({"detail": "Indica los billetes que entran y/o salen para el cambio."})
        tot_ent = total_desglose(ent) if ent else Decimal("0.00")
        tot_sal = total_desglose(sal) if sal else Decimal("0.00")
        if tot_ent != tot_sal:
            raise ValidationError(
                {
                    "detail": (
                        f"El cambio de sencillo debe cuadrar en monto exacto "
                        f"(entran L {tot_ent:.2f}, salen L {tot_sal:.2f})."
                    )
                }
            )
        nota = (request.data.get("nota") or "Cambio / reposición de sencillo").strip()[:200]
        with transaction.atomic():
            turno = get_object_or_404(TurnoCaja.objects.select_for_update(), pk=pk)
            if turno.estado != EstadoTurnoCaja.ABIERTA:
                raise ValidationError({"detail": "Esta caja ya está cerrada."})
            turno.desglose_actual = aplicar_movimiento_desglose(turno.desglose_actual, entrada=ent, salida=sal)
            turno.save(update_fields=["desglose_actual"])
            MovimientoCaja.objects.create(
                turno=turno,
                tipo="ajuste_cambio",
                forma=FormaPago.EFECTIVO,
                monto=Decimal("0.00"),
                desglose_entrada=ent,
                desglose_salida=sal,
                nota=nota,
                creado_por=request.user,
            )
        turno = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .get(pk=pk)
        )
        return Response({"turno": _serializar_turno(turno)})


class TurnoCajaCerrarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_caja(request.user):
            raise PermissionDenied("No tienes permiso para cerrar caja.")
        raw_cierre = request.data.get("desglose_cierre")
        desglose_cierre = normalizar_desglose(raw_cierre) if tiene_desglose(raw_cierre) else None
        if desglose_cierre is not None:
            efectivo_contado = total_desglose(desglose_cierre)
        else:
            efectivo_contado = _d2(request.data.get("efectivo_contado"))
        if efectivo_contado < 0:
            raise ValidationError({"efectivo_contado": "El efectivo contado no puede ser negativo."})

        with transaction.atomic():
            turno = get_object_or_404(TurnoCaja.objects.select_for_update().prefetch_related("movimientos"), pk=pk)
            if turno.estado != EstadoTurnoCaja.ABIERTA:
                raise ValidationError({"detail": "Este turno de caja ya fue cerrado."})
            _ing_ef, ing_tr, _egr_ef, esp_ef = _totales_turno(turno)
            turno.efectivo_esperado = esp_ef
            turno.efectivo_contado = efectivo_contado
            turno.desglose_cierre = desglose_cierre
            if desglose_cierre is not None:
                turno.desglose_actual = desglose_cierre
            turno.transferencias_verificadas = ing_tr
            turno.diferencia_efectivo = efectivo_contado - esp_ef
            turno.estado = EstadoTurnoCaja.CERRADA
            turno.usuario_cierre = request.user
            turno.fecha_cierre = timezone.now()
            turno.notas_cierre = (request.data.get("notas_cierre") or "").strip()
            turno.save(
                update_fields=[
                    "efectivo_esperado",
                    "efectivo_contado",
                    "desglose_cierre",
                    "desglose_actual",
                    "transferencias_verificadas",
                    "diferencia_efectivo",
                    "estado",
                    "usuario_cierre",
                    "fecha_cierre",
                    "notas_cierre",
                ]
            )
            registrar_trazabilidad(
                usuario=request.user,
                modulo="caja",
                accion="cierre_caja",
                referencia=f"CAJA-{turno.id}",
                detalle=(
                    f"Cierre de caja en {turno.punto.name}. Esperado: L {esp_ef:.2f}, "
                    f"Contado: L {efectivo_contado:.2f}, Diferencia: L {turno.diferencia_efectivo:.2f}."
                ),
                datos_nuevos={
                    "turno_id": turno.id,
                    "punto": turno.punto.name,
                    "esperado": f"{esp_ef:.2f}",
                    "contado": f"{efectivo_contado:.2f}",
                    "diferencia": f"{turno.diferencia_efectivo:.2f}",
                },
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA",
                accion="CAJA_CERRADA",
                detalle=(
                    f"Cierre de caja en {turno.punto.name}. Contado L {efectivo_contado:.2f}, "
                    f"Dif L {turno.diferencia_efectivo:.2f}."
                ),
                referencia=f"CAJA-{turno.id}",
                monto=efectivo_contado,
                origen="WEB",
            )
        turno = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .get(pk=pk)
        )
        return Response({"turno": _serializar_turno(turno)})


class TurnoCajaMantenerAbiertoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not (
            _es_gerencia_o_contabilidad(request.user)
            or _puede_operar_caja(request.user)
        ):
            raise PermissionDenied("No tienes permiso para configurar esta excepción en caja.")
        turno = get_object_or_404(TurnoCaja, pk=pk)
        if turno.estado != EstadoTurnoCaja.ABIERTA:
            raise ValidationError({"detail": "Solo se puede configurar en cajas abiertas."})
        mantener = bool(request.data.get("mantener_abierto_siguiente_dia", True))
        turno.mantener_abierto_siguiente_dia = mantener
        turno.save(update_fields=["mantener_abierto_siguiente_dia"])
        obs = (
            f"Excepción activada en {turno.punto.name}: mantener caja abierta al siguiente día."
            if mantener
            else f"Excepción desactivada en {turno.punto.name}: sujeta a cierre automático."
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="CAJA",
            accion="CAJA_EXCEPCION_CIERRE_AUTO",
            detalle=obs,
            referencia=f"CAJA-{turno.id}",
            origen="WEB",
        )
        turno = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .get(pk=pk)
        )
        return Response({"turno": _serializar_turno(turno)})


class TurnoCajaConciliarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not (
            _es_gerencia_o_contabilidad(request.user)
            or _puede_operar_caja(request.user)
        ):
            raise PermissionDenied("No tienes permiso para conciliar cajas.")
        raw_cierre = request.data.get("desglose_cierre")
        desglose_cierre = normalizar_desglose(raw_cierre) if tiene_desglose(raw_cierre) else None
        if desglose_cierre is not None:
            efectivo_contado = total_desglose(desglose_cierre)
        else:
            efectivo_contado = _d2(request.data.get("efectivo_contado"))
        if efectivo_contado < 0:
            raise ValidationError({"efectivo_contado": "El efectivo contado no puede ser negativo."})

        with transaction.atomic():
            turno = get_object_or_404(TurnoCaja.objects.select_for_update().prefetch_related("movimientos"), pk=pk)
            if turno.estado != EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE:
                raise ValidationError({"detail": "Esta caja no está pendiente de arqueo por cierre automático."})
            _ing_ef, ing_tr, _egr_ef, esp_ef = _totales_turno(turno)
            nota_conc = (request.data.get("notas_cierre") or "Arqueo físico conciliado.").strip()
            if efectivo_contado != esp_ef or turno.usuario_apertura_id == request.user.id:
                validar_no_auto_aprobacion(
                    turno.usuario_apertura_id,
                    request.user,
                    entidad="conciliación de diferencia de caja",
                    emergencia_flag=request.data.get("modo_emergencia"),
                    motivo_emergencia=nota_conc,
                )
            turno.efectivo_esperado = esp_ef
            turno.efectivo_contado = efectivo_contado
            turno.desglose_cierre = desglose_cierre
            if desglose_cierre is not None:
                turno.desglose_actual = desglose_cierre
            turno.transferencias_verificadas = ing_tr
            turno.diferencia_efectivo = efectivo_contado - esp_ef
            turno.estado = EstadoTurnoCaja.CERRADA
            turno.usuario_cierre = request.user
            turno.fecha_cierre = turno.fecha_cierre or timezone.now()
            turno.notas_cierre = f"{turno.notas_cierre}\nConciliación: {nota_conc}".strip() if turno.notas_cierre else nota_conc
            turno.save(
                update_fields=[
                    "efectivo_esperado",
                    "efectivo_contado",
                    "desglose_cierre",
                    "desglose_actual",
                    "transferencias_verificadas",
                    "diferencia_efectivo",
                    "estado",
                    "usuario_cierre",
                    "fecha_cierre",
                    "notas_cierre",
                ]
            )
            registrar_trazabilidad(
                usuario=request.user,
                modulo="caja",
                accion="conciliacion_cierre_automatico",
                referencia=f"CAJA-{turno.id}",
                detalle=(
                    f"Conciliación de caja auto-cerrada en {turno.punto.name}. "
                    f"Esperado: L {esp_ef:.2f}, Contado: L {efectivo_contado:.2f}, Diferencia: L {turno.diferencia_efectivo:.2f}."
                ),
                datos_nuevos={
                    "turno_id": turno.id,
                    "esperado": f"{esp_ef:.2f}",
                    "contado": f"{efectivo_contado:.2f}",
                    "diferencia": f"{turno.diferencia_efectivo:.2f}",
                },
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="CAJA",
                accion="CAJA_CONCILIADA",
                detalle=(
                    f"Conciliación de cierre automático en {turno.punto.name}. "
                    f"Contado L {efectivo_contado:.2f}, Dif L {turno.diferencia_efectivo:.2f}."
                ),
                referencia=f"CAJA-{turno.id}",
                monto=efectivo_contado,
                origen="WEB",
            )
        turno = (
            TurnoCaja.objects.select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos__factura", "movimientos__pago__cuenta_bancaria")
            .get(pk=pk)
        )
        return Response({"turno": _serializar_turno(turno)})


class UmbralDenominacionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        punto_id = request.query_params.get("punto_id") or None
        return Response(
            {
                "punto_id": int(punto_id) if punto_id else None,
                "denominaciones": list(DENOMINACIONES_BILLETES),
                "umbrales": umbrales_para_punto(punto_id),
            }
        )

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden configurar los umbrales de sencillo bajo.")
        punto_id = request.data.get("punto_id") or None
        punto = get_object_or_404(PuntoVenta, pk=punto_id) if punto_id else None
        umbrales = request.data.get("umbrales")
        if not isinstance(umbrales, dict):
            raise ValidationError({"umbrales": "Envía un objeto con los mínimos por denominación."})

        antes = umbrales_para_punto(punto.id if punto else None)
        with transaction.atomic():
            for denom in DENOMINACIONES_BILLETES:
                if denom not in umbrales:
                    continue
                try:
                    qty = int(umbrales[denom])
                except (TypeError, ValueError) as exc:
                    raise ValidationError({denom: f"Mínimo inválido para L {denom}."}) from exc
                if qty < 0:
                    raise ValidationError({denom: f"El mínimo para L {denom} no puede ser negativo."})
                UmbralDenominacion.objects.update_or_create(
                    punto=punto,
                    denominacion=denom,
                    defaults={"cantidad_minima": qty},
                )
        despues = umbrales_para_punto(punto.id if punto else None)
        if despues != antes:
            alcance = punto.name if punto else "Global"
            registrar_trazabilidad(
                usuario=request.user,
                modulo="contabilidad",
                accion="regla_umbrales_caja",
                referencia=f"UMBRAL-{punto.code if punto else 'GLOBAL'}",
                detalle=f"Regla de umbrales mínimos de sencillo actualizada ({alcance}).",
                datos_anteriores=antes,
                datos_nuevos=despues,
            )
        return Response(
            {
                "punto_id": punto.id if punto else None,
                "umbrales": despues,
                "alertas_globales": alertas_sencillo_globales(),
            }
        )


class CajaAlertasView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_caja(request.user):
            return Response({"alertas": []})
        return Response({"alertas": alertas_sencillo_globales()})


class CxCListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_caja(request.user):
            raise PermissionDenied("No tienes permiso para consultar cuentas por cobrar.")
        facturas = (
            Factura.objects.filter(estado=EstadoFactura.VIGENTE)
            .select_related("cliente", "punto")
            .prefetch_related("lineas", "pagos", "notas")
            .order_by("fecha_vencimiento", "-fecha", "-id")
        )
        hoy = timezone.localdate()
        cartera = []
        total_cartera = Decimal("0.00")
        total_vencido = Decimal("0.00")
        for f in facturas:
            saldo = f.saldo()
            if saldo <= 0:
                continue
            vencida = bool(f.fecha_vencimiento and f.fecha_vencimiento < hoy)
            dias_mora = (hoy - f.fecha_vencimiento).days if vencida else 0
            total_cartera += saldo
            if vencida:
                total_vencido += saldo
            cartera.append(
                {
                    "factura_id": f.id,
                    "codigo": f.codigo,
                    "numero_fiscal": f"{f.serie}-{f.numero}" if f.numero else f.codigo,
                    "fecha": f.fecha.isoformat(),
                    "fecha_vencimiento": f.fecha_vencimiento.isoformat() if f.fecha_vencimiento else None,
                    "vencida": vencida,
                    "dias_mora": dias_mora,
                    "punto_nombre": f.punto.name,
                    "cliente_id": f.cliente_id,
                    "cliente_codigo": f.cliente.codigo,
                    "cliente_nombre": f.cliente.nombre,
                    "cliente_telefono": f.cliente.telefono,
                    "limite_credito": f"{(f.cliente.limite_credito or Decimal('0.00')):.2f}",
                    "total": f"{f.total():.2f}",
                    "pagado": f"{f.pagado():.2f}",
                    "saldo": f"{saldo:.2f}",
                }
            )
        return Response(
            {
                "total_cartera": f"{total_cartera:.2f}",
                "total_vencido": f"{total_vencido:.2f}",
                "cuentas": cartera,
            }
        )


class VouchersClientesView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_caja(request.user):
            raise PermissionDenied("No tienes permiso para ver vouchers y transferencias de clientes.")
        qs = Pago.objects.select_related("factura", "factura__cliente", "creado_por", "cuenta_bancaria").filter(
            forma__in=["transferencia", "voucher", "deposito", "cheque"]
        )
        fecha_desde = request.query_params.get("fecha_desde")
        fecha_hasta = request.query_params.get("fecha_hasta")
        banco = (request.query_params.get("banco") or "").strip()
        estado = (request.query_params.get("estado") or "").strip()
        if fecha_desde:
            qs = qs.filter(creado_en__date__gte=fecha_desde)
        if fecha_hasta:
            qs = qs.filter(creado_en__date__lte=fecha_hasta)
        if banco:
            qs = qs.filter(banco=banco)
        if estado:
            qs = qs.filter(estado_conciliacion=estado)
        items = [
            {
                "id": p.id,
                "fecha": p.creado_en.date().isoformat(),
                "factura_id": p.factura_id,
                "factura_codigo": p.factura.codigo,
                "cliente_nombre": p.factura.cliente.nombre,
                "tipo": p.forma,
                "banco": p.banco,
                "cuenta_bancaria_id": p.cuenta_bancaria_id,
                "cuenta_bancaria_nombre": p.cuenta_bancaria.nombre if p.cuenta_bancaria_id else "",
                "numero_recibo": p.numero_recibo,
                "numero_cheque": p.numero_cheque,
                "banco_emisor_cheque": p.banco_emisor_cheque,
                "referencia": p.referencia,
                "monto": f"{p.monto:.2f}",
                "estado_conciliacion": p.estado_conciliacion,
                "comprobante_url": p.comprobante.url if p.comprobante else None,
            }
            for p in qs.order_by("-creado_en", "-id")[:200]
        ]
        return Response({"items": items})

    def patch(self, request, pago_id):
        if not (_puede_operar_caja(request.user) or request.user.has_access("contabilidad.libros", "operate")):
            raise PermissionDenied("No tienes permiso para conciliar o adjuntar comprobantes.")
        pago = get_object_or_404(Pago, pk=pago_id)
        estado = request.data.get("estado_conciliacion")
        if estado in ("pendiente", "conciliado", "observado"):
            pago.estado_conciliacion = estado
        if "comprobante" in request.FILES:
            validate_uploaded_file(
                request.FILES["comprobante"],
                allowed_extensions=COMPROBANTE_EXTENSIONS,
                field_name="comprobante",
            )
            pago.comprobante = request.FILES["comprobante"]
        pago.save()
        return Response(
            {
                "id": pago.id,
                "estado_conciliacion": pago.estado_conciliacion,
                "comprobante_url": pago.comprobante.url if pago.comprobante else None,
            }
        )


class VouchersProveedoresView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_access("compras.ver"):
            raise PermissionDenied("No tienes permiso para ver pagos a proveedores.")
        from bodega.models import PagoProveedor

        qs = PagoProveedor.objects.select_related("compra", "compra__proveedor", "creado_por").filter(
            forma_pago__in=["transferencia", "voucher", "deposito", "cheque"]
        )
        fecha_desde = request.query_params.get("fecha_desde")
        fecha_hasta = request.query_params.get("fecha_hasta")
        banco = (request.query_params.get("banco") or "").strip()
        estado = (request.query_params.get("estado") or "").strip()
        if fecha_desde:
            qs = qs.filter(fecha__gte=fecha_desde)
        if fecha_hasta:
            qs = qs.filter(fecha__lte=fecha_hasta)
        if banco:
            qs = qs.filter(banco=banco)
        if estado:
            qs = qs.filter(estado_conciliacion=estado)
        items = [
            {
                "id": p.id,
                "fecha": p.fecha.isoformat(),
                "compra_id": p.compra_id,
                "compra_codigo": p.compra.numero_factura or f"COMP-{p.compra_id}",
                "proveedor_nombre": p.compra.proveedor.nombre,
                "tipo": p.forma_pago,
                "banco": p.banco,
                "referencia": p.referencia,
                "monto": f"{p.monto:.2f}",
                "estado_conciliacion": p.estado_conciliacion,
                "comprobante_url": p.comprobante.url if p.comprobante else None,
            }
            for p in qs.order_by("-fecha", "-id")[:200]
        ]
        return Response({"items": items})

    def patch(self, request, pago_id):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para conciliar o adjuntar comprobantes de proveedores.")
        from bodega.models import PagoProveedor

        pago = get_object_or_404(PagoProveedor, pk=pago_id)
        estado = request.data.get("estado_conciliacion")
        if estado in ("pendiente", "conciliado", "observado"):
            pago.estado_conciliacion = estado
        if "comprobante" in request.FILES:
            validate_uploaded_file(
                request.FILES["comprobante"],
                allowed_extensions=COMPROBANTE_EXTENSIONS,
                field_name="comprobante",
            )
            pago.comprobante = request.FILES["comprobante"]
        pago.save()
        return Response(
            {
                "id": pago.id,
                "estado_conciliacion": pago.estado_conciliacion,
                "comprobante_url": pago.comprobante.url if pago.comprobante else None,
            }
        )


def _serializar_cuenta_bancaria(cb: CuentaBancaria) -> dict:
    return {
        "id": cb.id,
        "nombre": cb.nombre,
        "banco": cb.banco,
        "banco_label": cb.get_banco_display(),
        "numero_cuenta": cb.numero_cuenta,
        "moneda": cb.moneda,
        "cuenta_contable_id": cb.cuenta_contable_id,
        "cuenta_contable_codigo": cb.cuenta_contable.codigo if cb.cuenta_contable_id else "",
        "cuenta_contable_nombre": cb.cuenta_contable.nombre if cb.cuenta_contable_id else "",
        "activa": cb.activa,
        "creado_en": cb.creado_en.isoformat(),
    }


def _aplicar_datos_cuenta_bancaria(data, cuenta=None):
    nombre = (data.get("nombre") if "nombre" in data else (cuenta.nombre if cuenta else "") or "").strip()[:120]
    if not nombre:
        raise ValidationError({"nombre": "Indica el nombre de la cuenta bancaria."})
    banco = (data.get("banco") if "banco" in data else (cuenta.banco if cuenta else "") or "").strip()
    if banco not in BancoHonduras.values:
        raise ValidationError({"banco": "Banco inválido."})
    numero_cuenta = (
        data.get("numero_cuenta") if "numero_cuenta" in data else (cuenta.numero_cuenta if cuenta else "") or ""
    ).strip()[:50]
    if not numero_cuenta:
        raise ValidationError({"numero_cuenta": "Indica el número de cuenta."})
    moneda = (data.get("moneda") if "moneda" in data else (cuenta.moneda if cuenta else MonedaCuenta.HNL) or MonedaCuenta.HNL).strip().upper()
    if moneda not in MonedaCuenta.values:
        raise ValidationError({"moneda": "Moneda inválida. Usa HNL o USD."})

    cuenta_contable = cuenta.cuenta_contable if cuenta else None
    if "cuenta_contable_id" in data or "cuenta_contable" in data:
        raw_cc = data.get("cuenta_contable_id") if "cuenta_contable_id" in data else data.get("cuenta_contable")
        if raw_cc in (None, "", 0, "0"):
            cuenta_contable = None
        else:
            try:
                cc_id = int(raw_cc)
            except (TypeError, ValueError) as exc:
                raise ValidationError({"cuenta_contable_id": "Cuenta contable inválida."}) from exc
            cuenta_contable = CuentaContable.objects.filter(pk=cc_id).first()
            if cuenta_contable is None:
                raise ValidationError({"cuenta_contable_id": "La cuenta contable indicada no existe."})

    activa = bool(data.get("activa")) if "activa" in data else (cuenta.activa if cuenta else True)
    return {
        "nombre": nombre,
        "banco": banco,
        "numero_cuenta": numero_cuenta,
        "moneda": moneda,
        "cuenta_contable": cuenta_contable,
        "activa": activa,
    }


class CuentaBancariaListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        incluir_inactivas = str(request.query_params.get("todas") or request.query_params.get("incluir_inactivas") or "").strip().lower() in ("1", "true", "si")
        qs = CuentaBancaria.objects.select_related("cuenta_contable").order_by("nombre", "id")
        if not (incluir_inactivas and _es_gerencia_o_admin(request.user)):
            qs = qs.filter(activa=True)
        return Response(
            {
                "cuentas": [_serializar_cuenta_bancaria(c) for c in qs],
                "bancos": [{"code": c, "label": label} for c, label in BancoHonduras.choices],
                "monedas": [{"code": c, "label": label} for c, label in MonedaCuenta.choices],
            }
        )

    def post(self, request):
        if not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Solo Gerencia o Administración puede crear cuentas bancarias.")
        valores = _aplicar_datos_cuenta_bancaria(request.data)
        cuenta = CuentaBancaria.objects.create(**valores)
        registrar_auditoria(
            usuario=request.user,
            modulo="CAJA",
            accion="CUENTA_BANCARIA_CREADA",
            detalle=f"Cuenta bancaria creada: {cuenta.nombre} ({cuenta.get_banco_display()} · {cuenta.numero_cuenta}).",
            referencia=cuenta.numero_cuenta,
            origen="WEB",
        )
        return Response(_serializar_cuenta_bancaria(cuenta), status=status.HTTP_201_CREATED)


class CuentaBancariaDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        cuenta = get_object_or_404(CuentaBancaria.objects.select_related("cuenta_contable"), pk=pk)
        if not cuenta.activa and not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Esta cuenta bancaria está inactiva.")
        return Response(_serializar_cuenta_bancaria(cuenta))

    def patch(self, request, pk):
        if not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Solo Gerencia o Administración puede editar cuentas bancarias.")
        cuenta = get_object_or_404(CuentaBancaria.objects.select_related("cuenta_contable"), pk=pk)
        valores = _aplicar_datos_cuenta_bancaria(request.data, cuenta=cuenta)
        for field, val in valores.items():
            setattr(cuenta, field, val)
        cuenta.save()
        registrar_auditoria(
            usuario=request.user,
            modulo="CAJA",
            accion="CUENTA_BANCARIA_ACTUALIZADA",
            detalle=f"Cuenta bancaria actualizada: {cuenta.nombre} ({cuenta.get_banco_display()} · {cuenta.numero_cuenta}).",
            referencia=cuenta.numero_cuenta,
            origen="WEB",
        )
        return Response(_serializar_cuenta_bancaria(cuenta))

    def delete(self, request, pk):
        if not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Solo Gerencia o Administración puede eliminar cuentas bancarias.")
        cuenta = get_object_or_404(CuentaBancaria, pk=pk)
        if cuenta.pagos.exists():
            cuenta.activa = False
            cuenta.save(update_fields=["activa"])
            return Response(
                {
                    "action": "deactivated",
                    "detail": f"La cuenta '{cuenta.nombre}' tiene pagos asociados y fue desactivada.",
                    "cuenta": _serializar_cuenta_bancaria(cuenta),
                }
            )
        nombre = cuenta.nombre
        cuenta.delete()
        return Response({"action": "deleted", "detail": f"Cuenta bancaria '{nombre}' eliminada."})


_TIPO_KARDEX_PAGO = {
    FormaPago.EFECTIVO: "EFE",
    FormaPago.TRANSFERENCIA: "TRANSF",
    FormaPago.CHEQUE: "CHQ",
    FormaPago.DEPOSITO: "DEP",
    FormaPago.VOUCHER: "VOU",
}


def _parse_fecha_iso(raw, param_name):
    val = (raw or "").strip()
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError as exc:
        raise ValidationError({param_name: f"Fecha inválida en '{param_name}'. Usa formato YYYY-MM-DD."}) from exc


class ClienteEstadoCuentaView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        user = request.user
        puede = (
            _puede_ver_caja(user)
            or user.has_access("clientes.ver")
            or user.has_access("facturacion.pdv")
            or user.has_access("facturacion.ruta")
        )
        if not puede:
            raise PermissionDenied("No tienes permiso para consultar el estado de cuenta de clientes.")
        cliente = get_object_or_404(Cliente, pk=pk)
        if (
            user.access_map().get("clientes.ver") == "own"
            and not _puede_ver_caja(user)
            and not user.has_access("facturacion.pdv")
            and cliente.vendedor_id != user.id
        ):
            raise PermissionDenied("Solo puedes consultar el estado de cuenta de tus clientes asignados.")

        desde = _parse_fecha_iso(request.query_params.get("desde"), "desde")
        hasta = _parse_fecha_iso(request.query_params.get("hasta"), "hasta")
        if desde and hasta and desde > hasta:
            raise ValidationError({"desde": "La fecha 'desde' no puede ser mayor que 'hasta'."})

        solo_pendientes = str(request.query_params.get("solo_pendientes") or "").strip().lower() in ("true", "1", "si")
        vencidas = str(request.query_params.get("vencidas") or "").strip().lower() in ("true", "1", "si")

        hoy = timezone.localdate()
        facturas_qs = (
            Factura.objects.filter(cliente=cliente, estado=EstadoFactura.VIGENTE)
            .select_related("punto")
            .prefetch_related("lineas", "pagos__cuenta_bancaria", "notas")
            .order_by("fecha", "id")
        )

        eventos = []
        monto_vencido = Decimal("0.00")

        for f in facturas_qs:
            bruto = f.total_bruto()
            saldo_f = f.saldo()
            es_vencida = bool(saldo_f > Decimal("0.00") and f.fecha_vencimiento and f.fecha_vencimiento < hoy)
            if es_vencida:
                monto_vencido += saldo_f

            if vencidas and not es_vencida:
                continue
            if solo_pendientes and saldo_f <= Decimal("0.00"):
                continue

            estado_fac = "pagada" if saldo_f <= Decimal("0.00") else ("vencida" if es_vencida else "pendiente")
            doc_fac = f"{f.serie}-{f.numero}" if f.numero else f.codigo
            fecha_venc_iso = f.fecha_vencimiento.isoformat() if f.fecha_vencimiento else None

            eventos.append(
                {
                    "_sort": (f.fecha, f.creado_en, 0, f.id),
                    "_fecha": f.fecha,
                    "fecha": f.fecha.isoformat(),
                    "tipo": "FAC",
                    "factura_id": f.id,
                    "documento": doc_fac,
                    "numero_recibo": "",
                    "descripcion": f"Factura {f.codigo} ({f.get_condicion_display()}) · {f.punto.name}",
                    "medio_pago": f.forma_pago,
                    "banco": "",
                    "cuenta_bancaria_id": None,
                    "cuenta_bancaria_nombre": "",
                    "referencia": "",
                    "numero_cheque": "",
                    "banco_emisor_cheque": "",
                    "cargo": bruto,
                    "abono": Decimal("0.00"),
                    "estado_factura": estado_fac,
                    "fecha_vencimiento": fecha_venc_iso,
                    "vencida": es_vencida,
                }
            )

            for p in f.pagos.all():
                fecha_p = timezone.localdate(p.creado_en) if timezone.is_aware(p.creado_en) else p.creado_en.date()
                ts_p = max(p.creado_en, f.creado_en) if fecha_p == f.fecha else p.creado_en
                recibo = p.numero_recibo or f"REC-{p.pk:05d}"
                desc = f"Pago {p.get_forma_display()} · {f.codigo}"
                if p.forma == FormaPago.CHEQUE and p.numero_cheque:
                    desc = f"{desc} · Chq #{p.numero_cheque}"
                eventos.append(
                    {
                        "_sort": (fecha_p, ts_p, 1, p.id),
                        "_fecha": fecha_p,
                        "fecha": fecha_p.isoformat(),
                        "tipo": _TIPO_KARDEX_PAGO.get(p.forma, "PAG"),
                        "factura_id": f.id,
                        "documento": recibo,
                        "numero_recibo": recibo,
                        "descripcion": desc,
                        "medio_pago": p.forma,
                        "banco": p.banco,
                        "cuenta_bancaria_id": p.cuenta_bancaria_id,
                        "cuenta_bancaria_nombre": p.cuenta_bancaria.nombre if p.cuenta_bancaria_id else "",
                        "referencia": p.referencia or "",
                        "numero_cheque": p.numero_cheque or "",
                        "banco_emisor_cheque": p.banco_emisor_cheque or "",
                        "cargo": Decimal("0.00"),
                        "abono": p.monto,
                        "estado_factura": estado_fac,
                        "fecha_vencimiento": fecha_venc_iso,
                        "vencida": es_vencida,
                    }
                )

            for n in f.notas.all():
                if n.estado != EstadoNota.VIGENTE:
                    continue
                ts_n = max(n.creado_en, f.creado_en) if n.fecha == f.fecha else n.creado_en
                eventos.append(
                    {
                        "_sort": (n.fecha, ts_n, 2, n.id),
                        "_fecha": n.fecha,
                        "fecha": n.fecha.isoformat(),
                        "tipo": "NC",
                        "factura_id": f.id,
                        "documento": n.codigo,
                        "numero_recibo": "",
                        "descripcion": f"Nota de crédito {n.codigo} · {f.codigo}: {n.motivo}",
                        "medio_pago": "nota_credito",
                        "banco": "",
                        "cuenta_bancaria_id": None,
                        "cuenta_bancaria_nombre": "",
                        "referencia": f.codigo,
                        "numero_cheque": "",
                        "banco_emisor_cheque": "",
                        "cargo": Decimal("0.00"),
                        "abono": n.total,
                        "estado_factura": estado_fac,
                        "fecha_vencimiento": fecha_venc_iso,
                        "vencida": es_vencida,
                    }
                )

        eventos.sort(key=lambda ev: ev["_sort"])

        saldo_anterior = Decimal("0.00")
        running = Decimal("0.00")
        movimientos = []
        total_facturas = 0
        total_recibos = 0
        total_cargos = Decimal("0.00")
        total_abonos = Decimal("0.00")

        for ev in eventos:
            ev_fecha = ev["_fecha"]
            cargo = ev["cargo"]
            abono = ev["abono"]
            if desde and ev_fecha < desde:
                saldo_anterior += cargo - abono
                running = saldo_anterior
                continue
            if hasta and ev_fecha > hasta:
                continue

            running += cargo - abono
            if ev["tipo"] == "FAC":
                total_facturas += 1
            elif ev["tipo"] in _TIPO_KARDEX_PAGO.values():
                total_recibos += 1
            total_cargos += cargo
            total_abonos += abono

            movimientos.append(
                {
                    "fecha": ev["fecha"],
                    "tipo": ev["tipo"],
                    "factura_id": ev["factura_id"],
                    "documento": ev["documento"],
                    "numero_recibo": ev["numero_recibo"],
                    "descripcion": ev["descripcion"],
                    "medio_pago": ev["medio_pago"],
                    "banco": ev["banco"],
                    "cuenta_bancaria_id": ev["cuenta_bancaria_id"],
                    "cuenta_bancaria_nombre": ev["cuenta_bancaria_nombre"],
                    "referencia": ev["referencia"],
                    "numero_cheque": ev["numero_cheque"],
                    "banco_emisor_cheque": ev["banco_emisor_cheque"],
                    "cargo": f"{cargo:.2f}",
                    "abono": f"{abono:.2f}",
                    "saldo_acumulado": f"{running:.2f}",
                    "estado_factura": ev["estado_factura"],
                    "fecha_vencimiento": ev["fecha_vencimiento"],
                    "vencida": ev["vencida"],
                }
            )

        return Response(
            {
                "cliente": {
                    "id": cliente.id,
                    "codigo": cliente.codigo,
                    "nombre": cliente.nombre,
                    "rtn": cliente.rtn,
                    "telefono": cliente.telefono,
                    "credito_habilitado": cliente.credito_habilitado,
                    "limite_credito": f"{(cliente.limite_credito or Decimal('0.00')):.2f}",
                    "dias_credito": cliente.dias_credito,
                },
                "filtros": {
                    "desde": desde.isoformat() if desde else None,
                    "hasta": hasta.isoformat() if hasta else None,
                    "solo_pendientes": solo_pendientes,
                    "vencidas": vencidas,
                },
                "saldo_anterior": f"{saldo_anterior:.2f}",
                "saldo_actual": f"{running:.2f}",
                "total_facturas": total_facturas,
                "total_recibos": total_recibos,
                "total_cargos": f"{total_cargos:.2f}",
                "total_abonos": f"{total_abonos:.2f}",
                "monto_vencido": f"{monto_vencido:.2f}",
                "movimientos": movimientos,
            }
        )
