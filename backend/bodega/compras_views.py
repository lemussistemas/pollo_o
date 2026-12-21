from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria, verificar_no_duplicado
from accounts.models import RoleCode
from accounts.permissions import require_access, validar_acceso_ubicacion, validar_no_auto_aprobacion
from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from libros.motor_contable import (
    contabilizar_ajuste_inventario,
    contabilizar_compra_confirmada,
    contabilizar_pago_cxp,
)
from libros.models import CondicionProveedor, Proveedor
from productos.models import Producto

from .gemini_invoice import analizar_factura_con_gemini

from .models import (
    Compra,
    CompraLinea,
    CondicionCompra,
    EstadoCompra,
    EstadoSolicitudReabastecimiento,
    Existencia,
    Movimiento,
    PagoProveedor,
    SolicitudAjusteInventario,
    SolicitudReabastecimiento,
    SolicitudReabastecimientoLinea,
    TipoKardex,
    TipoMovimiento,
    TipoRetencionFiscal,
    TipoUbicacion,
    Ubicacion,
)
from .kardex import _d2 as _k_d2, costo_vigente_producto, registrar_kardex_entrada, registrar_kardex_salida
from .services import StockError, aplicar_movimiento, exigir_bodega_abierta, trasladar_ubicacion, ubicacion_default


