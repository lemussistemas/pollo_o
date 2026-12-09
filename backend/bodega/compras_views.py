from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access
from libros.accounting import registrar_trazabilidad
from libros.models import CondicionProveedor, Proveedor
from productos.models import Producto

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
    TipoMovimiento,
    TipoUbicacion,
    Ubicacion,
)
from .services import StockError, aplicar_movimiento, trasladar_ubicacion, ubicacion_default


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


def _serializar_compra(c):
    pagado = c.pagado()
    saldo = c.saldo_pendiente()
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
        "subtotal": f"{c.subtotal:.2f}",
        "impuesto": f"{c.impuesto:.2f}",
        "total": f"{c.total:.2f}",
        "pagado": f"{pagado:.2f}",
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
                "costo_unitario": f"{l.costo_unitario:.4f}",
                "tasa_impuesto": f"{l.tasa_impuesto:.2f}",
                "base_imponible": f"{l.base_imponible:.2f}",
                "impuesto_monto": f"{l.impuesto_monto:.2f}",
                "total_linea": f"{l.total_linea:.2f}",
                "lote": l.lote,
                "fecha_vencimiento": l.fecha_vencimiento.isoformat() if l.fecha_vencimiento else None,
            }
            for l in c.lineas.all()
        ],
        "pagos": [
            {
                "id": p.id,
                "fecha": p.fecha.isoformat(),
                "forma_pago": p.forma_pago,
                "monto": f"{p.monto:.2f}",
                "referencia": p.referencia,
                "nota": p.nota,
            }
            for p in c.pagos.all()
        ],
    }


class UbicacionListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ubicacion_default()
        Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO},
        )
        ubicaciones = list(Ubicacion.objects.filter(activa=True).order_by("tipo", "nombre"))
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
        existencia_id = request.data.get("existencia_id")
        destino_id = request.data.get("ubicacion_destino_id")
        cantidad = _d3(request.data.get("cantidad"))
        nota = (request.data.get("nota") or "").strip()
        destino = get_object_or_404(Ubicacion, pk=destino_id, activa=True)
        try:
            origen, dest, _ms, _me = trasladar_ubicacion(
                existencia_id=existencia_id,
                cantidad=cantidad,
                ubicacion_destino=destino,
                usuario=request.user,
                nota=nota,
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
        qs = Proveedor.objects.all().order_by("nombre")
        solo_activos = request.query_params.get("activos")
        if solo_activos == "1":
            qs = qs.filter(activo=True)
        return Response({"proveedores": [_serializar_proveedor(p) for p in qs]})

    def post(self, request):
        if not (request.user.has_access("inventario.ingreso", "operate") or request.user.has_access("contabilidad.libros", "operate")):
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
        if not (request.user.has_access("inventario.ingreso", "operate") or request.user.has_access("contabilidad.libros", "operate")):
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


class CompraListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ubicacion_default()
        Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO},
        )
        qs = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por")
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
        return Response(
            {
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
        if not (request.user.has_access("inventario.ingreso", "operate") or request.user.has_access("contabilidad.libros", "operate")):
            raise PermissionDenied("No tienes permiso para registrar compras.")

        proveedor = get_object_or_404(Proveedor, pk=request.data.get("proveedor_id"), activo=True)
        numero_factura = (request.data.get("numero_factura") or "").strip()
        if not numero_factura:
            raise ValidationError({"numero_factura": "El número de factura del proveedor es obligatorio."})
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

        lineas_prep = []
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
            tasa = prod.tasa_impuesto
            base = _d2(cant * costo)
            imp = _d2(base * tasa / Decimal("100"))
            tot = base + imp
            lote = (item.get("lote") or "").strip()
            vence = _fecha(item.get("fecha_vencimiento")) if item.get("fecha_vencimiento") else None
            subtotal_acc += base
            impuesto_acc += imp
            total_acc += tot
            lineas_prep.append((prod, cant, costo, tasa, base, imp, tot, lote, vence))

        try:
            with transaction.atomic():
                compra = Compra.objects.create(
                    proveedor=proveedor,
                    numero_factura=numero_factura,
                    fecha=fecha_compra,
                    fecha_vencimiento=fecha_venc,
                    condicion_pago=condicion,
                    ubicacion_destino=ubicacion,
                    estado=EstadoCompra.CONFIRMADA,
                    subtotal=subtotal_acc,
                    impuesto=impuesto_acc,
                    total=total_acc,
                    nota=(request.data.get("nota") or "").strip()[:255],
                    creado_por=request.user,
                )
                for prod, cant, costo, tasa, base, imp, tot, lote, vence in lineas_prep:
                    CompraLinea.objects.create(
                        compra=compra,
                        producto=prod,
                        cantidad=cant,
                        costo_unitario=costo,
                        tasa_impuesto=tasa,
                        base_imponible=base,
                        impuesto_monto=imp,
                        total_linea=tot,
                        lote=lote,
                        fecha_vencimiento=vence,
                    )
                    mov = Movimiento.objects.create(
                        ubicacion=ubicacion,
                        tipo=TipoMovimiento.INGRESO,
                        producto=prod,
                        lote=lote,
                        fecha_vencimiento=vence,
                        cantidad=cant,
                        costo_unitario=costo,
                        nota=f"Compra {compra.codigo} · {proveedor.nombre} · Fact {numero_factura}"[:200],
                        creado_por=request.user,
                    )
                    aplicar_movimiento(mov)

                if condicion == CondicionCompra.CONTADO:
                    PagoProveedor.objects.create(
                        compra=compra,
                        fecha=fecha_compra,
                        forma_pago=request.data.get("forma_pago") or "transferencia",
                        monto=total_acc,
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
            accion="compra_registrada",
            referencia=compra.codigo,
            detalle=f"Compra {compra.codigo} ({proveedor.nombre}, Fact {numero_factura}) recibida en {ubicacion.nombre} por L {total_acc:.2f}.",
            datos_nuevos={"compra_id": compra.id, "total": f"{total_acc:.2f}", "condicion": condicion},
        )
        compra = (
            Compra.objects.select_related("proveedor", "ubicacion_destino", "creado_por")
            .prefetch_related("lineas__producto", "pagos")
            .get(pk=compra.pk)
        )
        return Response({"compra": _serializar_compra(compra)}, status=status.HTTP_201_CREATED)


class CxPListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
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
        if not (request.user.has_access("inventario.ingreso", "operate") or request.user.has_access("contabilidad.libros", "operate")):
            raise PermissionDenied("No tienes permiso para registrar pagos a proveedores.")
        monto = _d2(request.data.get("monto"))
        if monto <= 0:
            raise ValidationError({"monto": "El monto del abono debe ser mayor que cero."})
        forma = (request.data.get("forma_pago") or "transferencia").strip()
        if forma not in {"efectivo", "transferencia", "cheque"}:
            raise ValidationError({"forma_pago": "Forma de pago inválida (efectivo, transferencia o cheque)."})

        with transaction.atomic():
            compra = get_object_or_404(Compra.objects.select_for_update(), pk=compra_id)
            if compra.estado == EstadoCompra.ANULADA:
                raise ValidationError({"detail": "No se puede abonar a una compra anulada."})
            saldo = compra.saldo_pendiente()
            if monto > saldo:
                raise ValidationError(
                    {"monto": f"El abono (L {monto:.2f}) supera el saldo pendiente de la factura (L {saldo:.2f})."}
                )
            PagoProveedor.objects.create(
                compra=compra,
                fecha=_fecha(request.data.get("fecha")),
                forma_pago=forma,
                monto=monto,
                referencia=(request.data.get("referencia") or "").strip()[:80],
                nota=(request.data.get("nota") or "").strip()[:200],
                creado_por=request.user,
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
            sol.resuelto_por = request.user
            sol.resuelto_en = timezone.now()
            sol.comentario_gerencia = comentario
            if decision == "rechazar":
                sol.estado = "rechazado"
                sol.save(update_fields=["estado", "resuelto_por", "resuelto_en", "comentario_gerencia"])
                return Response({"id": sol.id, "estado": sol.estado})

            ex = Existencia.objects.select_for_update().get(pk=sol.existencia_id)
            nueva = sol.cantidad_propuesta
            if request.data.get("cantidad_aprobada") not in (None, ""):
                nueva = _d3(request.data.get("cantidad_aprobada"))
            if nueva < 0:
                raise ValidationError({"cantidad_aprobada": "No se permiten cantidades negativas."})
            diff = nueva - ex.cantidad
            ex.cantidad = nueva
            ex.save(update_fields=["cantidad"])
            Movimiento.objects.create(
                ubicacion=ex.ubicacion or ubicacion_default(),
                tipo=TipoMovimiento.AJUSTE,
                producto=ex.producto,
                lote=ex.lote,
                fecha_vencimiento=ex.fecha_vencimiento,
                codigo_barra=ex.codigo_barra,
                cantidad=abs(diff),
                costo_unitario=ex.costo_unitario,
                nota=f"Ajuste aprobado por Gerencia ({sol.cantidad_actual} -> {nueva}): {sol.motivo}"[:200],
                creado_por=request.user,
            )
            sol.cantidad_propuesta = nueva
            sol.estado = "aprobado"
            sol.save(update_fields=["cantidad_propuesta", "estado", "resuelto_por", "resuelto_en", "comentario_gerencia"])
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
