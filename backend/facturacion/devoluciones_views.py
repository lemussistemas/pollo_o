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
from bodega.kardex import (
    costo_vigente_producto,
    registrar_kardex_entrada,
    registrar_kardex_salida,
    ubicacion_de_punto,
)
from bodega.models import Existencia, TipoKardex, TipoUbicacion
from bodega.services import ubicacion_default, verificar_stock_minimo
from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from libros.motor_contable import contabilizar_devolucion_cliente
from productos.models import Producto

from .models import (
    DecisionDevolucionCliente,
    DestinoProductoDevuelto,
    DevolucionCliente,
    DevolucionClienteLinea,
    EstadoDevolucionCliente,
    EstadoFactura,
    EstadoNota,
    EstadoTurnoCaja,
    Factura,
    FacturaLinea,
    FormaPago,
    MovimientoCaja,
    NotaCredito,
    NotaCreditoLinea,
    TurnoCaja,
)
from .services import _revertir_linea_kardex, cerrar_documento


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


def _puede_decidir_devolucion(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    if user.is_superuser or role_code in ("admin", "gerencia"):
        return True
    return user.has_access("facturacion.pdv", "full")


def _serializar_devolucion_cliente(d: DevolucionCliente):
    return {
        "id": d.id,
        "codigo": d.codigo,
        "factura_id": d.factura_id,
        "factura_codigo": d.factura.codigo,
        "factura_fecha": d.factura.fecha.isoformat(),
        "factura_condicion": d.factura.condicion,
        "cliente_id": d.cliente_id,
        "cliente_nombre": d.cliente.nombre,
        "punto_nombre": d.factura.punto.name if d.factura.punto_id else "",
        "fecha_solicitud": d.fecha_solicitud.isoformat(),
        "es_dia_diferente": d.es_dia_diferente,
        "motivo": d.motivo,
        "estado": d.estado,
        "estado_label": d.get_estado_display(),
        "decision": d.decision,
        "decision_label": d.get_decision_display() if d.decision else "",
        "destino_producto": d.destino_producto,
        "destino_producto_label": d.get_destino_producto_display(),
        "tratamiento_contable": d.tratamiento_contable,
        "forma_reembolso": d.forma_reembolso,
        "banco_reembolso": d.banco_reembolso,
        "monto_devuelto": f"{d.monto_devuelto:.2f}",
        "producto_reemplazo_id": d.producto_reemplazo_id,
        "producto_reemplazo_nombre": d.producto_reemplazo.nombre if d.producto_reemplazo_id else "",
        "cantidad_reemplazo": f"{d.cantidad_reemplazo:.3f}",
        "monto_reemplazo": f"{d.monto_reemplazo:.2f}",
        "nota_credito_id": d.nota_credito_id,
        "nota_credito_codigo": d.nota_credito.codigo if d.nota_credito_id else "",
        "comentario_gerencia": d.comentario_gerencia,
        "solicitado_por_nombre": (
            (d.solicitado_por.get_full_name().strip() or d.solicitado_por.username)
            if d.solicitado_por_id
            else ""
        ),
        "resuelto_por_nombre": (
            (d.resuelto_por.get_full_name().strip() or d.resuelto_por.username)
            if d.resuelto_por_id
            else ""
        ),
        "creado_en": d.creado_en.isoformat(),
        "resuelto_en": d.resuelto_en.isoformat() if d.resuelto_en else None,
        "lineas": [
            {
                "id": l.id,
                "factura_linea_id": l.factura_linea_id,
                "producto_id": l.producto_id,
                "producto_codigo": l.producto.codigo or "",
                "producto_nombre": l.producto.nombre,
                "unidad": l.producto.unidad,
                "cantidad": f"{l.cantidad:.3f}",
                "precio_unitario": f"{l.precio_unitario:.2f}",
                "importe": f"{l.importe:.2f}",
                "costo_unitario": f"{l.costo_unitario:.4f}",
                "costo_total": f"{l.costo_total:.2f}",
            }
            for l in d.lineas.all()
        ],
    }


def _producto_de_factura_linea(fl: FacturaLinea) -> Producto:
    if fl.existencia_pos_id:
        return fl.existencia_pos.producto
    if fl.despacho_linea_id:
        return fl.despacho_linea.linea.producto
    return fl.carga_linea.producto


def _resolver_devolucion_atomic(devolucion: DevolucionCliente, payload: dict, usuario):
    accion = (payload.get("accion") or "resolver").strip().lower()
    comentario = (payload.get("comentario_gerencia") or payload.get("comentario") or "").strip()[:1000]

    if accion == "rechazar":
        devolucion.estado = EstadoDevolucionCliente.RECHAZADA
        devolucion.comentario_gerencia = comentario
        devolucion.resuelto_por = usuario
        devolucion.resuelto_en = timezone.now()
        devolucion.save(update_fields=["estado", "comentario_gerencia", "resuelto_por", "resuelto_en"])
        registrar_trazabilidad(
            usuario=usuario,
            modulo="facturacion",
            accion="devolucion_cliente_rechazada",
            referencia=devolucion.codigo,
            detalle=f"Devolución {devolucion.codigo} ({devolucion.factura.codigo}) rechazada por Gerencia. {comentario}".strip(),
        )
        return devolucion

    decision = (payload.get("decision") or "").strip()
    if decision not in DecisionDevolucionCliente.values:
        raise ValidationError({"decision": "Selecciona una decisión válida de Gerencia."})

    destino = (payload.get("destino_producto") or DestinoProductoDevuelto.PERDIDA_MERMA).strip()
    if destino not in DestinoProductoDevuelto.values:
        raise ValidationError({"destino_producto": "Selecciona si el producto reingresa a inventario o pasa a pérdida."})

    hoy = timezone.localdate()
    try:
        verificar_periodo_abierto(hoy, usuario, "facturacion", devolucion.codigo, "resolver_devolucion_cliente")
    except PeriodoCerradoError as exc:
        raise ValidationError({"detail": exc.message}) from exc

    factura = Factura.objects.select_for_update().select_related("cliente", "punto").get(pk=devolucion.factura_id)
    if factura.estado != EstadoFactura.VIGENTE:
        raise ValidationError({"detail": "No se puede resolver una devolución sobre una factura anulada."})

    lineas_dev = list(devolucion.lineas.select_related("factura_linea", "producto").all())
    costo_reingreso = Decimal("0.00")
    costo_perdida = Decimal("0.00")

    # 1. Procesar el producto devuelto por el cliente (reingreso físico vs pérdida/merma)
    for dl in lineas_dev:
        fl = dl.factura_linea
        if destino == DestinoProductoDevuelto.REINGRESO_INVENTARIO:
            _cu, ct_rev = _revertir_linea_kardex(
                factura,
                fl,
                dl.cantidad,
                tipo_kardex=TipoKardex.DEVOLUCION_CLIENTE,
                documento=devolucion.codigo,
                nota=f"Reingreso por devolución {devolucion.codigo} ({factura.codigo})",
                usuario=usuario,
            )
            costo_reingreso += ct_rev
        else:
            costo_perdida += dl.costo_total

    # 2. Procesar entrega de producto de reemplazo o reembolso/Nota de Crédito
    nota_creada = None
    prod_reemp = None
    cant_reemp = Decimal("0.000")
    monto_reemp = Decimal("0.00")
    costo_reemp = Decimal("0.00")
    base_reemp = Decimal("0.00")
    isv_reemp = Decimal("0.00")
    tasa_reemp = Decimal("0.00")
    forma_reembolso = ""
    banco_reembolso = ""

    ub_pos = ubicacion_de_punto(factura.punto)
    ub_bp = ubicacion_default()

    def _descontar_inventario_reemplazo(producto_obj: Producto, cantidad_obj: Decimal, nota_txt: str):
        nonlocal costo_reemp
        # Buscar primero en POS del punto y luego en Bodega Principal / Cuarto Frío
        ubicaciones_orden = [ub_pos, ub_bp]
        lotes = list(
            Existencia.objects.select_for_update()
            .filter(producto=producto_obj, cantidad__gt=0)
            .filter(ubicacion__in=ubicaciones_orden)
            .order_by("ubicacion_id", "fecha_vencimiento", "id")
        )
        disponible = sum((e.cantidad for e in lotes), Decimal("0.000"))
        if disponible < cantidad_obj:
            # Fallback a cualquier bodega habilitada
            lotes = list(
                Existencia.objects.select_for_update()
                .filter(
                    producto=producto_obj,
                    cantidad__gt=0,
                    ubicacion__tipo__in=[
                        TipoUbicacion.PUNTO_VENTA,
                        TipoUbicacion.BODEGA_PRINCIPAL,
                        TipoUbicacion.CUARTO_FRIO,
                    ],
                )
                .order_by("fecha_vencimiento", "id")
            )
            disponible = sum((e.cantidad for e in lotes), Decimal("0.000"))
        if disponible < cantidad_obj:
            raise ValidationError(
                {
                    "detail": (
                        f"Stock insuficiente para entregar reemplazo de {producto_obj.nombre}: "
                        f"disponible {disponible}, requerido {cantidad_obj}."
                    )
                }
            )
        restante = cantidad_obj
        for ex in lotes:
            if restante <= 0:
                break
            tomar = min(ex.cantidad, restante)
            ub_ex = ex.ubicacion or ub_bp
            prev_global = (
                Existencia.objects.filter(producto=producto_obj).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            prev_loc = (
                Existencia.objects.filter(producto=producto_obj, ubicacion=ub_ex).aggregate(t=Sum("cantidad"))["t"]
                or Decimal("0.000")
            )
            ex.cantidad -= tomar
            ex.save(update_fields=["cantidad"])
            _k, _cu, ct_out = registrar_kardex_salida(
                producto=producto_obj,
                ubicacion=ub_ex,
                cantidad=tomar,
                tipo_movimiento=TipoKardex.DEVOLUCION_CLIENTE,
                documento=devolucion.codigo,
                lote=ex.lote,
                nota=nota_txt,
                usuario=usuario,
                fallback_global_qty=prev_global,
                fallback_loc_qty=prev_loc,
            )
            costo_reemp += ct_out
            verificar_stock_minimo(producto_obj, ub_ex, origen="DEVOLUCION_CLIENTE", referencia=devolucion.codigo, usuario=usuario)
            restante -= tomar

    if decision == DecisionDevolucionCliente.CAMBIO_MISMO_PRODUCTO:
        for dl in lineas_dev:
            _descontar_inventario_reemplazo(
                dl.producto,
                dl.cantidad,
                f"Cambio mismo producto {devolucion.codigo} ({factura.codigo})",
            )
        tratamiento_contable = "perdida" if costo_perdida > 0 else "cambio_directo"

    elif decision == DecisionDevolucionCliente.CAMBIO_OTRO_PRODUCTO:
        prod_id = payload.get("producto_reemplazo_id")
        if not prod_id:
            raise ValidationError({"producto_reemplazo_id": "Selecciona el producto sustituto para el cambio."})
        prod_reemp = get_object_or_404(Producto, pk=prod_id, activo=True)
        raw_cant = payload.get("cantidad_reemplazo")
        precio_reemp = prod_reemp.precio_para(factura.cliente) or prod_reemp.precio_base or Decimal("0.00")
        tasa_reemp = Decimal(prod_reemp.tasa_impuesto or 0)
        if raw_cant not in (None, ""):
            cant_reemp = _d3(raw_cant)
        else:
            # Calcular cantidad equivalente que cubra lo pagado por el cliente
            factor_isv = Decimal("1.00") + (tasa_reemp / Decimal("100.00"))
            precio_con_isv = precio_reemp * factor_isv
            if precio_con_isv <= 0:
                raise ValidationError({"detail": f"El producto {prod_reemp.nombre} no tiene precio configurado."})
            cant_reemp = (devolucion.monto_devuelto / precio_con_isv).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)

        if cant_reemp <= 0:
            raise ValidationError({"cantidad_reemplazo": "La cantidad de reemplazo debe ser mayor que cero."})

        base_reemp = _d2(cant_reemp * precio_reemp)
        isv_reemp = _d2(base_reemp * tasa_reemp / Decimal("100.00"))
        monto_reemp = _d2(base_reemp + isv_reemp)

        _descontar_inventario_reemplazo(
            prod_reemp,
            cant_reemp,
            f"Cambio por otro producto {devolucion.codigo} ({factura.codigo})",
        )

        # Emitir Nota de Crédito fechada HOY sobre la factura original para trazabilidad fiscal/CxC sin alterar días anteriores
        nota_creada = NotaCredito.objects.create(
            factura=factura,
            fecha=hoy,
            motivo=f"Cambio de producto {devolucion.codigo}: {devolucion.motivo[:120]}",
            total=devolucion.monto_devuelto,
            creado_por=usuario,
        )
        NotaCreditoLinea.objects.bulk_create(
            [
                NotaCreditoLinea(
                    nota=nota_creada,
                    factura_linea=dl.factura_linea,
                    cantidad=dl.cantidad,
                    importe=dl.importe,
                    costo_unitario=dl.costo_unitario,
                    costo_total=dl.costo_total,
                )
                for dl in lineas_dev
            ]
        )
        tratamiento_contable = "nota_credito_y_perdida" if costo_perdida > 0 else "nota_credito"

    else:
        # DEVOLVER_DINERO
        forma_reembolso = (payload.get("forma_reembolso") or "").strip()
        if not forma_reembolso:
            forma_reembolso = "nota_credito_cxc" if factura.saldo() > 0 else "efectivo"
        if forma_reembolso not in ("efectivo", "transferencia", "nota_credito_cxc"):
            raise ValidationError({"forma_reembolso": "Forma de reembolso inválida."})
        banco_reembolso = (payload.get("banco_reembolso") or "").strip()[:40]

        nota_creada = NotaCredito.objects.create(
            factura=factura,
            fecha=hoy,
            motivo=f"Devolución {devolucion.codigo}: {devolucion.motivo[:120]}",
            total=devolucion.monto_devuelto,
            creado_por=usuario,
        )
        NotaCreditoLinea.objects.bulk_create(
            [
                NotaCreditoLinea(
                    nota=nota_creada,
                    factura_linea=dl.factura_linea,
                    cantidad=dl.cantidad,
                    importe=dl.importe,
                    costo_unitario=dl.costo_unitario,
                    costo_total=dl.costo_total,
                )
                for dl in lineas_dev
            ]
        )
        cerrar_documento(factura)

        if forma_reembolso == "efectivo" and devolucion.monto_devuelto > 0:
            turno = TurnoCaja.objects.select_for_update().filter(punto=factura.punto, estado=EstadoTurnoCaja.ABIERTA).first()
            if turno is None:
                raise ValidationError(
                    {
                        "detail": (
                            f"No hay una caja abierta en {factura.punto.name}. "
                            "Abre un turno de caja antes de procesar un reembolso en efectivo."
                        )
                    }
                )
            MovimientoCaja.objects.create(
                turno=turno,
                tipo="egreso",
                forma=FormaPago.EFECTIVO,
                monto=devolucion.monto_devuelto,
                factura=factura,
                referencia=devolucion.codigo,
                nota=f"Reembolso devolución {devolucion.codigo} ({factura.codigo})",
                creado_por=usuario,
            )

        tratamiento_contable = "nota_credito_y_perdida" if costo_perdida > 0 else "nota_credito"

    devolucion.estado = EstadoDevolucionCliente.RESUELTA
    devolucion.decision = decision
    devolucion.destino_producto = destino
    devolucion.tratamiento_contable = tratamiento_contable
    devolucion.forma_reembolso = forma_reembolso
    devolucion.banco_reembolso = banco_reembolso
    devolucion.producto_reemplazo = prod_reemp
    devolucion.cantidad_reemplazo = cant_reemp
    devolucion.monto_reemplazo = monto_reemp
    devolucion.nota_credito = nota_creada
    devolucion.comentario_gerencia = comentario
    devolucion.resuelto_por = usuario
    devolucion.resuelto_en = timezone.now()
    devolucion.save(
        update_fields=[
            "estado",
            "decision",
            "destino_producto",
            "tratamiento_contable",
            "forma_reembolso",
            "banco_reembolso",
            "producto_reemplazo",
            "cantidad_reemplazo",
            "monto_reemplazo",
            "nota_credito",
            "comentario_gerencia",
            "resuelto_por",
            "resuelto_en",
        ]
    )

    contabilizar_devolucion_cliente(
        devolucion,
        fecha_asiento=hoy,
        costo_reingreso=costo_reingreso,
        costo_perdida=costo_perdida,
        costo_reemplazo=costo_reemp,
        base_reemplazo=base_reemp,
        isv_reemplazo=isv_reemp,
        tasa_reemplazo=tasa_reemp,
        usuario=usuario,
    )

    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="devolucion_cliente_resuelta",
        referencia=devolucion.codigo,
        detalle=(
            f"Devolución {devolucion.codigo} ({factura.codigo}, día diferente={devolucion.es_dia_diferente}) "
            f"resuelta: {devolucion.get_decision_display()} · {devolucion.get_destino_producto_display()}."
        ),
        datos_nuevos={
            "decision": decision,
            "destino_producto": destino,
            "tratamiento_contable": tratamiento_contable,
            "monto_devuelto": f"{devolucion.monto_devuelto:.2f}",
        },
    )
    registrar_auditoria(
        usuario=usuario,
        modulo="FACTURACION",
        accion="DEVOLUCION_CLIENTE_RESUELTA",
        detalle=f"Devolución {devolucion.codigo} resuelta ({decision}).",
        referencia=devolucion.codigo,
        monto=devolucion.monto_devuelto,
        origen="WEB",
    )
    return devolucion


class DevolucionClienteListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not (
            request.user.has_access("facturacion.pdv")
            or request.user.has_access("facturacion.ruta")
            or _puede_decidir_devolucion(request.user)
        ):
            raise PermissionDenied("No tienes permiso para consultar devoluciones de clientes.")

        qs = (
            DevolucionCliente.objects.select_related(
                "factura__punto",
                "cliente",
                "producto_reemplazo",
                "nota_credito",
                "solicitado_por",
                "resuelto_por",
            )
            .prefetch_related("lineas__producto", "lineas__factura_linea")
            .order_by("-creado_en", "-id")
        )
        estado = request.query_params.get("estado")
        if estado:
            qs = qs.filter(estado=estado)
        factura_id = request.query_params.get("factura_id")
        if factura_id:
            qs = qs.filter(factura_id=factura_id)

        productos_reemplazo = [
            {
                "id": p.id,
                "codigo": p.codigo or "",
                "nombre": p.nombre,
                "unidad": p.unidad,
                "precio_base": f"{(p.precio_base or Decimal('0.00')):.2f}",
                "tasa_impuesto": f"{(p.tasa_impuesto or Decimal('0.00')):.2f}",
            }
            for p in Producto.objects.filter(activo=True).order_by("nombre")
        ]

        return Response(
            {
                "puede_decidir": _puede_decidir_devolucion(request.user),
                "devoluciones": [_serializar_devolucion_cliente(d) for d in qs[:50]],
                "productos_reemplazo": productos_reemplazo,
            }
        )

    def post(self, request):
        if not (
            request.user.has_access("facturacion.pdv", "operate")
            or request.user.has_access("facturacion.ruta", "own")
            or _puede_decidir_devolucion(request.user)
        ):
            raise PermissionDenied("No tienes permiso para registrar devoluciones de clientes.")

        factura_id = request.data.get("factura_id")
        motivo = (request.data.get("motivo") or "").strip()
        if len(motivo) < 4:
            raise ValidationError({"motivo": "Indica el motivo de la devolución del cliente."})
        raw_lineas = request.data.get("lineas") or []
        if not isinstance(raw_lineas, list) or not raw_lineas:
            raise ValidationError({"lineas": "Selecciona al menos un producto devuelto."})

        with transaction.atomic():
            factura = get_object_or_404(
                Factura.objects.select_for_update()
                .select_related("cliente", "punto")
                .prefetch_related(
                    "lineas__existencia_pos__producto",
                    "lineas__despacho_linea__linea__producto",
                    "lineas__carga_linea__producto",
                ),
                pk=factura_id,
            )
            if factura.estado != EstadoFactura.VIGENTE:
                raise ValidationError({"detail": "No se pueden registrar devoluciones sobre una factura anulada."})

            lineas_map = {l.id: l for l in factura.lineas.all()}
            ya_devuelto = {}
            for row in (
                DevolucionClienteLinea.objects.filter(
                    devolucion__factura=factura,
                    devolucion__estado__in=[EstadoDevolucionCliente.PENDIENTE, EstadoDevolucionCliente.RESUELTA],
                )
                .values("factura_linea_id")
                .annotate(total=Sum("cantidad"))
            ):
                ya_devuelto[row["factura_linea_id"]] = row["total"] or Decimal("0.000")

            hoy = timezone.localdate()
            es_dia_diferente = hoy != factura.fecha
            preparadas = []
            monto_total = Decimal("0.00")
            vistos = set()

            for item in raw_lineas:
                if not isinstance(item, dict):
                    raise ValidationError({"lineas": "Formato de línea inválido."})
                fl_id = int(item.get("factura_linea_id") or 0)
                if fl_id in vistos:
                    raise ValidationError({"lineas": "Hay líneas repetidas en la devolución."})
                vistos.add(fl_id)
                fl = lineas_map.get(fl_id)
                if fl is None:
                    raise ValidationError({"lineas": f"La línea {fl_id} no pertenece a la factura {factura.codigo}."})
                qty = _d3(item.get("cantidad"))
                if qty <= 0:
                    continue
                disponible = fl.cantidad - ya_devuelto.get(fl.id, Decimal("0.000"))
                if qty > disponible:
                    raise ValidationError(
                        {"lineas": f"La cantidad a devolver ({qty}) supera lo disponible en la factura ({disponible})."}
                    )
                prod = _producto_de_factura_linea(fl)
                importe_prop = _d2(fl.importe * qty / fl.cantidad) if fl.cantidad > 0 else Decimal("0.00")
                cu = fl.costo_unitario if fl.costo_unitario > 0 else costo_vigente_producto(prod)
                ct = _d2(qty * cu)
                precio_u = fl.precio_aplicado if fl.precio_aplicado > 0 else fl.precio
                monto_total += importe_prop
                preparadas.append((fl, prod, qty, precio_u, importe_prop, cu, ct))

            if not preparadas:
                raise ValidationError({"lineas": "Ingresa una cantidad mayor que cero en al menos una línea."})

            devolucion = DevolucionCliente.objects.create(
                factura=factura,
                cliente=factura.cliente,
                fecha_solicitud=hoy,
                es_dia_diferente=es_dia_diferente,
                motivo=motivo,
                estado=EstadoDevolucionCliente.PENDIENTE,
                monto_devuelto=_d2(monto_total),
                solicitado_por=request.user,
            )
            DevolucionClienteLinea.objects.bulk_create(
                [
                    DevolucionClienteLinea(
                        devolucion=devolucion,
                        factura_linea=fl,
                        producto=prod,
                        cantidad=qty,
                        precio_unitario=precio_u,
                        importe=importe_prop,
                        costo_unitario=cu,
                        costo_total=ct,
                    )
                    for fl, prod, qty, precio_u, importe_prop, cu, ct in preparadas
                ]
            )

            registrar_trazabilidad(
                usuario=request.user,
                modulo="facturacion",
                accion="devolucion_cliente_solicitada",
                referencia=devolucion.codigo,
                detalle=(
                    f"Solicitud de devolución {devolucion.codigo} sobre {factura.codigo} "
                    f"({factura.cliente.nombre}) por L {devolucion.monto_devuelto:.2f}. "
                    f"Día diferente: {'Sí' if es_dia_diferente else 'No'}."
                ),
            )

            if request.data.get("resolver_inmediato") and _puede_decidir_devolucion(request.user):
                _resolver_devolucion_atomic(devolucion, request.data, request.user)

        dev_ref = (
            DevolucionCliente.objects.select_related(
                "factura__punto",
                "cliente",
                "producto_reemplazo",
                "nota_credito",
                "solicitado_por",
                "resuelto_por",
            )
            .prefetch_related("lineas__producto", "lineas__factura_linea")
            .get(pk=devolucion.pk)
        )
        return Response({"devolucion": _serializar_devolucion_cliente(dev_ref)}, status=status.HTTP_201_CREATED)


class DevolucionClienteDecidirView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_decidir_devolucion(request.user):
            raise PermissionDenied("Solo Gerencia o Administración puede decidir devoluciones de clientes.")

        with transaction.atomic():
            devolucion = get_object_or_404(
                DevolucionCliente.objects.select_for_update()
                .select_related("factura__punto", "cliente")
                .prefetch_related("lineas__producto", "lineas__factura_linea"),
                pk=pk,
            )
            if devolucion.estado != EstadoDevolucionCliente.PENDIENTE:
                raise ValidationError({"detail": f"Esta devolución ya fue resuelta ({devolucion.get_estado_display()})."})

            _resolver_devolucion_atomic(devolucion, request.data, request.user)

        dev_ref = (
            DevolucionCliente.objects.select_related(
                "factura__punto",
                "cliente",
                "producto_reemplazo",
                "nota_credito",
                "solicitado_por",
                "resuelto_por",
            )
            .prefetch_related("lineas__producto", "lineas__factura_linea")
            .get(pk=pk)
        )
        return Response({"devolucion": _serializar_devolucion_cliente(dev_ref)})