def _d2(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Valor monetario inválido: {val}"}) from exc


def _d3(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Cantidad inválida: {val}"}) from exc


def _d4(val):
    try:
        return Decimal(str(val)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Costo unitario inválido: {val}"}) from exc


def _fecha(val):
    if not val:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Fecha inválida (YYYY-MM-DD)."}) from exc


def _serializar_proveedor(p):
    compras = list(p.compras_facturas.exclude(estado=EstadoCompra.ANULADA).prefetch_related("pagos"))
    total_comprado = sum((c.total for c in compras), Decimal("0.00"))
    saldo_cxp = sum((c.saldo_pendiente() for c in compras), Decimal("0.00"))
    return {
        "id": p.id,
        "nombre": p.nombre,
        "rtn": p.rtn,
        "contacto": p.contacto,
        "telefono": p.telefono,
        "email": p.email,
        "direccion": p.direccion,
        "condicion_pago": p.condicion_pago,
        "condicion_label": p.get_condicion_pago_display(),
        "dias_credito": p.dias_credito,
        "activo": p.activo,
        "notas": p.notas,
        "total_comprado": f"{total_comprado:.2f}",
        "saldo_cxp": f"{saldo_cxp:.2f}",
    }


def _parsear_retencion(data, *, base_isr: Decimal, base_isv: Decimal, maximo: Decimal):
    tipo = (data.get("tipo_retencion") or TipoRetencionFiscal.NINGUNA).strip()
    if tipo not in TipoRetencionFiscal.values:
        raise ValidationError({"tipo_retencion": "Tipo de retención fiscal inválido."})
    comprobante = (data.get("numero_comprobante_retencion") or "").strip()[:60]
    if tipo == TipoRetencionFiscal.NINGUNA:
        return TipoRetencionFiscal.NINGUNA, Decimal("0.00"), Decimal("0.00"), ""

    defaults_pct = {
        TipoRetencionFiscal.ISR_12_5: Decimal("12.50"),
        TipoRetencionFiscal.ISR_1: Decimal("1.00"),
    }
    raw_pct = data.get("porcentaje_retencion")
    if raw_pct not in (None, ""):
        porcentaje = _d2(raw_pct)
    else:
        porcentaje = defaults_pct.get(tipo, Decimal("0.00"))
    if porcentaje < 0 or porcentaje > Decimal("100.00"):
        raise ValidationError({"porcentaje_retencion": "El porcentaje de retención debe estar entre 0% y 100%."})

    raw_monto = data.get("monto_retencion")
    if raw_monto not in (None, "") and _d2(raw_monto) > 0:
        monto = _d2(raw_monto)
    else:
        base_calculo = base_isv if (tipo == TipoRetencionFiscal.ISV_RETENIDO and base_isv > 0) else base_isr
        monto = _d2(base_calculo * porcentaje / Decimal("100.00"))

    if monto < 0 or monto > maximo:
        raise ValidationError(
            {"monto_retencion": f"El monto retenido (L {monto:.2f}) no puede ser negativo ni superar L {maximo:.2f}."}
        )
    return tipo, porcentaje, monto, comprobante


def _serializar_compra(c):
    pagado = c.pagado()
    devuelto = c.devuelto()
    saldo = c.saldo_pendiente()
    neto_pagar = c.neto_a_pagar()
    hoy = timezone.localdate()
    vencida = bool(saldo > 0 and c.fecha_vencimiento and c.fecha_vencimiento < hoy)
    dias_vencidos = (hoy - c.fecha_vencimiento).days if vencida else 0
    return {
        "id": c.id,
        "codigo": c.codigo,
        "proveedor_id": c.proveedor_id,
        "proveedor_nombre": c.proveedor.nombre,
        "proveedor_rtn": c.proveedor.rtn,
        "numero_factura": c.numero_factura,
        "fecha": c.fecha.isoformat(),
        "fecha_vencimiento": c.fecha_vencimiento.isoformat() if c.fecha_vencimiento else None,
        "condicion_pago": c.condicion_pago,
        "condicion_label": c.get_condicion_pago_display(),
        "ubicacion_id": c.ubicacion_destino_id,
        "ubicacion_nombre": c.ubicacion_destino.nombre,
        "estado": c.estado,
        "estado_label": c.get_estado_display(),
        "pendiente_bodega": c.estado == EstadoCompra.PENDIENTE_BODEGA,
        "subtotal": f"{c.subtotal:.2f}",
        "impuesto": f"{c.impuesto:.2f}",
        "total": f"{c.total:.2f}",
        "tipo_retencion": c.tipo_retencion,
        "tipo_retencion_label": c.get_tipo_retencion_display(),
        "porcentaje_retencion": f"{c.porcentaje_retencion:.2f}",
        "monto_retencion": f"{c.monto_retencion:.2f}",
        "numero_comprobante_retencion": c.numero_comprobante_retencion,
        "neto_a_pagar": f"{neto_pagar:.2f}",
        "total_factura_declarado": f"{c.total_factura_declarado:.2f}" if c.total_factura_declarado is not None else None,
        "cestas_facturadas": c.cestas_facturadas,
        "cestas_recibidas": c.cestas_recibidas,
        "anomalias_detectadas": c.anomalias_detectadas or [],
        "aprobada_con_anomalias": c.aprobada_con_anomalias,
        "recibido_por_nombre": (c.recibido_por.get_full_name().strip() or c.recibido_por.username) if c.recibido_por_id else "",
        "recibido_en": c.recibido_en.isoformat() if c.recibido_en else None,
        "nota_recepcion": c.nota_recepcion,
        "tiene_discrepancias": c.tiene_discrepancias,
        "pagado": f"{pagado:.2f}",
        "devuelto": f"{devuelto:.2f}",
        "saldo_pendiente": f"{saldo:.2f}",
        "vencida": vencida,
        "dias_vencidos": dias_vencidos,
        "nota": c.nota,
        "creado_por_nombre": (c.creado_por.get_full_name().strip() or c.creado_por.username) if c.creado_por_id else "",
        "creado_en": c.creado_en.isoformat(),
        "lineas": [
            {
                "id": l.id,
                "producto_id": l.producto_id,
                "producto_codigo": l.producto.codigo or "",
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "cantidad": f"{l.cantidad:.3f}",
                "unidades_facturadas": f"{l.unidades_facturadas:.3f}",
                "peso_libras_facturado": f"{l.peso_libras_facturado:.3f}",
                "unidades_recibidas": f"{l.unidades_recibidas:.3f}" if l.unidades_recibidas is not None else None,
                "peso_libras_recibido": f"{l.peso_libras_recibido:.3f}" if l.peso_libras_recibido is not None else None,
                "cantidad_recibida": f"{l.cantidad_recibida:.3f}" if l.cantidad_recibida is not None else None,
                "costo_unitario": f"{l.costo_unitario:.4f}",
                "tasa_impuesto": f"{l.tasa_impuesto:.2f}",
                "base_imponible": f"{l.base_imponible:.2f}",
                "impuesto_monto": f"{l.impuesto_monto:.2f}",
                "total_linea": f"{l.total_linea:.2f}",
                "lote": l.lote,
                "fecha_vencimiento": l.fecha_vencimiento.isoformat() if l.fecha_vencimiento else None,
                "lote_recibido": l.lote_recibido,
                "fecha_vencimiento_recibida": l.fecha_vencimiento_recibida.isoformat() if l.fecha_vencimiento_recibida else None,
                "discrepancia_nota": l.discrepancia_nota,
            }
            for l in c.lineas.all()
        ],
        "pagos": [
            {
                "id": p.id,
                "fecha": p.fecha.isoformat(),
                "forma_pago": p.forma_pago,
                "monto": f"{p.monto:.2f}",
                "tipo_retencion": p.tipo_retencion,
                "tipo_retencion_label": p.get_tipo_retencion_display(),
                "porcentaje_retencion": f"{p.porcentaje_retencion:.2f}",
                "monto_retencion": f"{p.monto_retencion:.2f}",
                "numero_comprobante_retencion": p.numero_comprobante_retencion,
                "referencia": p.referencia,
                "nota": p.nota,
            }
            for p in c.pagos.all()
        ],
    }


class UbicacionListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not (request.user.has_access("compras.ver") or request.user.has_access("inventario.ingreso")):
            raise PermissionDenied("No tienes permiso para consultar ubicaciones de bodega.")
        from accounts.permissions import filtrar_queryset_por_ubicacion
        from .services import asegurar_tres_bodegas

        asegurar_tres_bodegas()
        qs = Ubicacion.objects.filter(activa=True).order_by("tipo", "nombre")
        if not (
            request.query_params.get("todas") == "1"
            and (request.user.is_superuser or (request.user.role_id and request.user.role.code in ("admin", "gerencia")))
        ):
            qs = filtrar_queryset_por_ubicacion(qs, request.user, "id")
        ubicaciones = list(qs)
        totales = {
            row["ubicacion_id"]: row["total"]
            for row in Existencia.objects.filter(cantidad__gt=0)
            .values("ubicacion_id")
            .annotate(total=Sum("cantidad"))
        }
        return Response(
            {
                "ubicaciones": [
                    {
                        "id": u.id,
                        "codigo": u.codigo,
                        "nombre": u.nombre,
                        "tipo": u.tipo,
                        "tipo_label": u.get_tipo_display(),
                        "stock_total": f"{totales.get(u.id, Decimal('0')):.3f}",
                    }
                    for u in ubicaciones
                ]
            }
        )


class TrasladoUbicacionView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "operate")]

    def post(self, request):
        try:
            exigir_bodega_abierta("trasladar mercadería desde bodega")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        existencia_id = request.data.get("existencia_id")
        destino_id = request.data.get("ubicacion_destino_id")
        cantidad = _d3(request.data.get("cantidad"))
        nota = (request.data.get("nota") or "").strip()
        existencia = get_object_or_404(
            Existencia.objects.select_related("producto", "ubicacion"),
            pk=existencia_id,
        )
        ub_origen = existencia.ubicacion or ubicacion_default()
        destino = get_object_or_404(Ubicacion, pk=destino_id, activa=True)
        validar_acceso_ubicacion(request.user, ub_origen.id, operar=True)
        validar_acceso_ubicacion(request.user, destino.id, operar=True)
        try:
            verificar_periodo_abierto(
                timezone.localdate(),
                request.user,
                "bodega",
                f"EX-{existencia.id}",
                "traslado_ubicacion",
            )
        except PeriodoCerradoError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        prev_origen_qty = existencia.cantidad
        try:
            with transaction.atomic():
                origen, dest, mov_salida, _me = trasladar_ubicacion(
                    existencia_id=existencia.id,
                    cantidad=cantidad,
                    ubicacion_destino=destino,
                    usuario=request.user,
                    nota=nota,
                )
                ref = f"TRS-{mov_salida.id:05d}"
                detalle = (
                    f"Traslado de {cantidad} {origen.producto.unidad} de {origen.producto.nombre} "
                    f"({ub_origen.nombre} → {destino.nombre})"
                )
                if nota:
                    detalle = f"{detalle}. {nota}"
                registrar_auditoria(
                    usuario=request.user,
                    modulo="BODEGA",
                    accion="TRASLADO_BODEGA",
                    detalle=detalle[:255],
                    referencia=ref,
                    monto=mov_salida.costo_total,
                    origen="WEB",
                )
                registrar_trazabilidad(
                    usuario=request.user,
                    modulo="bodega",
                    accion="traslado_ubicacion",
                    referencia=ref,
                    detalle=detalle[:500],
                    datos_anteriores={
                        "ubicacion_origen": ub_origen.nombre,
                        "cantidad_origen": f"{prev_origen_qty:.3f}",
                    },
                    datos_nuevos={
                        "ubicacion_destino": destino.nombre,
                        "cantidad_trasladada": f"{cantidad:.3f}",
                        "cantidad_origen": f"{origen.cantidad:.3f}",
                        "cantidad_destino": f"{dest.cantidad:.3f}",
                    },
                )
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        return Response(
            {
                "status": "trasladado",
                "origen_cantidad": f"{origen.cantidad:.3f}",
                "destino_cantidad": f"{dest.cantidad:.3f}",
                "destino_ubicacion": destino.nombre,
            },
            status=status.HTTP_201_CREATED,
        )


class TrasladoAPuntoView(APIView):
    """
    Traslado directo en un solo paso desde Bodega Principal o Cuarto Frío
    hacia un Punto de Venta (POS), sin pasar por camión.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        from clientes.models import PuntoVenta

        bp = ubicacion_default()
        Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO},
        )
        origenes = list(
            Ubicacion.objects.filter(
                activa=True,
                tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO],
            ).order_by("tipo", "nombre")
        )
        ub_id = request.query_params.get("ubicacion_id")
        ub_sel = next((u for u in origenes if str(u.id) == str(ub_id)), origenes[0] if origenes else bp)

        stock = (
            Existencia.objects.filter(ubicacion=ub_sel, cantidad__gt=0)
            .select_related("producto")
            .order_by("producto__nombre", "fecha_vencimiento")
        )
        ultimos = (
            Movimiento.objects.filter(tipo=TipoMovimiento.TRASLADO)
            .select_related("producto", "ubicacion", "creado_por")
            .order_by("-creado_en", "-id")[:20]
        )
        return Response(
            {
                "ubicacion_actual_id": ub_sel.id,
                "origenes_bodega": [{"id": u.id, "codigo": u.codigo, "nombre": u.nombre, "tipo": u.tipo} for u in origenes],
                "puntos": [{"id": p.id, "code": p.code, "name": p.name} for p in PuntoVenta.objects.all()],
                "existencias": [
                    {
                        "id": ex.id,
                        "producto_id": ex.producto_id,
                        "producto_codigo": ex.producto.codigo or "",
                        "producto_nombre": ex.producto.nombre,
                        "unidad": ex.producto.unidad,
                        "lote": ex.lote,
                        "fecha_vencimiento": ex.fecha_vencimiento.isoformat() if ex.fecha_vencimiento else None,
                        "cantidad": f"{ex.cantidad:.3f}",
                    }
                    for ex in stock
                ],
                "ultimos_traslados": [
                    {
                        "id": m.id,
                        "fecha": m.creado_en.isoformat(),
                        "origen_nombre": m.ubicacion.nombre if m.ubicacion_id else "Bodega",
                        "producto_nombre": m.producto.nombre,
                        "unidad": m.producto.unidad,
                        "lote": m.lote,
                        "cantidad": f"{m.cantidad:.3f}",
                        "usuario_nombre": (m.creado_por.get_full_name().strip() or m.creado_por.username) if m.creado_por_id else "",
                        "nota": m.nota,
                    }
                    for m in ultimos
                ],
            }
        )

    def post(self, request):
        from clientes.models import PuntoVenta

        if not (request.user.has_access("inventario.ingreso", "operate") or request.user.has_access("distribucion.despacho", "operate")):
            raise PermissionDenied("No tienes permiso para trasladar mercadería a puntos de venta.")

        try:
            exigir_bodega_abierta("despachar mercadería desde bodega hacia puntos de venta")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        existencia_id = request.data.get("existencia_id")
        cantidad = _d3(request.data.get("cantidad"))
        nota = (request.data.get("nota") or "").strip()

        destino, _ = Ubicacion.objects.get_or_create(
            codigo=f"pos-{punto.code}",
            defaults={
                "nombre": f"POS · {punto.name}",
                "tipo": TipoUbicacion.PUNTO_VENTA,
                "punto_venta": punto,
                "activa": True,
            },
        )
        if destino.punto_venta_id != punto.id:
            destino.punto_venta = punto
            destino.save(update_fields=["punto_venta"])

        try:
            origen, dest, _ms, _me = trasladar_ubicacion(
                existencia_id=existencia_id,
                cantidad=cantidad,
                ubicacion_destino=destino,
                usuario=request.user,
                nota=nota or f"Despacho directo a {punto.name}",
            )
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        return Response(
            {
                "status": "trasladado",
                "punto_nombre": punto.name,
                "producto_nombre": origen.producto.nombre,
                "cantidad_trasladada": f"{cantidad:.3f}",
                "restante_origen": f"{origen.cantidad:.3f}",
                "disponible_en_punto": f"{dest.cantidad:.3f}",
            },
            status=status.HTTP_201_CREATED,
        )


class ProveedorListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_access("compras.ver"):
            raise PermissionDenied("No tienes permiso para consultar proveedores.")
        qs = Proveedor.objects.all().order_by("nombre")
        solo_activos = request.query_params.get("activos")
        if solo_activos == "1":
            qs = qs.filter(activo=True)
        return Response({"proveedores": [_serializar_proveedor(p) for p in qs]})

    def post(self, request):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para registrar proveedores.")
        nombre = (request.data.get("nombre") or "").strip()
        if not nombre:
            raise ValidationError({"nombre": "El nombre del proveedor es obligatorio."})
        if Proveedor.objects.filter(nombre__iexact=nombre).exists():
            raise ValidationError({"nombre": "Ya existe un proveedor con ese nombre."})
        rtn = (request.data.get("rtn") or "").strip()
        if rtn and Proveedor.objects.filter(rtn=rtn).exists():
            raise ValidationError({"rtn": "Ya existe un proveedor registrado con ese RTN."})
        condicion = (request.data.get("condicion_pago") or CondicionProveedor.CREDITO).strip()
        if condicion not in CondicionProveedor.values:
            condicion = CondicionProveedor.CREDITO
        dias = int(request.data.get("dias_credito") or 0)
        p = Proveedor.objects.create(
            nombre=nombre,
            rtn=rtn,
            contacto=(request.data.get("contacto") or "").strip(),
            telefono=(request.data.get("telefono") or "").strip(),
            email=(request.data.get("email") or "").strip(),
            direccion=(request.data.get("direccion") or "").strip(),
            condicion_pago=condicion,
            dias_credito=max(dias, 0),
            notas=(request.data.get("notas") or "").strip(),
            activo=True,
        )
        return Response({"proveedor": _serializar_proveedor(p)}, status=status.HTTP_201_CREATED)


class ProveedorDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para editar proveedores.")
        p = get_object_or_404(Proveedor, pk=pk)
        for field in ("nombre", "rtn", "contacto", "telefono", "email", "direccion", "notas"):
            if field in request.data:
                setattr(p, field, (request.data.get(field) or "").strip())
        if "condicion_pago" in request.data and request.data["condicion_pago"] in CondicionProveedor.values:
            p.condicion_pago = request.data["condicion_pago"]
        if "dias_credito" in request.data:
            p.dias_credito = max(int(request.data["dias_credito"] or 0), 0)
        if "activo" in request.data:
            p.activo = bool(request.data["activo"])
        p.save()
        return Response({"proveedor": _serializar_proveedor(p)})

    def delete(self, request, pk):
        if not request.user.has_access("compras.gestionar", "full"):
            raise PermissionDenied("Solo Administración, Gerencia o Contabilidad pueden eliminar proveedores.")
        p = get_object_or_404(Proveedor, pk=pk)
        msg_bloqueo = (
            "No se puede eliminar este proveedor porque tiene compras o movimientos registrados. "
            "Puedes desactivarlo en su lugar."
        )
        if Compra.objects.filter(proveedor=p).exists():
            raise ValidationError({"detail": msg_bloqueo})
        try:
            p.delete()
        except ProtectedError as exc:
            raise ValidationError({"detail": msg_bloqueo}) from exc
        return Response({"deleted": True, "id": pk}, status=status.HTTP_200_OK)


class CompraListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_access("compras.ver"):
            raise PermissionDenied("No tienes permiso para consultar compras a proveedores.")
        ubicacion_default()
        Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO},
        )
        qs = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
            .prefetch_related("lineas__producto", "pagos")
            .order_by("-fecha", "-id")
        )
        prov = request.query_params.get("proveedor")
        if prov and prov.isdigit():
            qs = qs.filter(proveedor_id=int(prov))
        ubicaciones_recepcion = Ubicacion.objects.filter(
            activa=True,
            tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO],
        ).order_by("nombre")
        pendientes_bodega_count = Compra.objects.filter(estado=EstadoCompra.PENDIENTE_BODEGA).count()
        return Response(
            {
                "pendientes_bodega_count": pendientes_bodega_count,
                "compras": [_serializar_compra(c) for c in qs[:60]],
                "proveedores": [_serializar_proveedor(p) for p in Proveedor.objects.filter(activo=True).order_by("nombre")],
                "ubicaciones": [{"id": u.id, "nombre": u.nombre, "tipo": u.tipo} for u in ubicaciones_recepcion],
                "productos": [
                    {
                        "id": p.id,
                        "codigo": p.codigo or "",
                        "nombre": p.nombre,
                        "unidad": p.unidad,
                        "tipo_impuesto": p.tipo_impuesto,
                        "tasa_impuesto": f"{p.tasa_impuesto:.2f}",
                        "costo_ultimo": f"{p.costo_ultimo:.4f}",
                    }
                    for p in Producto.objects.filter(activo=True).order_by("nombre")
                ],
            }
        )

    def post(self, request):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para registrar compras a proveedores.")

        proveedor = get_object_or_404(Proveedor, pk=request.data.get("proveedor_id"), activo=True)
        numero_factura = (request.data.get("numero_factura") or "").strip()
        if not numero_factura:
            raise ValidationError({"numero_factura": "El número de factura del proveedor es obligatorio."})
        idem = request.headers.get("Idempotency-Key") or request.data.get("idempotency_key") or ""
        confirmar_variacion_costo = bool(request.data.get("confirmar_variacion_costo", False))
        if Compra.objects.filter(proveedor=proveedor, numero_factura__iexact=numero_factura).exists():
            raise ValidationError(
                {
                    "numero_factura": (
                        f"Factura duplicada: ya existe la factura '{numero_factura}' "
                        f"registrada para {proveedor.nombre}."
                    )
                }
            )

        fecha_compra = _fecha(request.data.get("fecha"))
        try:
            verificar_periodo_abierto(fecha_compra, request.user, "compras", numero_factura, "registrar_compra")
        except PeriodoCerradoError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        condicion = (request.data.get("condicion_pago") or proveedor.condicion_pago or CondicionCompra.CREDITO).strip()
        if condicion not in CondicionCompra.values:
            raise ValidationError({"condicion_pago": "Condición inválida (contado o credito)."})

        raw_venc = request.data.get("fecha_vencimiento")
        if raw_venc:
            fecha_venc = _fecha(raw_venc)
        elif condicion == CondicionCompra.CREDITO:
            fecha_venc = fecha_compra + timedelta(days=proveedor.dias_credito or 15)
        else:
            fecha_venc = fecha_compra

        ubicacion_id = request.data.get("ubicacion_destino_id")
        if ubicacion_id:
            ubicacion = get_object_or_404(
                Ubicacion,
                pk=ubicacion_id,
                activa=True,
                tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO],
            )
        else:
            ubicacion = ubicacion_default()

        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or not raw_lineas:
            raise ValidationError({"lineas": "Debes agregar al menos un producto a la factura de compra."})

        try:
            cestas_facturadas = max(int(request.data.get("cestas_facturadas") or 0), 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError({"cestas_facturadas": "Cantidad de cestas inválida."}) from exc

        raw_total_decl = request.data.get("total_factura_declarado")
        total_declarado = _d2(raw_total_decl) if raw_total_decl not in (None, "") else None
        raw_anomalias = request.data.get("anomalias_detectadas") or []
        anomalias_clean = [str(a)[:240] for a in raw_anomalias if str(a).strip()] if isinstance(raw_anomalias, list) else []
        aprobada_con_anomalias = bool(request.data.get("aprobada_con_anomalias"))

        lineas_prep = []
        variaciones_extremas = []
        subtotal_acc = Decimal("0.00")
        impuesto_acc = Decimal("0.00")
        total_acc = Decimal("0.00")
        for idx, item in enumerate(raw_lineas):
            prod = get_object_or_404(Producto, pk=item.get("producto_id"), activo=True)
            cant = _d3(item.get("cantidad"))
            costo = _d4(item.get("costo_unitario"))
            if cant <= 0:
                raise ValidationError({"lineas": f"Línea {idx + 1}: cantidad debe ser mayor que cero."})
            if costo <= 0:
                raise ValidationError({"lineas": f"Línea {idx + 1}: costo unitario debe ser mayor que cero."})
            costo_ref = costo_vigente_producto(prod)
            if costo_ref > 0 and abs(costo - costo_ref) > (costo_ref * Decimal("0.50")):
                variacion_pct = ((costo - costo_ref) / costo_ref * Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                variaciones_extremas.append(
                    {
                        "producto_id": prod.id,
                        "producto_nombre": prod.nombre,
                        "costo_referencia": f"{costo_ref:.4f}",
                        "costo_nuevo": f"{costo:.4f}",
                        "variacion_pct": f"{variacion_pct:.2f}",
                    }
                )
            raw_unid = item.get("unidades_facturadas")
            raw_peso = item.get("peso_libras_facturado")
            if raw_unid not in (None, ""):
                unidades_fact = max(_d3(raw_unid), Decimal("0.000"))
            else:
                unidades_fact = cant if prod.unidad != "libra" else Decimal("0.000")
            if raw_peso not in (None, ""):
                peso_fact = max(_d3(raw_peso), Decimal("0.000"))
            else:
                peso_fact = cant if prod.unidad == "libra" else Decimal("0.000")
            tasa = prod.tasa_impuesto
            base = _d2(cant * costo)
            imp = _d2(base * tasa / Decimal("100"))
            tot = base + imp
            lote = (item.get("lote") or "").strip()[:40]
            vence = _fecha(item.get("fecha_vencimiento")) if item.get("fecha_vencimiento") else None
            if vence is not None and vence < timezone.localdate():
                raise ValidationError(
                    {"lineas": f"Línea {idx + 1}: la fecha de vencimiento ({vence.isoformat()}) ya pasó."}
                )
            subtotal_acc += base
            impuesto_acc += imp
            total_acc += tot
            lineas_prep.append((prod, cant, unidades_fact, peso_fact, costo, tasa, base, imp, tot, lote, vence))

        if variaciones_extremas and not confirmar_variacion_costo:
            return Response(
                {
                    "code": "VARIACION_COSTO_EXTREMA",
                    "detail": (
                        f"Se detectó una variación extrema de costo (> ±50%) en {len(variaciones_extremas)} producto(s). "
                        "Envía confirmar_variacion_costo=true para confirmar el registro."
                    ),
                    "lineas": variaciones_extremas,
                },
                status=status.HTTP_409_CONFLICT,
            )

        verificar_no_duplicado(
            scope="compra_create",
            usuario_id=request.user.id,
            firma=f"{proveedor.id}:{numero_factura.lower()}",
            idempotency_key=str(idem),
        )

        tipo_ret, pct_ret, monto_ret, comp_ret = _parsear_retencion(
            request.data,
            base_isr=subtotal_acc,
            base_isv=impuesto_acc,
            maximo=total_acc,
        )
        neto_contado = max(total_acc - monto_ret, Decimal("0.00"))

        try:
            with transaction.atomic():
                compra = Compra.objects.create(
                    proveedor=proveedor,
                    numero_factura=numero_factura,
                    fecha=fecha_compra,
                    fecha_vencimiento=fecha_venc,
                    condicion_pago=condicion,
                    ubicacion_destino=ubicacion,
                    estado=EstadoCompra.PENDIENTE_BODEGA,
                    subtotal=subtotal_acc,
                    impuesto=impuesto_acc,
                    total=total_acc,
                    tipo_retencion=tipo_ret,
                    porcentaje_retencion=pct_ret,
                    monto_retencion=monto_ret,
                    numero_comprobante_retencion=comp_ret,
                    total_factura_declarado=total_declarado,
                    cestas_facturadas=cestas_facturadas,
                    anomalias_detectadas=anomalias_clean,
                    aprobada_con_anomalias=aprobada_con_anomalias,
                    nota=(request.data.get("nota") or "").strip()[:255],
                    creado_por=request.user,
                )
                for prod, cant, unidades_fact, peso_fact, costo, tasa, base, imp, tot, lote, vence in lineas_prep:
                    CompraLinea.objects.create(
                        compra=compra,
                        producto=prod,
                        cantidad=cant,
                        unidades_facturadas=unidades_fact,
                        peso_libras_facturado=peso_fact,
                        costo_unitario=costo,
                        tasa_impuesto=tasa,
                        base_imponible=base,
                        impuesto_monto=imp,
                        total_linea=tot,
                        lote=lote,
                        fecha_vencimiento=vence,
                    )

                if condicion == CondicionCompra.CONTADO:
                    PagoProveedor.objects.create(
                        compra=compra,
                        fecha=fecha_compra,
                        forma_pago=request.data.get("forma_pago") or "transferencia",
                        monto=neto_contado,
                        referencia=(request.data.get("referencia_pago") or numero_factura)[:80],
                        nota="Pago de contado al registrar factura",
                        creado_por=request.user,
                    )
        except IntegrityError as exc:
            raise ValidationError(
                {"numero_factura": f"Factura duplicada '{numero_factura}' para {proveedor.nombre}."}
            ) from exc

        registrar_trazabilidad(
            usuario=request.user,
            modulo="compras",
            accion="compra_registrada_pendiente_bodega",
            referencia=compra.codigo,
            detalle=(
                f"Compra {compra.codigo} ({proveedor.nombre}, Fact {numero_factura}) registrada en estado "
                f"Pendiente de comprobación en Bodega ({ubicacion.nombre}) por L {total_acc:.2f}."
            ),
            datos_nuevos={
                "compra_id": compra.id,
                "total": f"{total_acc:.2f}",
                "condicion": condicion,
                "estado": compra.estado,
                "cestas_facturadas": cestas_facturadas,
                "aprobada_con_anomalias": aprobada_con_anomalias,
            },
        )
        registrar_auditoria(
            usuario=request.user,
            modulo="COMPRAS",
            accion="COMPRA_REGISTRADA",
            detalle=f"Compra {compra.codigo} ({proveedor.nombre}, Fact {numero_factura}) registrada.",
            referencia=compra.codigo,
            monto=total_acc,
            origen="WEB",
        )
        if variaciones_extremas and confirmar_variacion_costo:
            resumen_var = "; ".join(
                f"{v['producto_nombre']}: L {v['costo_referencia']} -> L {v['costo_nuevo']} ({v['variacion_pct']}%)"
                for v in variaciones_extremas
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="COMPRAS",
                accion="COMPRA_VARIACION_COSTO_EXTREMA",
                detalle=f"Compra {compra.codigo} confirmada con variación de costo > ±50%: {resumen_var}"[:255],
                referencia=compra.codigo,
                monto=total_acc,
                origen="WEB",
            )
        compra = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
            .prefetch_related("lineas__producto", "pagos")
            .get(pk=compra.pk)
        )
        return Response({"compra": _serializar_compra(compra)}, status=status.HTTP_201_CREATED)


class CxPListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_access("compras.ver"):
            raise PermissionDenied("No tienes permiso para consultar cuentas por pagar.")
        qs = (
            Compra.objects.exclude(estado=EstadoCompra.ANULADA)
            .select_related("proveedor", "ubicacion_destino", "creado_por")
            .prefetch_related("lineas__producto", "pagos")
            .order_by("fecha_vencimiento", "-fecha")
        )
        pendientes = []
        total_por_pagar = Decimal("0.00")
        total_vencido = Decimal("0.00")
        for c in qs:
            data = _serializar_compra(c)
            saldo = Decimal(data["saldo_pendiente"])
            if saldo > 0 or request.query_params.get("todas") == "1":
                pendientes.append(data)
            total_por_pagar += saldo
            if data["vencida"]:
                total_vencido += saldo
        return Response(
            {
                "total_por_pagar": f"{total_por_pagar:.2f}",
                "total_vencido": f"{total_vencido:.2f}",
                "facturas": pendientes,
            }
        )


class CxPAbonoCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, compra_id):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para registrar pagos a proveedores.")
        monto = _d2(request.data.get("monto"))
        if monto < 0:
            raise ValidationError({"monto": "El monto del abono no puede ser negativo."})
        forma = (request.data.get("forma_pago") or "transferencia").strip()
        if forma not in {"efectivo", "transferencia", "voucher", "deposito", "cheque"}:
            raise ValidationError({"forma_pago": "Forma de pago inválida."})
        banco = (request.data.get("banco") or "").strip()[:40]
        idem = request.headers.get("Idempotency-Key") or request.data.get("idempotency_key") or ""
        verificar_no_duplicado(
            scope="cxp_abono",
            usuario_id=request.user.id,
            firma=f"{compra_id}:{forma}:{monto}",
            idempotency_key=str(idem),
        )

        fecha_abono = _fecha(request.data.get("fecha"))
        with transaction.atomic():
            compra = get_object_or_404(Compra.objects.select_for_update(), pk=compra_id)
            try:
                verificar_periodo_abierto(fecha_abono, request.user, "compras", compra.codigo, "abono_cxp")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc
            if compra.estado == EstadoCompra.ANULADA:
                raise ValidationError({"detail": "No se puede abonar a una compra anulada."})
            saldo = compra.saldo_pendiente()
            tipo_ret, pct_ret, monto_ret, comp_ret = _parsear_retencion(
                request.data,
                base_isr=compra.subtotal,
                base_isv=compra.impuesto,
                maximo=saldo,
            )
            total_aplicado = monto + monto_ret
            if total_aplicado <= 0:
                raise ValidationError({"monto": "El monto del abono o retención debe ser mayor que cero."})
            if total_aplicado > saldo:
                raise ValidationError(
                    {
                        "monto": (
                            f"El abono más retención (L {total_aplicado:.2f}) supera el saldo pendiente "
                            f"de la factura (L {saldo:.2f})."
                        )
                    }
                )
            pago_prov = PagoProveedor.objects.create(
                compra=compra,
                fecha=fecha_abono,
                forma_pago=forma,
                banco=banco,
                monto=monto,
                tipo_retencion=tipo_ret,
                porcentaje_retencion=pct_ret,
                monto_retencion=monto_ret,
                numero_comprobante_retencion=comp_ret,
                referencia=(request.data.get("referencia") or "").strip()[:80],
                nota=(request.data.get("nota") or "").strip()[:200],
                creado_por=request.user,
            )
            contabilizar_pago_cxp(pago_prov, usuario=request.user)
            registrar_auditoria(
                usuario=request.user,
                modulo="CXP",
                accion="ABONO_CXP",
                detalle=f"Abono {forma} a compra {compra.codigo} ({compra.proveedor.nombre}).",
                referencia=compra.codigo,
                monto=monto,
                origen="WEB",
            )

        compra = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por")
            .prefetch_related("lineas__producto", "pagos")
            .get(pk=compra_id)
        )
        return Response({"compra": _serializar_compra(compra)}, status=status.HTTP_201_CREATED)


class SolicitudAjusteCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "operate")]

    def post(self, request):
        ex = get_object_or_404(Existencia.objects.select_related("producto", "ubicacion"), pk=request.data.get("existencia_id"))
        propuesta = _d3(request.data.get("cantidad_propuesta"))
        if propuesta < 0:
            raise ValidationError({"cantidad_propuesta": "La cantidad propuesta no puede ser negativa."})
        motivo = (request.data.get("motivo") or "").strip()
        if len(motivo) < 4:
            raise ValidationError({"motivo": "Indica el motivo del ajuste de inventario."})
        sol = SolicitudAjusteInventario.objects.create(
            existencia=ex,
            cantidad_actual=ex.cantidad,
            cantidad_propuesta=propuesta,
            motivo=motivo,
            solicitado_por=request.user,
        )
        return Response({"id": sol.id, "estado": sol.estado}, status=status.HTTP_201_CREATED)


class SolicitudAjusteDecidirView(APIView):
    permission_classes = [IsAuthenticated, require_access("inventario.ingreso", "full")]

    def post(self, request, pk):
        decision = (request.data.get("decision") or "").strip().lower()
        if decision not in {"aprobar", "rechazar"}:
            raise ValidationError({"decision": "La decisión debe ser 'aprobar' o 'rechazar'."})
        comentario = (request.data.get("comentario") or "").strip()

        with transaction.atomic():
            sol = get_object_or_404(
                SolicitudAjusteInventario.objects.select_for_update().select_related("existencia__producto", "existencia__ubicacion"),
                pk=pk,
            )
            if sol.estado != "pendiente_aprobacion":
                raise ValidationError({"detail": "Esta solicitud de ajuste ya fue resuelta."})
            validar_no_auto_aprobacion(
                sol.solicitado_por_id,
                request.user,
                entidad="solicitud de ajuste de inventario",
                emergencia_flag=request.data.get("modo_emergencia"),
                motivo_emergencia=comentario,
            )
            sol.resuelto_por = request.user
            sol.resuelto_en = timezone.now()
            sol.comentario_gerencia = comentario
            if decision == "rechazar":
                sol.estado = "rechazado"
                sol.save(update_fields=["estado", "resuelto_por", "resuelto_en", "comentario_gerencia"])
                registrar_trazabilidad(
                    usuario=request.user,
                    modulo="bodega",
                    accion="ajuste_inventario_rechazado",
                    referencia=f"AJU-{sol.id:05d}",
                    detalle=(
                        f"Ajuste #{sol.id} para {sol.existencia.producto.nombre} rechazado por Gerencia "
                        f"({sol.cantidad_actual} -> {sol.cantidad_propuesta}). {comentario}"
                    ).strip(),
                    datos_anteriores={
                        "estado": "pendiente_aprobacion",
                        "cantidad": f"{sol.cantidad_actual:.3f}",
                    },
                    datos_nuevos={
                        "estado": "rechazado",
                        "cantidad_propuesta": f"{sol.cantidad_propuesta:.3f}",
                        "comentario": comentario,
                    },
                )
                return Response({"id": sol.id, "estado": sol.estado})

            try:
                verificar_periodo_abierto(timezone.localdate(), request.user, "bodega", f"AJU-{sol.id:05d}", "aprobar_ajuste")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc
            ex = Existencia.objects.select_for_update().select_related("producto", "ubicacion").get(pk=sol.existencia_id)
            nueva = sol.cantidad_propuesta
            if request.data.get("cantidad_aprobada") not in (None, ""):
                nueva = _d3(request.data.get("cantidad_aprobada"))
            if nueva < 0:
                raise ValidationError({"cantidad_aprobada": "No se permiten cantidades negativas."})
            anterior = ex.cantidad
            diff = nueva - anterior
            ub_ex = ex.ubicacion or ubicacion_default()
            prev_global_qty = (
                Existencia.objects.filter(producto=ex.producto).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            prev_loc_qty = (
                Existencia.objects.filter(producto=ex.producto, ubicacion=ub_ex).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            cu = costo_vigente_producto(ex.producto, fallback=ex.costo_unitario)
            ct = _k_d2(abs(diff) * cu)

            ex.cantidad = nueva
            ex.save(update_fields=["cantidad"])
            mov_aj = Movimiento.objects.create(
                ubicacion=ub_ex,
                tipo=TipoMovimiento.AJUSTE,
                producto=ex.producto,
                lote=ex.lote,
                fecha_vencimiento=ex.fecha_vencimiento,
                codigo_barra=ex.codigo_barra,
                cantidad=abs(diff),
                costo_unitario=cu,
                costo_total=ct,
                nota=f"Ajuste aprobado por Gerencia ({anterior} -> {nueva}): {sol.motivo}"[:200],
                creado_por=request.user,
            )
            if diff > 0:
                registrar_kardex_entrada(
                    producto=ex.producto,
                    ubicacion=ub_ex,
                    cantidad=diff,
                    costo_unitario=cu,
                    tipo_movimiento=TipoKardex.AJUSTE_ENTRADA,
                    documento=f"AJU-{sol.id:05d}",
                    lote=ex.lote,
                    nota=mov_aj.nota,
                    usuario=request.user,
                    recalcular_cpp=False,
                    fallback_global_qty=prev_global_qty,
                    fallback_loc_qty=prev_loc_qty,
                )
            elif diff < 0:
                registrar_kardex_salida(
                    producto=ex.producto,
                    ubicacion=ub_ex,
                    cantidad=abs(diff),
                    tipo_movimiento=TipoKardex.AJUSTE_SALIDA,
                    documento=f"AJU-{sol.id:05d}",
                    lote=ex.lote,
                    nota=mov_aj.nota,
                    usuario=request.user,
                    costo_unitario_override=cu,
                    fallback_global_qty=prev_global_qty,
                    fallback_loc_qty=prev_loc_qty,
                )

            sol.cantidad_propuesta = nueva
            sol.estado = "aprobado"
            sol.save(update_fields=["cantidad_propuesta", "estado", "resuelto_por", "resuelto_en", "comentario_gerencia"])
            contabilizar_ajuste_inventario(sol, diff, ct, usuario=request.user)
            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="ajuste_inventario_aprobado",
                referencia=f"AJU-{sol.id:05d}",
                detalle=(
                    f"Ajuste #{sol.id} aprobado por Gerencia en {ub_ex.nombre} para {ex.producto.nombre}: "
                    f"{anterior} -> {nueva} (costo unitario L {cu:.4f}, impacto L {ct:.2f}). {sol.motivo}"
                )[:500],
                datos_anteriores={
                    "estado": "pendiente_aprobacion",
                    "cantidad": f"{anterior:.3f}",
                    "valor": f"{_k_d2(anterior * cu):.2f}",
                },
                datos_nuevos={
                    "estado": "aprobado",
                    "cantidad": f"{nueva:.3f}",
                    "diferencia": f"{diff:.3f}",
                    "costo_unitario": f"{cu:.4f}",
                    "valor": f"{_k_d2(nueva * cu):.2f}",
                    "comentario": comentario,
                },
            )
        return Response({"id": sol.id, "estado": sol.estado})


def _serializar_reabastecimiento(sol):
    return {
        "id": sol.id,
        "codigo": sol.codigo,
        "punto_id": sol.punto_id,
        "punto_nombre": sol.punto.name,
        "estado": sol.estado,
        "estado_label": sol.get_estado_display(),
        "nota": sol.nota,
        "comentario_gerencia": sol.comentario_gerencia,
        "solicitado_por_nombre": (
            (sol.solicitado_por.get_full_name().strip() or sol.solicitado_por.username)
            if sol.solicitado_por_id
            else ""
        ),
        "decidido_por_nombre": (
            (sol.decidido_por.get_full_name().strip() or sol.decidido_por.username)
            if sol.decidido_por_id
            else ""
        ),
        "creado_en": sol.creado_en.isoformat(),
        "decidido_en": sol.decidido_en.isoformat() if sol.decidido_en else None,
        "lineas": [
            {
                "id": l.id,
                "producto_id": l.producto_id,
                "producto_codigo": l.producto.codigo or "",
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "cantidad_solicitada": f"{l.cantidad_solicitada:.3f}",
                "cantidad_aprobada": f"{l.cantidad_aprobada:.3f}" if l.cantidad_aprobada is not None else None,
            }
            for l in sol.lineas.all()
        ],
    }


class SolicitudReabastecimientoListCreateView(APIView):
    """
    Flujo de solicitud de mercancía desde un Punto de Venta hacia Gerencia.
    GET devuelve el catálogo general de Bodega (con stock en Bodega Principal) y solicitudes recientes.
    POST registra una nueva solicitud pendiente de aprobación por Gerencia.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        bp = ubicacion_default()
        stock_bp = {
            row["producto_id"]: row["total"] or Decimal("0.000")
            for row in Existencia.objects.filter(ubicacion=bp, cantidad__gt=0)
            .values("producto_id")
            .annotate(total=Sum("cantidad"))
        }
        productos = Producto.objects.filter(activo=True).order_by("nombre")
        catalogo = [
            {
                "id": p.id,
                "codigo": p.codigo or "",
                "nombre": p.nombre,
                "unidad": p.unidad,
                "unidad_codigo": p.unidad_codigo,
                "stock_bodega": f"{stock_bp.get(p.id, Decimal('0.000')):.3f}",
            }
            for p in productos
        ]

        qs = (
            SolicitudReabastecimiento.objects.select_related("punto", "solicitado_por", "decidido_por")
            .prefetch_related("lineas__producto")
            .order_by("-creado_en", "-id")
        )
        punto_id = request.query_params.get("punto")
        if punto_id:
            qs = qs.filter(punto_id=punto_id)

        return Response(
            {
                "catalogo": catalogo,
                "solicitudes": [_serializar_reabastecimiento(s) for s in qs[:20]],
            }
        )

    def post(self, request):
        from clientes.models import PuntoVenta

        if not (
            request.user.has_access("facturacion.pdv")
            or request.user.has_access("distribucion.despacho")
            or request.user.has_access("inventario.ingreso")
        ):
            raise PermissionDenied("No tienes permiso para solicitar reabastecimiento.")

        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or len(raw_lineas) == 0:
            raise ValidationError({"lineas": "Agrega al menos un producto a la solicitud."})

        nota = (request.data.get("nota") or "").strip()[:255]
        preparadas = []
        vistos = set()
        for item in raw_lineas:
            if not isinstance(item, dict):
                raise ValidationError({"lineas": "Formato de línea inválido."})
            prod = get_object_or_404(Producto, pk=item.get("producto_id"), activo=True)
            if prod.id in vistos:
                raise ValidationError({"lineas": f"El producto {prod.nombre} está repetido en la solicitud."})
            vistos.add(prod.id)
            qty = _d3(item.get("cantidad"))
            if qty <= 0:
                raise ValidationError({"lineas": f"La cantidad para {prod.nombre} debe ser mayor que cero."})
            preparadas.append((prod, qty))

        with transaction.atomic():
            sol = SolicitudReabastecimiento.objects.create(
                punto=punto,
                estado=EstadoSolicitudReabastecimiento.PENDIENTE,
                nota=nota,
                solicitado_por=request.user,
            )
            SolicitudReabastecimientoLinea.objects.bulk_create(
                [
                    SolicitudReabastecimientoLinea(
                        solicitud=sol,
                        producto=prod,
                        cantidad_solicitada=qty,
                    )
                    for prod, qty in preparadas
                ]
            )
            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="reabastecimiento_solicitado",
                referencia=sol.codigo,
                detalle=f"Solicitud {sol.codigo} de {punto.name} ({len(preparadas)} producto(s)). {nota}".strip(),
                datos_nuevos={"solicitud_id": sol.id, "punto_id": punto.id, "lineas": len(preparadas)},
            )

        sol = (
            SolicitudReabastecimiento.objects.select_related("punto", "solicitado_por", "decidido_por")
            .prefetch_related("lineas__producto")
            .get(pk=sol.pk)
        )
        return Response({"solicitud": _serializar_reabastecimiento(sol)}, status=status.HTTP_201_CREATED)


