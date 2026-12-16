from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from accounts.permissions import validar_no_auto_aprobacion
from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from libros.motor_contable import contabilizar_conteo_fisico
from productos.models import Producto

from .kardex import _d2 as _k_d2, costo_vigente_producto, registrar_kardex_entrada, registrar_kardex_salida
from .models import (
    ConteoFisico,
    ConteoFisicoLinea,
    EstadoConteoFisico,
    Existencia,
    Movimiento,
    TipoKardex,
    TipoMovimiento,
    Ubicacion,
    clave_de,
)
from .services import verificar_stock_minimo


def _d3(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Cantidad inválida: {val}"}) from exc


def _fecha(val):
    if not val:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Fecha inválida (YYYY-MM-DD)."}) from exc


def _puede_operar_conteo(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    if user.is_superuser or role_code in ("admin", "gerencia", "inventario"):
        return True
    return user.has_access("inventario.ingreso", "operate") or user.has_access("inventario.cuadre", "operate")


def _puede_aprobar_conteo(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    if user.is_superuser or role_code in ("admin", "gerencia"):
        return True
    return user.has_access("inventario.ingreso", "full")


def _ocultar_sistema(conteo: ConteoFisico) -> bool:
    return bool(
        conteo.modo_ciego
        and conteo.estado in (EstadoConteoFisico.BORRADOR, EstadoConteoFisico.EN_CONTEO)
        and conteo.cerrado_conteo_en is None
    )


def _serializar_conteo(conteo: ConteoFisico):
    ciego_activo = _ocultar_sistema(conteo)
    lineas_data = []
    total_sobrante = Decimal("0.00")
    total_faltante = Decimal("0.00")

    for l in conteo.lineas.all():
        if not ciego_activo:
            if l.valor_diferencia > 0:
                total_sobrante += l.valor_diferencia
            elif l.valor_diferencia < 0:
                total_faltante += abs(l.valor_diferencia)

        lineas_data.append(
            {
                "id": l.id,
                "producto_id": l.producto_id,
                "producto_codigo": l.producto.codigo or "",
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "lote": l.lote,
                "fecha_vencimiento": l.fecha_vencimiento.isoformat() if l.fecha_vencimiento else None,
                "existencia_sistema": None if ciego_activo else f"{l.existencia_sistema:.3f}",
                "existencia_fisica": f"{l.existencia_fisica:.3f}" if l.existencia_fisica is not None else None,
                "diferencia": None if ciego_activo else f"{l.diferencia:.3f}",
                "costo_unitario": None if ciego_activo else f"{l.costo_unitario:.4f}",
                "valor_diferencia": None if ciego_activo else f"{l.valor_diferencia:.2f}",
                "nota": l.nota,
            }
        )

    return {
        "id": conteo.id,
        "codigo": conteo.codigo,
        "ubicacion_id": conteo.ubicacion_id,
        "ubicacion_nombre": conteo.ubicacion.nombre,
        "ubicacion_tipo": conteo.ubicacion.tipo,
        "fecha": conteo.fecha.isoformat(),
        "estado": conteo.estado,
        "estado_label": conteo.get_estado_display(),
        "modo_ciego": conteo.modo_ciego,
        "ciego_activo": ciego_activo,
        "conteo_cerrado": conteo.cerrado_conteo_en is not None,
        "nota": conteo.nota,
        "comentario_aprobacion": conteo.comentario_aprobacion,
        "creado_por_id": conteo.creado_por_id,
        "creado_por_nombre": (
            (conteo.creado_por.get_full_name().strip() or conteo.creado_por.username)
            if conteo.creado_por_id
            else ""
        ),
        "cerrado_conteo_por_id": conteo.cerrado_conteo_por_id,
        "cerrado_conteo_por_nombre": (
            (conteo.cerrado_conteo_por.get_full_name().strip() or conteo.cerrado_conteo_por.username)
            if conteo.cerrado_conteo_por_id
            else ""
        ),
        "aprobado_por_nombre": (
            (conteo.aprobado_por.get_full_name().strip() or conteo.aprobado_por.username)
            if conteo.aprobado_por_id
            else ""
        ),
        "cerrado_conteo_en": conteo.cerrado_conteo_en.isoformat() if conteo.cerrado_conteo_en else None,
        "aprobado_en": conteo.aprobado_en.isoformat() if conteo.aprobado_en else None,
        "creado_en": conteo.creado_en.isoformat(),
        "total_sobrante_valor": None if ciego_activo else f"{total_sobrante:.2f}",
        "total_faltante_valor": None if ciego_activo else f"{total_faltante:.2f}",
        "lineas_total": len(lineas_data),
        "lineas_contadas": sum(1 for l in lineas_data if l["existencia_fisica"] is not None),
        "lineas": lineas_data,
    }


def _cargar_conteo(pk: int) -> ConteoFisico:
    return get_object_or_404(
        ConteoFisico.objects.select_related(
            "ubicacion",
            "creado_por",
            "cerrado_conteo_por",
            "aprobado_por",
        ).prefetch_related("lineas__producto"),
        pk=pk,
    )


class ConteoFisicoListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not (
            request.user.has_access("inventario.ingreso")
            or request.user.has_access("inventario.cuadre")
            or _puede_operar_conteo(request.user)
        ):
            raise PermissionDenied("No tienes permiso para consultar conteos físicos.")

        qs = (
            ConteoFisico.objects.select_related(
                "ubicacion",
                "creado_por",
                "cerrado_conteo_por",
                "aprobado_por",
            )
            .prefetch_related("lineas__producto")
            .order_by("-fecha", "-id")
        )
        ubicacion_id = request.query_params.get("ubicacion_id")
        if ubicacion_id:
            qs = qs.filter(ubicacion_id=ubicacion_id)
        estado = request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)

        return Response(
            {
                "puede_aprobar": _puede_aprobar_conteo(request.user),
                "conteos": [_serializar_conteo(c) for c in qs[:40]],
            }
        )

    def post(self, request):
        if not _puede_operar_conteo(request.user):
            raise PermissionDenied("No tienes permiso para crear conteos físicos.")

        ubicacion = get_object_or_404(Ubicacion, pk=request.data.get("ubicacion_id"), activa=True)
        fecha_conteo = _fecha(request.data.get("fecha"))
        modo_ciego = bool(request.data.get("modo_ciego", True))
        iniciar = bool(request.data.get("iniciar_inmediato", True))
        nota = (request.data.get("nota") or "").strip()[:255]
        producto_ids = request.data.get("producto_ids") or []

        with transaction.atomic():
            conteo = ConteoFisico.objects.create(
                ubicacion=ubicacion,
                fecha=fecha_conteo,
                estado=EstadoConteoFisico.EN_CONTEO if iniciar else EstadoConteoFisico.BORRADOR,
                modo_ciego=modo_ciego,
                nota=nota,
                creado_por=request.user,
            )

            ex_qs = Existencia.objects.filter(ubicacion=ubicacion, cantidad__gt=0).select_related("producto")
            if isinstance(producto_ids, list) and producto_ids:
                ex_qs = ex_qs.filter(producto_id__in=producto_ids)

            lineas = []
            vistos = set()
            for ex in ex_qs.order_by("producto__nombre", "fecha_vencimiento", "id"):
                cu = costo_vigente_producto(ex.producto, fallback=ex.costo_unitario)
                lineas.append(
                    ConteoFisicoLinea(
                        conteo=conteo,
                        producto=ex.producto,
                        lote=ex.lote or "",
                        fecha_vencimiento=ex.fecha_vencimiento,
                        existencia_sistema=ex.cantidad,
                        costo_unitario=cu,
                    )
                )
                vistos.add((ex.producto_id, ex.lote or ""))

            # Si se pidieron productos específicos que no tienen existencia positiva en la ubicación, incluirlos con sistema=0
            if isinstance(producto_ids, list) and producto_ids:
                for prod in Producto.objects.filter(pk__in=producto_ids, activo=True).order_by("nombre"):
                    if not any(pid == prod.id for pid, _ in vistos):
                        cu = costo_vigente_producto(prod)
                        lineas.append(
                            ConteoFisicoLinea(
                                conteo=conteo,
                                producto=prod,
                                lote="",
                                existencia_sistema=Decimal("0.000"),
                                costo_unitario=cu,
                            )
                        )

            if lineas:
                ConteoFisicoLinea.objects.bulk_create(lineas)

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="conteo_fisico_creado",
                referencia=conteo.codigo,
                detalle=f"Conteo físico {conteo.codigo} creado en {ubicacion.nombre} ({len(lineas)} líneas, ciego={modo_ciego}).",
                datos_nuevos={"ubicacion_id": ubicacion.id, "lineas": len(lineas), "modo_ciego": modo_ciego},
            )

        return Response({"conteo": _serializar_conteo(_cargar_conteo(conteo.pk))}, status=status.HTTP_201_CREATED)


class ConteoFisicoDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not (
            request.user.has_access("inventario.ingreso")
            or request.user.has_access("inventario.cuadre")
            or _puede_operar_conteo(request.user)
        ):
            raise PermissionDenied("No tienes permiso para consultar conteos físicos.")
        return Response({"conteo": _serializar_conteo(_cargar_conteo(pk))})


class ConteoFisicoRegistrarConteoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_conteo(request.user):
            raise PermissionDenied("No tienes permiso para registrar conteo físico.")

        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or not raw_lineas:
            raise ValidationError({"lineas": "Envía al menos una línea de conteo."})

        with transaction.atomic():
            conteo = get_object_or_404(ConteoFisico.objects.select_for_update(), pk=pk)
            if conteo.estado not in (EstadoConteoFisico.BORRADOR, EstadoConteoFisico.EN_CONTEO):
                raise ValidationError({"detail": f"No se puede editar un conteo en estado {conteo.get_estado_display()}."})
            if conteo.cerrado_conteo_en is not None:
                raise ValidationError({"detail": "El conteo ciego ya fue cerrado y no admite cambios de captura."})

            lineas_map = {l.id: l for l in conteo.lineas.select_related("producto").all()}

            for item in raw_lineas:
                if not isinstance(item, dict):
                    raise ValidationError({"lineas": "Formato de línea inválido."})
                raw_fisica = item.get("existencia_fisica")
                if raw_fisica in (None, ""):
                    continue
                fisica = _d3(raw_fisica)
                if fisica < 0:
                    raise ValidationError({"lineas": "La existencia física no puede ser negativa."})
                nota_l = (item.get("nota") or "").strip()[:200]

                linea_id = item.get("linea_id")
                if linea_id:
                    linea = lineas_map.get(int(linea_id))
                    if linea is None:
                        raise ValidationError({"lineas": f"Línea {linea_id} no pertenece a este conteo."})
                    linea.existencia_fisica = fisica
                    linea.nota = nota_l
                    linea.save(update_fields=["existencia_fisica", "nota"])
                else:
                    # Permite agregar hallazgos físicos no listados originalmente
                    prod = get_object_or_404(Producto, pk=item.get("producto_id"), activo=True)
                    lote = (item.get("lote") or "").strip()[:40]
                    cu = costo_vigente_producto(prod)
                    ConteoFisicoLinea.objects.create(
                        conteo=conteo,
                        producto=prod,
                        lote=lote,
                        existencia_sistema=Decimal("0.000"),
                        existencia_fisica=fisica,
                        costo_unitario=cu,
                        nota=nota_l,
                    )

            if conteo.estado == EstadoConteoFisico.BORRADOR:
                conteo.estado = EstadoConteoFisico.EN_CONTEO
                conteo.save(update_fields=["estado"])

        return Response({"conteo": _serializar_conteo(_cargar_conteo(pk))})


class ConteoFisicoCerrarConteoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_conteo(request.user):
            raise PermissionDenied("No tienes permiso para cerrar el conteo físico.")

        with transaction.atomic():
            conteo = get_object_or_404(
                ConteoFisico.objects.select_for_update().prefetch_related("lineas__producto"),
                pk=pk,
            )
            if conteo.estado not in (EstadoConteoFisico.BORRADOR, EstadoConteoFisico.EN_CONTEO):
                raise ValidationError({"detail": f"El conteo ya está en estado {conteo.get_estado_display()}."})

            lineas = list(conteo.lineas.all())
            if not lineas:
                raise ValidationError({"detail": "El conteo no tiene líneas registradas."})
            faltantes_captura = [l.producto.nombre for l in lineas if l.existencia_fisica is None]
            if faltantes_captura:
                raise ValidationError(
                    {
                        "detail": (
                            f"Faltan cantidades físicas por capturar en {len(faltantes_captura)} línea(s) "
                            f"(ej. {faltantes_captura[0]})."
                        )
                    }
                )

            for l in lineas:
                diff = _d3(l.existencia_fisica - l.existencia_sistema)
                val_diff = _k_d2(diff * l.costo_unitario)
                l.diferencia = diff
                l.valor_diferencia = val_diff
                l.save(update_fields=["diferencia", "valor_diferencia"])

            conteo.estado = EstadoConteoFisico.EN_CONTEO
            conteo.cerrado_conteo_por = request.user
            conteo.cerrado_conteo_en = timezone.now()
            conteo.save(update_fields=["estado", "cerrado_conteo_por", "cerrado_conteo_en"])

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="conteo_fisico_cerrado",
                referencia=conteo.codigo,
                detalle=f"Conteo ciego {conteo.codigo} cerrado en {conteo.ubicacion.nombre}. Diferencias reveladas.",
            )

        return Response({"conteo": _serializar_conteo(_cargar_conteo(pk))})


class ConteoFisicoConciliarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_aprobar_conteo(request.user):
            raise PermissionDenied("Solo Gerencia o un supervisor autorizado puede aprobar y conciliar conteos.")

        comentario = (request.data.get("comentario") or "").strip()[:500]

        with transaction.atomic():
            conteo = get_object_or_404(
                ConteoFisico.objects.select_for_update()
                .select_related("ubicacion")
                .prefetch_related("lineas__producto"),
                pk=pk,
            )
            if conteo.estado != EstadoConteoFisico.EN_CONTEO or conteo.cerrado_conteo_en is None:
                raise ValidationError(
                    {"detail": "El conteo debe estar cerrado ('en_conteo' con captura cerrada) antes de conciliar."}
                )

            validar_no_auto_aprobacion(
                conteo.creado_por_id,
                request.user,
                entidad="conteo físico",
                emergencia_flag=request.data.get("modo_emergencia"),
                motivo_emergencia=comentario,
            )
            if conteo.cerrado_conteo_por_id and conteo.cerrado_conteo_por_id != conteo.creado_por_id:
                validar_no_auto_aprobacion(
                    conteo.cerrado_conteo_por_id,
                    request.user,
                    entidad="conteo físico cerrado",
                    emergencia_flag=request.data.get("modo_emergencia"),
                    motivo_emergencia=comentario,
                )

            try:
                verificar_periodo_abierto(conteo.fecha, request.user, "bodega", conteo.codigo, "conciliar_conteo")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc

            ub = conteo.ubicacion
            for linea in conteo.lineas.all():
                diff = _d3((linea.existencia_fisica or Decimal("0.000")) - linea.existencia_sistema)
                val_diff = _k_d2(diff * linea.costo_unitario)
                linea.diferencia = diff
                linea.valor_diferencia = val_diff
                linea.save(update_fields=["diferencia", "valor_diferencia"])
                if diff == Decimal("0.000"):
                    continue

                clave = clave_de(linea.lote, linea.fecha_vencimiento, ub.id)
                prev_global_qty = (
                    Existencia.objects.filter(producto=linea.producto).aggregate(t=Sum("cantidad"))["t"]
                    or Decimal("0.000")
                )
                prev_loc_qty = (
                    Existencia.objects.filter(producto=linea.producto, ubicacion=ub).aggregate(t=Sum("cantidad"))["t"]
                    or Decimal("0.000")
                )

                ex = (
                    Existencia.objects.select_for_update()
                    .filter(producto=linea.producto, clave=clave)
                    .first()
                )
                if ex is None:
                    ex = Existencia.objects.create(
                        ubicacion=ub,
                        producto=linea.producto,
                        lote=linea.lote,
                        fecha_vencimiento=linea.fecha_vencimiento,
                        codigo_barra=linea.producto.codigo_barra or "",
                        clave=clave,
                        cantidad=Decimal("0.000"),
                        costo_unitario=linea.costo_unitario,
                    )
                    ex = Existencia.objects.select_for_update().get(pk=ex.pk)

                nueva_cant = linea.existencia_fisica or Decimal("0.000")
                if nueva_cant < 0:
                    raise ValidationError({"detail": f"La existencia física de {linea.producto.nombre} no puede ser negativa."})
                ex.cantidad = nueva_cant
                ex.save(update_fields=["cantidad"])

                nota_mov = f"Conciliación {conteo.codigo} ({linea.existencia_sistema} -> {nueva_cant})"[:200]
                Movimiento.objects.create(
                    ubicacion=ub,
                    tipo=TipoMovimiento.AJUSTE,
                    producto=linea.producto,
                    lote=linea.lote,
                    fecha_vencimiento=linea.fecha_vencimiento,
                    codigo_barra=ex.codigo_barra,
                    cantidad=abs(diff),
                    costo_unitario=linea.costo_unitario,
                    costo_total=abs(val_diff),
                    nota=nota_mov,
                    creado_por=request.user,
                )

                if diff > 0:
                    registrar_kardex_entrada(
                        producto=linea.producto,
                        ubicacion=ub,
                        cantidad=diff,
                        costo_unitario=linea.costo_unitario,
                        tipo_movimiento=TipoKardex.AJUSTE_ENTRADA,
                        documento=conteo.codigo,
                        lote=linea.lote,
                        nota=nota_mov,
                        usuario=request.user,
                        recalcular_cpp=False,
                        fallback_global_qty=prev_global_qty,
                        fallback_loc_qty=prev_loc_qty,
                    )
                else:
                    registrar_kardex_salida(
                        producto=linea.producto,
                        ubicacion=ub,
                        cantidad=abs(diff),
                        tipo_movimiento=TipoKardex.AJUSTE_SALIDA,
                        documento=conteo.codigo,
                        lote=linea.lote,
                        nota=nota_mov,
                        usuario=request.user,
                        costo_unitario_override=linea.costo_unitario,
                        fallback_global_qty=prev_global_qty,
                        fallback_loc_qty=prev_loc_qty,
                    )

                verificar_stock_minimo(
                    linea.producto,
                    ub,
                    origen="CONTEO_FISICO",
                    referencia=conteo.codigo,
                    usuario=request.user,
                )

            conteo.estado = EstadoConteoFisico.CONCILIADO
            conteo.aprobado_por = request.user
            conteo.aprobado_en = timezone.now()
            conteo.comentario_aprobacion = comentario
            conteo.save(update_fields=["estado", "aprobado_por", "aprobado_en", "comentario_aprobacion"])

            contabilizar_conteo_fisico(conteo, usuario=request.user)

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="conteo_fisico_conciliado",
                referencia=conteo.codigo,
                detalle=f"Conteo físico {conteo.codigo} aprobado y conciliado en {ub.nombre}. {comentario}".strip(),
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="BODEGA",
                accion="CONTEO_FISICO_CONCILIADO",
                detalle=f"Conciliación de conteo físico {conteo.codigo} en {ub.nombre}.",
                referencia=conteo.codigo,
                origen="WEB",
            )

        return Response({"conteo": _serializar_conteo(_cargar_conteo(pk))})


class ConteoFisicoAnularView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_conteo(request.user):
            raise PermissionDenied("No tienes permiso para anular conteos físicos.")

        with transaction.atomic():
            conteo = get_object_or_404(ConteoFisico.objects.select_for_update(), pk=pk)
            if conteo.estado == EstadoConteoFisico.CONCILIADO:
                raise ValidationError({"detail": "No se puede anular un conteo físico ya conciliado."})
            if conteo.estado == EstadoConteoFisico.ANULADO:
                raise ValidationError({"detail": "Este conteo ya está anulado."})
            conteo.estado = EstadoConteoFisico.ANULADO
            conteo.save(update_fields=["estado"])

        return Response({"conteo": _serializar_conteo(_cargar_conteo(pk))})