class SolicitudReabastecimientoDecidirView(APIView):
    """
    Solo Gerencia aprueba (y traslada automáticamente desde Bodega Principal al Punto de Venta en Kárdex)
    o rechaza una solicitud de reabastecimiento de Punto de Venta.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        role_code = getattr(getattr(request.user, "role", None), "code", "")
        if not (request.user.is_superuser or role_code == "gerencia"):
            raise PermissionDenied("Solo Gerencia puede aprobar o rechazar solicitudes de reabastecimiento.")

        decision = (request.data.get("decision") or "").strip().lower()
        if decision not in ("aprobar", "rechazar"):
            raise ValidationError({"decision": "La decisión debe ser 'aprobar' o 'rechazar'."})
        comentario = (request.data.get("comentario") or "").strip()[:255]

        overrides = {}
        for item in request.data.get("lineas") or []:
            if isinstance(item, dict) and item.get("producto_id") is not None:
                try:
                    overrides[int(item["producto_id"])] = _d3(item.get("cantidad_aprobada"))
                except (TypeError, ValueError):
                    pass

        with transaction.atomic():
            sol = get_object_or_404(
                SolicitudReabastecimiento.objects.select_for_update()
                .select_related("punto")
                .prefetch_related("lineas__producto"),
                pk=pk,
            )
            if sol.estado != EstadoSolicitudReabastecimiento.PENDIENTE:
                raise ValidationError({"detail": "Esta solicitud de reabastecimiento ya fue resuelta."})
            validar_no_auto_aprobacion(
                sol.solicitado_por_id,
                request.user,
                entidad="solicitud de reabastecimiento",
                emergencia_flag=request.data.get("modo_emergencia"),
                motivo_emergencia=comentario,
            )

            sol.decidido_por = request.user
            sol.decidido_en = timezone.now()
            sol.comentario_gerencia = comentario

            if decision == "rechazar":
                sol.estado = EstadoSolicitudReabastecimiento.RECHAZADA
                sol.save(update_fields=["estado", "decidido_por", "decidido_en", "comentario_gerencia"])
                registrar_trazabilidad(
                    usuario=request.user,
                    modulo="bodega",
                    accion="reabastecimiento_rechazado",
                    referencia=sol.codigo,
                    detalle=f"Solicitud {sol.codigo} de {sol.punto.name} rechazada por Gerencia. {comentario}".strip(),
                )
                return Response({"id": sol.id, "codigo": sol.codigo, "estado": sol.estado})

            bp = ubicacion_default()
            destino, _ = Ubicacion.objects.get_or_create(
                codigo=f"pos-{sol.punto.code}",
                defaults={
                    "nombre": f"POS · {sol.punto.name}",
                    "tipo": TipoUbicacion.PUNTO_VENTA,
                    "punto_venta": sol.punto,
                    "activa": True,
                },
            )
            if destino.punto_venta_id != sol.punto_id:
                destino.punto_venta = sol.punto
                destino.save(update_fields=["punto_venta"])

            trasladados = 0
            for linea in sol.lineas.all():
                qty_objetivo = overrides.get(linea.producto_id, linea.cantidad_solicitada)
                if qty_objetivo < 0:
                    raise ValidationError({"detail": f"La cantidad aprobada para {linea.producto.nombre} no puede ser negativa."})
                linea.cantidad_aprobada = qty_objetivo
                linea.save(update_fields=["cantidad_aprobada"])
                if qty_objetivo == 0:
                    continue

                lotes = list(
                    Existencia.objects.select_for_update()
                    .filter(ubicacion=bp, producto=linea.producto, cantidad__gt=0)
                    .order_by("fecha_vencimiento", "id")
                )
                disponible = sum((ex.cantidad for ex in lotes), Decimal("0.000"))
                if disponible < qty_objetivo:
                    raise ValidationError(
                        {
                            "detail": (
                                f"Stock insuficiente en {bp.nombre} para {linea.producto.nombre}: "
                                f"disponible {disponible}, requerido {qty_objetivo}."
                            )
                        }
                    )

                restante = qty_objetivo
                for ex in lotes:
                    if restante <= 0:
                        break
                    tomar = min(ex.cantidad, restante)
                    try:
                        trasladar_ubicacion(
                            existencia_id=ex.id,
                            cantidad=tomar,
                            ubicacion_destino=destino,
                            usuario=request.user,
                            nota=f"Reabastecimiento {sol.codigo} a {sol.punto.name} aprobado por Gerencia. {comentario}".strip(),
                        )
                    except StockError as exc:
                        raise ValidationError({"detail": exc.message}) from exc
                    restante -= tomar
                trasladados += 1

            if trasladados == 0:
                raise ValidationError({"detail": "Debes aprobar una cantidad mayor que cero en al menos un producto."})

            sol.estado = EstadoSolicitudReabastecimiento.APROBADA
            sol.save(update_fields=["estado", "decidido_por", "decidido_en", "comentario_gerencia"])
            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="reabastecimiento_aprobado",
                referencia=sol.codigo,
                detalle=f"Solicitud {sol.codigo} aprobada y trasladada desde {bp.nombre} a {sol.punto.name}. {comentario}".strip(),
            )

        return Response({"id": sol.id, "codigo": sol.codigo, "estado": sol.estado})


class CompraAnalizarFacturaView(APIView):
    """
    Endpoint para lectura inteligente de facturas/guías de proveedor usando Gemini 2.5 Flash
    vía REST directo (urllib.request). Si GEMINI_API_KEY no está configurada, responde con
    fallback limpio para captura manual.
    """

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        if not request.user.has_access("compras.gestionar", "operate"):
            raise PermissionDenied("No tienes permiso para analizar facturas de compra.")
        archivo = request.FILES.get("archivo") or request.FILES.get("file")
        if not archivo:
            raise ValidationError({"archivo": "Debes subir un archivo JPG, PNG o PDF de la factura o guía."})
        resultado = analizar_factura_con_gemini(archivo)
        return Response(resultado, status=status.HTTP_200_OK)


def _puede_verificar_bodega(user) -> bool:
    role_code = user.role.code if user.role_id else ""
    if user.is_superuser or role_code in (RoleCode.ADMIN, RoleCode.INVENTARIO, RoleCode.GERENCIA):
        return True
    return user.has_access("inventario.ingreso", "operate")


class BodegaRecepcionesPendientesView(APIView):
    """
    Lista las compras en estado Pendiente de comprobación en Bodega y el conteo para badges.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not (request.user.has_access("inventario.ingreso") or _puede_verificar_bodega(request.user)):
            raise PermissionDenied("No tienes permiso para ver recepciones de bodega.")

        pendientes_qs = (
            Compra.objects.filter(estado=EstadoCompra.PENDIENTE_BODEGA)
            .select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
            .prefetch_related("lineas__producto", "pagos")
            .order_by("fecha", "id")
        )
        pendientes_count = pendientes_qs.count()
        if request.query_params.get("solo_conteo") == "1":
            return Response({"pendientes_count": pendientes_count})

        recientes_qs = (
            Compra.objects.filter(estado=EstadoCompra.CONFIRMADA, recibido_en__isnull=False)
            .select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
            .prefetch_related("lineas__producto", "pagos")
            .order_by("-recibido_en", "-id")[:15]
        )
        return Response(
            {
                "pendientes_count": pendientes_count,
                "puede_confirmar": _puede_verificar_bodega(request.user),
                "pendientes": [_serializar_compra(c) for c in pendientes_qs],
                "recientes_confirmadas": [_serializar_compra(c) for c in recientes_qs],
            }
        )


class BodegaConfirmarRecepcionView(APIView):
    """
    Confirmación física obligatoria por Bodega o Gerencia:
    Compara facturado vs recibido físicamente (unidades, peso en libras, lote, vencimiento, cestas),
    registra discrepancias e ingresa oficialmente el inventario al Kárdex.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request, compra_id):
        if not _puede_verificar_bodega(request.user):
            raise PermissionDenied("Solo Bodega o Gerencia pueden confirmar la recepción física.")
        try:
            exigir_bodega_abierta("recibir físicamente mercadería en bodega")
        except StockError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list):
            raise ValidationError({"lineas": "Formato de líneas inválido."})
        lineas_by_id = {}
        for item in raw_lineas:
            if isinstance(item, dict) and item.get("linea_id"):
                lineas_by_id[int(item["linea_id"])] = item

        raw_cestas = request.data.get("cestas_recibidas")
        nota_recepcion = (request.data.get("nota_recepcion") or "").strip()[:1000]

        with transaction.atomic():
            compra = get_object_or_404(
                Compra.objects.select_for_update()
                .select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
                .prefetch_related("lineas__producto", "pagos"),
                pk=compra_id,
            )
            if compra.estado != EstadoCompra.PENDIENTE_BODEGA:
                raise ValidationError(
                    {"detail": f"Esta compra ya no está pendiente de comprobación (estado actual: {compra.get_estado_display()})."}
                )
            try:
                verificar_periodo_abierto(compra.fecha, request.user, "bodega", compra.codigo, "confirmar_compra")
            except PeriodoCerradoError as exc:
                raise ValidationError({"detail": exc.message}) from exc

            if raw_cestas in (None, ""):
                cestas_recibidas = compra.cestas_facturadas
            else:
                try:
                    cestas_recibidas = max(int(raw_cestas), 0)
                except (TypeError, ValueError) as exc:
                    raise ValidationError({"cestas_recibidas": "Número de cestas recibidas inválido."}) from exc

            discrepancias_resumen = []
            if cestas_recibidas != compra.cestas_facturadas:
                discrepancias_resumen.append(
                    f"Cestas: facturadas {compra.cestas_facturadas}, recibidas {cestas_recibidas}"
                )

            for linea in compra.lineas.all():
                payload = lineas_by_id.get(linea.id, {})
                prod = linea.producto

                raw_u = payload.get("unidades_recibidas")
                raw_p = payload.get("peso_libras_recibido")
                raw_c = payload.get("cantidad_recibida")

                unidades_rec = (
                    max(_d3(raw_u), Decimal("0.000"))
                    if raw_u not in (None, "")
                    else linea.unidades_facturadas
                )
                peso_rec = (
                    max(_d3(raw_p), Decimal("0.000"))
                    if raw_p not in (None, "")
                    else linea.peso_libras_facturado
                )
                if raw_c not in (None, ""):
                    cant_kardex = max(_d3(raw_c), Decimal("0.000"))
                elif prod.unidad == "libra":
                    cant_kardex = peso_rec if peso_rec > 0 or linea.peso_libras_facturado > 0 else linea.cantidad
                else:
                    cant_kardex = unidades_rec if unidades_rec > 0 or linea.unidades_facturadas > 0 else linea.cantidad

                lote_rec = (
                    (payload.get("lote_recibido") or "").strip()[:40]
                    if "lote_recibido" in payload
                    else linea.lote
                )
                raw_vence_rec = payload.get("fecha_vencimiento_recibida")
                if "fecha_vencimiento_recibida" in payload:
                    vence_rec = _fecha(raw_vence_rec) if raw_vence_rec else None
                else:
                    vence_rec = linea.fecha_vencimiento
                if vence_rec is not None and vence_rec < timezone.localdate():
                    raise ValidationError(
                        {"lineas": f"La fecha de vencimiento ({vence_rec.isoformat()}) de {prod.nombre} ya pasó."}
                    )

                disc_nota = (payload.get("discrepancia_nota") or "").strip()[:255]

                linea.unidades_recibidas = unidades_rec
                linea.peso_libras_recibido = peso_rec
                linea.cantidad_recibida = cant_kardex
                linea.lote_recibido = lote_rec
                linea.fecha_vencimiento_recibida = vence_rec
                linea.discrepancia_nota = disc_nota
                linea.save(
                    update_fields=[
                        "unidades_recibidas",
                        "peso_libras_recibido",
                        "cantidad_recibida",
                        "lote_recibido",
                        "fecha_vencimiento_recibida",
                        "discrepancia_nota",
                    ]
                )

                linea_diffs = []
                if unidades_rec != linea.unidades_facturadas:
                    linea_diffs.append(f"unid {linea.unidades_facturadas} -> {unidades_rec}")
                if peso_rec != linea.peso_libras_facturado:
                    linea_diffs.append(f"lb {linea.peso_libras_facturado} -> {peso_rec}")
                if lote_rec != (linea.lote or ""):
                    linea_diffs.append(f"lote '{linea.lote}' -> '{lote_rec}'")
                if vence_rec != linea.fecha_vencimiento:
                    linea_diffs.append(f"vence {linea.fecha_vencimiento} -> {vence_rec}")
                if disc_nota:
                    linea_diffs.append(disc_nota)
                if linea_diffs:
                    discrepancias_resumen.append(f"{prod.nombre}: {', '.join(linea_diffs)}")

                if cant_kardex > 0:
                    nota_mov = f"Recepción física {compra.codigo} · {compra.proveedor.nombre} · Fact {compra.numero_factura}"
                    if disc_nota:
                        nota_mov = f"{nota_mov} · {disc_nota}"
                    mov = Movimiento.objects.create(
                        ubicacion=compra.ubicacion_destino,
                        tipo=TipoMovimiento.INGRESO,
                        producto=prod,
                        lote=lote_rec,
                        fecha_vencimiento=vence_rec,
                        cantidad=cant_kardex,
                        costo_unitario=linea.costo_unitario,
                        nota=nota_mov[:200],
                        creado_por=request.user,
                    )
                    aplicar_movimiento(
                        mov,
                        registrar_kardex=True,
                        kardex_tipo=TipoKardex.COMPRA,
                        documento=f"{compra.codigo} · Fact {compra.numero_factura}",
                        recalcular_cpp=True,
                    )

            tiene_discrepancias = bool(discrepancias_resumen or nota_recepcion)
            compra.estado = EstadoCompra.CONFIRMADA
            compra.cestas_recibidas = cestas_recibidas
            compra.nota_recepcion = nota_recepcion
            compra.tiene_discrepancias = tiene_discrepancias
            compra.recibido_por = request.user
            compra.recibido_en = timezone.now()
            compra.save(
                update_fields=[
                    "estado",
                    "cestas_recibidas",
                    "nota_recepcion",
                    "tiene_discrepancias",
                    "recibido_por",
                    "recibido_en",
                ]
            )
            contabilizar_compra_confirmada(compra, usuario=request.user)

            registrar_trazabilidad(
                usuario=request.user,
                modulo="bodega",
                accion="recepcion_bodega_confirmada",
                referencia=compra.codigo,
                detalle=(
                    f"Recepción física confirmada para {compra.codigo} ({compra.proveedor.nombre}, Fact {compra.numero_factura}) "
                    f"en {compra.ubicacion_destino.nombre}. "
                    + (f"Discrepancias: {'; '.join(discrepancias_resumen)}" if discrepancias_resumen else "Sin discrepancias.")
                )[:500],
                datos_nuevos={
                    "compra_id": compra.id,
                    "cestas_recibidas": cestas_recibidas,
                    "tiene_discrepancias": tiene_discrepancias,
                    "discrepancias": discrepancias_resumen,
                },
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="BODEGA",
                accion="RECEPCION_CONFIRMADA",
                detalle=f"Recepción física confirmada para compra {compra.codigo} ({compra.proveedor.nombre}).",
                referencia=compra.codigo,
                monto=compra.total,
                origen="WEB",
            )

        compra = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por", "recibido_por")
            .prefetch_related("lineas__producto", "pagos")
            .get(pk=compra_id)
        )
        pendientes_count = Compra.objects.filter(estado=EstadoCompra.PENDIENTE_BODEGA).count()
        return Response(
            {
                "compra": _serializar_compra(compra),
                "pendientes_count": pendientes_count,
            },
            status=status.HTTP_200_OK,
        )
