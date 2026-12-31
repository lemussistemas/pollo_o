import calendar
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from bodega.models import KardexMovimiento, Movimiento, TipoKardex, TipoMovimiento, Ubicacion
from clientes.models import PuntoVenta, Zona
from distribucion.models import Carga, GastoDirectoRuta, Ruta, Vehiculo
from facturacion.models import (
    DestinoProductoDevuelto,
    DevolucionClienteLinea,
    EstadoDevolucionCliente,
    EstadoFactura,
    EstadoNota,
    Factura,
    TipoPrecioLinea,
    TurnoCaja,
)

User = get_user_model()

ZERO = Decimal("0.00")
ZERO_QTY = Decimal("0.000")


def _q2(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q3(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _pct(numerador: Decimal, denominador: Decimal) -> Decimal:
    if denominador and denominador > 0:
        return ((numerador / denominador) * Decimal("100.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    if numerador and numerador > 0:
        return Decimal("100.00")
    return ZERO


def _rango_datetime_local(desde: date, hasta: date) -> tuple[datetime, datetime]:
    tz = timezone.get_current_timezone()
    inicio = timezone.make_aware(datetime.combine(desde, time.min), tz)
    fin = timezone.make_aware(datetime.combine(hasta, time.max), tz)
    return inicio, fin


def _parse_date(val: str, field_name: str) -> date:
    try:
        return date.fromisoformat(val.strip())
    except ValueError as exc:
        raise ValidationError({field_name: "Formato de fecha inválido (YYYY-MM-DD)."}) from exc


def _parse_rango_filtros(params) -> dict:
    hoy = timezone.localdate()
    mes_raw = (params.get("mes") or "").strip()
    desde_raw = (params.get("desde") or "").strip()
    hasta_raw = (params.get("hasta") or "").strip()

    if mes_raw and not desde_raw and not hasta_raw:
        try:
            year_s, month_s = mes_raw.split("-", 1)
            y, m = int(year_s), int(month_s)
            if not (1 <= m <= 12):
                raise ValueError
            last_day = calendar.monthrange(y, m)[1]
            desde = date(y, m, 1)
            hasta = date(y, m, last_day)
        except ValueError as exc:
            raise ValidationError({"mes": "Formato de mes inválido (YYYY-MM)."}) from exc
    else:
        desde = _parse_date(desde_raw, "desde") if desde_raw else hoy.replace(day=1)
        hasta = _parse_date(hasta_raw, "hasta") if hasta_raw else hoy

    if desde > hasta:
        raise ValidationError({"detail": "La fecha 'desde' no puede ser mayor que 'hasta'."})

    zona = (params.get("zona") or "").strip()
    bodega_raw = (params.get("bodega") or "").strip()
    vendedor_raw = (params.get("vendedor") or "").strip()
    ruta = (params.get("ruta") or "").strip().lower()
    punto_raw = (params.get("punto") or "").strip()

    bodega_id = int(bodega_raw) if bodega_raw.isdigit() else None
    vendedor_id = int(vendedor_raw) if vendedor_raw.isdigit() else None
    punto_id = int(punto_raw) if punto_raw.isdigit() else None

    return {
        "desde": desde,
        "hasta": hasta,
        "mes": mes_raw,
        "zona": zona,
        "bodega_id": bodega_id,
        "vendedor_id": vendedor_id,
        "ruta": ruta,
        "punto_id": punto_id,
    }


def _resolver_producto_y_bodega(linea):
    producto = None
    bodega = None
    if linea.despacho_linea_id and linea.despacho_linea.linea_id:
        producto = linea.despacho_linea.linea.producto
    elif linea.carga_linea_id:
        producto = linea.carga_linea.producto
    elif linea.existencia_pos_id:
        producto = linea.existencia_pos.producto
        bodega = linea.existencia_pos.ubicacion

    if bodega is None and producto is not None and producto.bodega_asignada_id:
        bodega = producto.bodega_asignada
    return producto, bodega


def _resolver_ruta_vendedor(factura, linea):
    ruta_codigo = ""
    if linea.carga_linea_id and linea.carga_linea.carga_id:
        ruta_codigo = (linea.carga_linea.carga.ruta_autorizada or "").strip().lower()
    if not ruta_codigo and factura.vehiculo_id:
        ruta_codigo = (factura.vehiculo.ruta_predeterminada or "").strip().lower()
    if not ruta_codigo and factura.cliente_id:
        ruta_codigo = (factura.cliente.ruta or "").strip().lower()
    if not ruta_codigo:
        ruta_codigo = "sin_ruta"

    vendedor = None
    if factura.vehiculo_id and factura.vehiculo.vendedor_id:
        vendedor = factura.vehiculo.vendedor
    elif factura.cliente_id and factura.cliente.vendedor_id:
        vendedor = factura.cliente.vendedor
    elif factura.creado_por_id:
        vendedor = factura.creado_por

    return ruta_codigo, vendedor


def _nombre_usuario(u) -> str:
    if u is None:
        return "Sin asignar"
    return u.get_full_name().strip() or u.username


def _cargar_lineas_netas(filtros: dict) -> list[dict]:
    facturas = (
        Factura.objects.filter(
            estado=EstadoFactura.VIGENTE,
            fecha__gte=filtros["desde"],
            fecha__lte=filtros["hasta"],
        )
        .select_related(
            "cliente",
            "cliente__vendedor",
            "punto",
            "vehiculo",
            "vehiculo__vendedor",
            "creado_por",
        )
        .prefetch_related(
            "lineas__despacho_linea__linea__producto__categoria",
            "lineas__despacho_linea__linea__producto__bodega_asignada",
            "lineas__carga_linea__producto__categoria",
            "lineas__carga_linea__producto__bodega_asignada",
            "lineas__carga_linea__carga",
            "lineas__existencia_pos__producto__categoria",
            "lineas__existencia_pos__producto__bodega_asignada",
            "lineas__existencia_pos__ubicacion",
            "lineas__acreditaciones__nota",
        )
        .order_by("fecha", "id")
    )

    if filtros["zona"]:
        facturas = facturas.filter(cliente__zona__iexact=filtros["zona"])
    if filtros["vendedor_id"]:
        vid = filtros["vendedor_id"]
        facturas = facturas.filter(
            Q(vehiculo__vendedor_id=vid) | Q(cliente__vendedor_id=vid) | Q(creado_por_id=vid)
        )
    if filtros["ruta"]:
        r = filtros["ruta"]
        facturas = facturas.filter(
            Q(cliente__ruta__iexact=r)
            | Q(vehiculo__ruta_predeterminada__iexact=r)
            | Q(lineas__carga_linea__carga__ruta_autorizada__iexact=r)
        ).distinct()
    if filtros["punto_id"]:
        facturas = facturas.filter(punto_id=filtros["punto_id"])

    rows = []
    for fac in facturas:
        for linea in fac.lineas.all():
            producto, bodega = _resolver_producto_y_bodega(linea)
            if producto is None:
                continue
            bodega_id = bodega.id if bodega else None
            if filtros["bodega_id"] and bodega_id != filtros["bodega_id"]:
                continue

            qty_orig = linea.cantidad or ZERO_QTY
            nc_validas = [
                nc for nc in linea.acreditaciones.all() if nc.nota.estado == EstadoNota.VIGENTE
            ]
            qty_nc = sum((nc.cantidad or ZERO_QTY for nc in nc_validas), ZERO_QTY)
            qty_neta = max(ZERO_QTY, _q3(qty_orig - qty_nc))
            factor_neto = (qty_neta / qty_orig) if qty_orig > 0 else Decimal("0")

            venta_bruta_sin_isv = (
                linea.base_imponible
                if (linea.base_imponible and linea.base_imponible > 0)
                else _q2((linea.importe or ZERO) - (linea.impuesto_monto or ZERO))
            )
            nc_importe = sum((nc.importe or ZERO for nc in nc_validas), ZERO)
            if linea.importe and linea.importe > 0:
                nc_sin_isv = _q2(nc_importe * (venta_bruta_sin_isv / linea.importe))
            else:
                nc_sin_isv = _q2(nc_importe)
            venta_neta = max(ZERO, _q2(venta_bruta_sin_isv - nc_sin_isv))

            if linea.costo_total and linea.costo_total > 0:
                costo_bruto = _q2(linea.costo_total)
            elif linea.costo_unitario and linea.costo_unitario > 0:
                costo_bruto = _q2(linea.costo_unitario * qty_orig)
            else:
                costo_bruto = _q2(producto.costo_referencia * qty_orig)

            costo_nc = sum(
                (
                    _q2(nc.costo_total)
                    if (nc.costo_total and nc.costo_total > 0)
                    else _q2((nc.costo_unitario or ZERO) * (nc.cantidad or ZERO_QTY))
                    for nc in nc_validas
                ),
                ZERO,
            )
            costo_ventas = max(ZERO, _q2(costo_bruto - costo_nc))

            precio_lista_u = (
                linea.precio_lista
                if (linea.precio_lista and linea.precio_lista > 0)
                else (producto.precio_base if producto.precio_base > 0 else linea.precio)
            )
            venta_lista_bruta = _q2(precio_lista_u * qty_neta)

            if linea.descuento_total and linea.descuento_total > 0:
                desc_bruto = _q2(linea.descuento_total)
            elif linea.precio_lista and linea.precio_lista > 0:
                precio_apl = (
                    linea.precio_aplicado
                    if (linea.precio_aplicado and linea.precio_aplicado > 0)
                    else linea.precio
                )
                desc_bruto = max(ZERO, _q2((linea.precio_lista - precio_apl) * qty_orig))
            else:
                desc_bruto = _q2(linea.descuento or ZERO)

            descuento_cedido = _q2(desc_bruto * factor_neto)
            es_especial = bool(
                linea.uso_precio_especial or linea.tipo_precio == TipoPrecioLinea.ESPECIAL_CLIENTE
            )
            desc_especial = descuento_cedido if es_especial else ZERO
            desc_manual = ZERO if es_especial else descuento_cedido

            ruta_codigo, vendedor = _resolver_ruta_vendedor(fac, linea)
            margen_bruto = _q2(venta_neta - costo_ventas)

            rows.append(
                {
                    "factura_id": fac.id,
                    "canal": fac.canal,
                    "fecha": fac.fecha,
                    "cliente_id": fac.cliente_id,
                    "cliente_codigo": fac.cliente.codigo or "",
                    "cliente_nombre": fac.cliente.nombre,
                    "cliente_zona": fac.cliente.zona or "",
                    "cliente_ruta": fac.cliente.ruta or "",
                    "cliente_categoria_precio": fac.cliente.categoria_precio,
                    "punto_id": fac.punto_id,
                    "punto_codigo": fac.punto.code,
                    "punto_nombre": fac.punto.name,
                    "producto_id": producto.id,
                    "producto_codigo": producto.codigo or "",
                    "producto_nombre": producto.nombre,
                    "categoria_nombre": (
                        producto.categoria.nombre
                        if producto.categoria_id
                        else (linea.categoria_nombre or "Sin categoría")
                    ),
                    "unidad": producto.unidad_codigo,
                    "bodega_id": bodega_id,
                    "bodega_nombre": bodega.nombre if bodega else "Sin bodega",
                    "ruta_codigo": ruta_codigo,
                    "vendedor_id": vendedor.id if vendedor else None,
                    "vendedor_nombre": _nombre_usuario(vendedor),
                    "cantidad": qty_neta,
                    "venta_lista": max(venta_neta, venta_lista_bruta),
                    "venta_neta": venta_neta,
                    "costo_ventas": costo_ventas,
                    "descuento_cedido": descuento_cedido,
                    "descuento_precio_especial": desc_especial,
                    "descuento_manual": desc_manual,
                    "margen_bruto": margen_bruto,
                }
            )
    return rows


def _cargar_gastos_ruta(filtros: dict) -> dict:
    qs = GastoDirectoRuta.objects.filter(
        fecha__gte=filtros["desde"],
        fecha__lte=filtros["hasta"],
    ).select_related("vehiculo", "vehiculo__vendedor", "ruta", "vendedor", "carga", "registrado_por")

    if filtros["vendedor_id"]:
        vid = filtros["vendedor_id"]
        qs = qs.filter(Q(vendedor_id=vid) | Q(vehiculo__vendedor_id=vid))
    if filtros["ruta"]:
        r = filtros["ruta"]
        qs = qs.filter(Q(ruta_codigo__iexact=r) | Q(ruta__codigo__iexact=r))

    items = list(qs.order_by("-fecha", "-id"))
    total = ZERO
    por_ruta_vendedor = defaultdict(lambda: {"monto": ZERO, "por_tipo": defaultdict(lambda: ZERO), "count": 0})
    detalle = []

    for g in items:
        ruta_cod = (g.ruta_codigo or (g.ruta.codigo if g.ruta_id else "") or "sin_ruta").strip().lower()
        vendedor_obj = g.vendedor or (g.vehiculo.vendedor if g.vehiculo_id and g.vehiculo.vendedor_id else None)
        vid = vendedor_obj.id if vendedor_obj else None
        key = (ruta_cod, vid)

        total += g.monto
        por_ruta_vendedor[key]["monto"] += g.monto
        por_ruta_vendedor[key]["por_tipo"][g.tipo] += g.monto
        por_ruta_vendedor[key]["count"] += 1
        por_ruta_vendedor[key]["vendedor_nombre"] = _nombre_usuario(vendedor_obj)

        detalle.append(
            {
                "id": g.id,
                "fecha": g.fecha.isoformat(),
                "tipo": g.tipo,
                "tipo_label": g.get_tipo_display(),
                "monto": f"{g.monto:.2f}",
                "ruta_codigo": ruta_cod,
                "vehiculo_id": g.vehiculo_id,
                "vehiculo_nombre": g.vehiculo.nombre if g.vehiculo_id else "",
                "vendedor_id": vid,
                "vendedor_nombre": _nombre_usuario(vendedor_obj),
                "carga_id": g.carga_id,
                "comprobante_ref": g.comprobante_ref,
                "observaciones": g.observaciones,
            }
        )

    return {
        "total": _q2(total),
        "por_ruta_vendedor": por_ruta_vendedor,
        "detalle": detalle,
    }


def _calcular_impacto_mermas(filtros: dict, margen_bruto_total: Decimal, margen_por_producto: dict) -> dict:
    desde = filtros["desde"]
    hasta = filtros["hasta"]
    bodega_id = filtros["bodega_id"]

    dt_inicio, dt_fin = _rango_datetime_local(desde, hasta)

    kardex_qs = KardexMovimiento.objects.filter(
        tipo_movimiento=TipoKardex.MERMA,
        fecha__gte=dt_inicio,
        fecha__lte=dt_fin,
    ).select_related("producto", "ubicacion")
    if bodega_id:
        kardex_qs = kardex_qs.filter(ubicacion_id=bodega_id)

    registros = []
    docs_vistos = set()
    tuplas_vistas = set()

    for km in kardex_qs.order_by("-fecha", "-id"):
        qty = km.salida_cantidad or ZERO_QTY
        if qty <= 0:
            continue
        costo = (
            _q2(km.salida_costo_total)
            if (km.salida_costo_total and km.salida_costo_total > 0)
            else _q2(qty * (km.salida_costo_unitario or km.producto.costo_referencia))
        )
        doc = (km.documento or "").strip()
        if doc:
            docs_vistos.add(doc)
        fecha_local = timezone.localdate(km.fecha)
        tuplas_vistas.add((km.producto_id, km.ubicacion_id, fecha_local, qty))
        registros.append(
            {
                "fecha": fecha_local.isoformat(),
                "documento": doc or f"KDX-{km.id}",
                "origen": "Kárdex / Merma",
                "producto_id": km.producto_id,
                "producto_codigo": km.producto.codigo or "",
                "producto_nombre": km.producto.nombre,
                "unidad": km.producto.unidad_codigo,
                "ubicacion_id": km.ubicacion_id or 0,
                "ubicacion_nombre": km.ubicacion.nombre if km.ubicacion_id else "Bodega Principal",
                "ubicacion_tipo": km.ubicacion.tipo if km.ubicacion_id else "bodega_principal",
                "cantidad": qty,
                "costo_total": costo,
                "nota": km.nota or "",
            }
        )

    movs_qs = Movimiento.objects.filter(
        tipo=TipoMovimiento.SALIDA_DANADO,
        creado_en__gte=dt_inicio,
        creado_en__lte=dt_fin,
    ).select_related("producto", "ubicacion")
    if bodega_id:
        movs_qs = movs_qs.filter(ubicacion_id=bodega_id)

    for mov in movs_qs.order_by("-creado_en", "-id"):
        doc = f"MOV-{mov.id}"
        fecha_local = timezone.localdate(mov.creado_en)
        tupla = (mov.producto_id, mov.ubicacion_id, fecha_local, mov.cantidad)
        if doc in docs_vistos or tupla in tuplas_vistas:
            continue
        qty = mov.cantidad or ZERO_QTY
        if qty <= 0:
            continue
        costo = (
            _q2(mov.costo_total)
            if (mov.costo_total and mov.costo_total > 0)
            else _q2(qty * (mov.costo_unitario or mov.producto.costo_referencia))
        )
        docs_vistos.add(doc)
        tuplas_vistas.add(tupla)
        registros.append(
            {
                "fecha": fecha_local.isoformat(),
                "documento": doc,
                "origen": "Bodega / Salida Dañado",
                "producto_id": mov.producto_id,
                "producto_codigo": mov.producto.codigo or "",
                "producto_nombre": mov.producto.nombre,
                "unidad": mov.producto.unidad_codigo,
                "ubicacion_id": mov.ubicacion_id or 0,
                "ubicacion_nombre": mov.ubicacion.nombre if mov.ubicacion_id else "Bodega Principal",
                "ubicacion_tipo": mov.ubicacion.tipo if mov.ubicacion_id else "bodega_principal",
                "cantidad": qty,
                "costo_total": costo,
                "nota": mov.nota or "",
            }
        )

    dev_qs = DevolucionClienteLinea.objects.filter(
        devolucion__estado=EstadoDevolucionCliente.RESUELTA,
        devolucion__destino_producto=DestinoProductoDevuelto.PERDIDA_MERMA,
        devolucion__fecha_solicitud__gte=desde,
        devolucion__fecha_solicitud__lte=hasta,
    ).select_related("devolucion", "producto", "producto__bodega_asignada")

    for dl in dev_qs.order_by("-id"):
        doc = dl.devolucion.codigo or f"DCL-{dl.devolucion_id}"
        if doc in docs_vistos:
            continue
        ub = dl.producto.bodega_asignada
        ub_id = ub.id if ub else 0
        if bodega_id and ub_id != bodega_id:
            continue
        qty = dl.cantidad or ZERO_QTY
        if qty <= 0:
            continue
        costo = (
            _q2(dl.costo_total)
            if (dl.costo_total and dl.costo_total > 0)
            else _q2(qty * (dl.costo_unitario or dl.producto.costo_referencia))
        )
        registros.append(
            {
                "fecha": dl.devolucion.fecha_solicitud.isoformat(),
                "documento": doc,
                "origen": "Devolución Cliente (Merma)",
                "producto_id": dl.producto_id,
                "producto_codigo": dl.producto.codigo or "",
                "producto_nombre": dl.producto.nombre,
                "unidad": dl.producto.unidad_codigo,
                "ubicacion_id": ub_id,
                "ubicacion_nombre": ub.nombre if ub else "Bodega Principal",
                "ubicacion_tipo": ub.tipo if ub else "bodega_principal",
                "cantidad": qty,
                "costo_total": costo,
                "nota": dl.devolucion.motivo or "",
            }
        )

    costo_total_mermas = _q2(sum((r["costo_total"] for r in registros), ZERO))
    cantidad_total_mermas = _q3(sum((r["cantidad"] for r in registros), ZERO_QTY))
    pct_perdida_global = _pct(costo_total_mermas, margen_bruto_total)
    utilidad_post_mermas = _q2(margen_bruto_total - costo_total_mermas)

    por_prod_map = {}
    for r in registros:
        pid = r["producto_id"]
        if pid not in por_prod_map:
            por_prod_map[pid] = {
                "producto_id": pid,
                "codigo": r["producto_codigo"],
                "nombre": r["producto_nombre"],
                "unidad": r["unidad"],
                "cantidad_merma": ZERO_QTY,
                "costo_merma": ZERO,
                "movimientos_count": 0,
            }
        por_prod_map[pid]["cantidad_merma"] += r["cantidad"]
        por_prod_map[pid]["costo_merma"] += r["costo_total"]
        por_prod_map[pid]["movimientos_count"] += 1

    por_producto = []
    for pid, item in por_prod_map.items():
        margen_prod = _q2(margen_por_producto.get(pid, ZERO))
        costo_m = _q2(item["costo_merma"])
        por_producto.append(
            {
                "producto_id": pid,
                "codigo": item["codigo"],
                "nombre": item["nombre"],
                "unidad": item["unidad"],
                "cantidad_merma": f"{_q3(item['cantidad_merma']):.3f}",
                "costo_merma": f"{costo_m:.2f}",
                "margen_bruto_producto": f"{margen_prod:.2f}",
                "pct_utilidad_producto_perdida": f"{_pct(costo_m, margen_prod):.2f}",
                "pct_utilidad_total_perdida": f"{_pct(costo_m, margen_bruto_total):.2f}",
                "pct_del_total_merma": f"{_pct(costo_m, costo_total_mermas):.2f}",
                "movimientos_count": item["movimientos_count"],
            }
        )
    por_producto.sort(key=lambda x: Decimal(x["costo_merma"]), reverse=True)

    por_bod_map = {}
    for r in registros:
        uid = r["ubicacion_id"]
        if uid not in por_bod_map:
            por_bod_map[uid] = {
                "ubicacion_id": uid,
                "ubicacion_nombre": r["ubicacion_nombre"],
                "ubicacion_tipo": r["ubicacion_tipo"],
                "cantidad_merma": ZERO_QTY,
                "costo_merma": ZERO,
                "movimientos_count": 0,
            }
        por_bod_map[uid]["cantidad_merma"] += r["cantidad"]
        por_bod_map[uid]["costo_merma"] += r["costo_total"]
        por_bod_map[uid]["movimientos_count"] += 1

    por_bodega = []
    for uid, item in por_bod_map.items():
        costo_m = _q2(item["costo_merma"])
        por_bodega.append(
            {
                "ubicacion_id": uid,
                "ubicacion_nombre": item["ubicacion_nombre"],
                "ubicacion_tipo": item["ubicacion_tipo"],
                "cantidad_merma": f"{_q3(item['cantidad_merma']):.3f}",
                "costo_merma": f"{costo_m:.2f}",
                "pct_utilidad_total_perdida": f"{_pct(costo_m, margen_bruto_total):.2f}",
                "pct_del_total_merma": f"{_pct(costo_m, costo_total_mermas):.2f}",
                "movimientos_count": item["movimientos_count"],
            }
        )
    por_bodega.sort(key=lambda x: Decimal(x["costo_merma"]), reverse=True)

    movimientos_out = [
        {
            "fecha": r["fecha"],
            "documento": r["documento"],
            "origen": r["origen"],
            "producto_codigo": r["producto_codigo"],
            "producto_nombre": r["producto_nombre"],
            "unidad": r["unidad"],
            "ubicacion_nombre": r["ubicacion_nombre"],
            "cantidad": f"{_q3(r['cantidad']):.3f}",
            "costo_total": f"{_q2(r['costo_total']):.2f}",
            "nota": r["nota"],
        }
        for r in registros[:200]
    ]

    return {
        "resumen": {
            "utilidad_bruta_total": f"{margen_bruto_total:.2f}",
            "costo_total_mermas": f"{costo_total_mermas:.2f}",
            "cantidad_total_mermas": f"{cantidad_total_mermas:.3f}",
            "porcentaje_utilidad_perdida": f"{pct_perdida_global:.2f}",
            "utilidad_bruta_post_mermas": f"{utilidad_post_mermas:.2f}",
            "movimientos_count": len(registros),
        },
        "por_producto": por_producto,
        "por_bodega": por_bodega,
        "movimientos": movimientos_out,
    }


def _obtener_catalogos_filtros() -> dict:
    zonas = list(Zona.objects.filter(activa=True).order_by("nombre").values("codigo", "nombre"))
    bodegas = list(Ubicacion.objects.filter(activa=True).order_by("tipo", "nombre").values("id", "codigo", "nombre", "tipo"))
    vendedores_qs = (
        User.objects.filter(is_active=True)
        .filter(Q(vehiculos__isnull=False) | Q(clientes_ruta__isnull=False) | Q(role__code="vendedor"))
        .distinct()
        .order_by("first_name", "username")
    )
    vendedores = [
        {"id": u.id, "nombre": _nombre_usuario(u), "username": u.username}
        for u in vendedores_qs
    ]
    rutas = list(Ruta.objects.filter(activa=True).order_by("nombre").values("id", "codigo", "nombre"))
    vehiculos = list(Vehiculo.objects.filter(activo=True).order_by("codigo").values("id", "codigo", "nombre", "ruta_predeterminada", "vendedor_id"))
    cargas_recientes = [
        {
            "id": c.id,
            "fecha": c.fecha.isoformat(),
            "vehiculo_id": c.vehiculo_id,
            "vehiculo_nombre": c.vehiculo.nombre,
            "ruta_autorizada": c.ruta_autorizada or c.vehiculo.ruta_predeterminada or "",
        }
        for c in Carga.objects.select_related("vehiculo").order_by("-fecha", "-id")[:30]
    ]
    return {
        "zonas": zonas,
        "bodegas": bodegas,
        "vendedores": vendedores,
        "rutas": rutas,
        "vehiculos": vehiculos,
        "cargas_recientes": cargas_recientes,
    }


def calcular_rentabilidad_completa(params) -> dict:
    filtros = _parse_rango_filtros(params)
    lineas = _cargar_lineas_netas(filtros)
    gastos_data = _cargar_gastos_ruta(filtros)

    ventas_netas_total = ZERO
    costo_ventas_total = ZERO
    descuentos_total = ZERO
    desc_especial_total = ZERO
    facturas_ids = set()

    # Agrupadores
    prod_agg = {}
    cli_agg = {}
    ruta_agg = {}
    pdv_agg = {}
    margen_por_producto = defaultdict(lambda: ZERO)

    ruta_nombres = {r.codigo.lower(): r.nombre for r in Ruta.objects.all()}

    for r in lineas:
        ventas_netas_total += r["venta_neta"]
        costo_ventas_total += r["costo_ventas"]
        descuentos_total += r["descuento_cedido"]
        desc_especial_total += r["descuento_precio_especial"]
        facturas_ids.add(r["factura_id"])
        margen_por_producto[r["producto_id"]] += r["margen_bruto"]

        # 1. Por Producto
        pid = r["producto_id"]
        if pid not in prod_agg:
            prod_agg[pid] = {
                "producto_id": pid,
                "codigo": r["producto_codigo"],
                "nombre": r["producto_nombre"],
                "categoria": r["categoria_nombre"],
                "unidad": r["unidad"],
                "unidades_vendidas": ZERO_QTY,
                "ventas_netas": ZERO,
                "costo_ventas": ZERO,
                "descuentos_cedidos": ZERO,
                "margen_bruto": ZERO,
                "lineas_count": 0,
            }
        p = prod_agg[pid]
        p["unidades_vendidas"] += r["cantidad"]
        p["ventas_netas"] += r["venta_neta"]
        p["costo_ventas"] += r["costo_ventas"]
        p["descuentos_cedidos"] += r["descuento_cedido"]
        p["margen_bruto"] += r["margen_bruto"]
        p["lineas_count"] += 1

        # 2. Por Cliente
        cid = r["cliente_id"]
        if cid not in cli_agg:
            cli_agg[cid] = {
                "cliente_id": cid,
                "codigo": r["cliente_codigo"],
                "nombre": r["cliente_nombre"],
                "zona": r["cliente_zona"] or "Sin zona",
                "ruta": r["cliente_ruta"] or "Sin ruta",
                "categoria_precio": r["cliente_categoria_precio"],
                "facturas_ids": set(),
                "venta_lista": ZERO,
                "descuento_precio_especial": ZERO,
                "descuento_manual": ZERO,
                "descuentos_cedidos": ZERO,
                "ventas_netas": ZERO,
                "costo_ventas": ZERO,
                "margen_bruto": ZERO,
            }
        c = cli_agg[cid]
        c["facturas_ids"].add(r["factura_id"])
        c["venta_lista"] += r["venta_lista"]
        c["descuento_precio_especial"] += r["descuento_precio_especial"]
        c["descuento_manual"] += r["descuento_manual"]
        c["descuentos_cedidos"] += r["descuento_cedido"]
        c["ventas_netas"] += r["venta_neta"]
        c["costo_ventas"] += r["costo_ventas"]
        c["margen_bruto"] += r["margen_bruto"]

        # 3. Por Ruta / Vendedor
        rkey = (r["ruta_codigo"], r["vendedor_id"])
        if rkey not in ruta_agg:
            ruta_agg[rkey] = {
                "ruta_codigo": r["ruta_codigo"],
                "ruta_nombre": ruta_nombres.get(r["ruta_codigo"], r["ruta_codigo"].replace("_", " ").title()),
                "vendedor_id": r["vendedor_id"],
                "vendedor_nombre": r["vendedor_nombre"],
                "facturas_ids": set(),
                "unidades_vendidas": ZERO_QTY,
                "ventas_netas": ZERO,
                "costo_ventas": ZERO,
                "descuentos_cedidos": ZERO,
                "margen_bruto": ZERO,
            }
        ra = ruta_agg[rkey]
        ra["facturas_ids"].add(r["factura_id"])
        ra["unidades_vendidas"] += r["cantidad"]
        ra["ventas_netas"] += r["venta_neta"]
        ra["costo_ventas"] += r["costo_ventas"]
        ra["descuentos_cedidos"] += r["descuento_cedido"]
        ra["margen_bruto"] += r["margen_bruto"]

        # 4. Por Punto de Venta / Caja
        pdvid = r["punto_id"]
        if pdvid not in pdv_agg:
            pdv_agg[pdvid] = {
                "punto_id": pdvid,
                "codigo": r["punto_codigo"],
                "nombre": r["punto_nombre"],
                "facturas_ids": set(),
                "unidades_vendidas": ZERO_QTY,
                "ventas_netas": ZERO,
                "costo_ventas": ZERO,
                "descuentos_cedidos": ZERO,
                "margen_bruto": ZERO,
            }
        pv = pdv_agg[pdvid]
        pv["facturas_ids"].add(r["factura_id"])
        pv["unidades_vendidas"] += r["cantidad"]
        pv["ventas_netas"] += r["venta_neta"]
        pv["costo_ventas"] += r["costo_ventas"]
        pv["descuentos_cedidos"] += r["descuento_cedido"]
        pv["margen_bruto"] += r["margen_bruto"]

    # Incluir rutas/vendedores que tuvieron gastos directos aunque no tuvieran ventas
    for rkey, ginfo in gastos_data["por_ruta_vendedor"].items():
        if rkey not in ruta_agg:
            ruta_cod, vid = rkey
            ruta_agg[rkey] = {
                "ruta_codigo": ruta_cod,
                "ruta_nombre": ruta_nombres.get(ruta_cod, ruta_cod.replace("_", " ").title()),
                "vendedor_id": vid,
                "vendedor_nombre": ginfo.get("vendedor_nombre") or "Sin asignar",
                "facturas_ids": set(),
                "unidades_vendidas": ZERO_QTY,
                "ventas_netas": ZERO,
                "costo_ventas": ZERO,
                "descuentos_cedidos": ZERO,
                "margen_bruto": ZERO,
            }

    # Turnos de caja por PDV en el período
    dt_inicio, dt_fin = _rango_datetime_local(filtros["desde"], filtros["hasta"])
    turnos_map = defaultdict(int)
    for tid in TurnoCaja.objects.filter(
        fecha_apertura__gte=dt_inicio,
        fecha_apertura__lte=dt_fin,
    ).values_list("punto_id", flat=True):
        turnos_map[tid] += 1

    por_producto = []
    for p in prod_agg.values():
        vn = _q2(p["ventas_netas"])
        cv = _q2(p["costo_ventas"])
        mb = _q2(vn - cv)
        por_producto.append(
            {
                "producto_id": p["producto_id"],
                "codigo": p["codigo"],
                "nombre": p["nombre"],
                "categoria": p["categoria"],
                "unidad": p["unidad"],
                "unidades_vendidas": f"{_q3(p['unidades_vendidas']):.3f}",
                "ventas_netas": f"{vn:.2f}",
                "costo_ventas": f"{cv:.2f}",
                "descuentos_cedidos": f"{_q2(p['descuentos_cedidos']):.2f}",
                "margen_bruto": f"{mb:.2f}",
                "margen_porcentaje": f"{_pct(mb, vn):.2f}",
                "lineas_count": p["lineas_count"],
            }
        )
    por_producto.sort(key=lambda x: Decimal(x["margen_bruto"]), reverse=True)

    por_cliente = []
    for c in cli_agg.values():
        vn = _q2(c["ventas_netas"])
        cv = _q2(c["costo_ventas"])
        mb = _q2(vn - cv)
        por_cliente.append(
            {
                "cliente_id": c["cliente_id"],
                "codigo": c["codigo"],
                "nombre": c["nombre"],
                "zona": c["zona"],
                "ruta": c["ruta"],
                "categoria_precio": c["categoria_precio"],
                "facturas_count": len(c["facturas_ids"]),
                "venta_lista": f"{_q2(c['venta_lista']):.2f}",
                "descuento_precio_especial": f"{_q2(c['descuento_precio_especial']):.2f}",
                "descuento_manual": f"{_q2(c['descuento_manual']):.2f}",
                "descuentos_cedidos": f"{_q2(c['descuentos_cedidos']):.2f}",
                "ventas_netas": f"{vn:.2f}",
                "costo_ventas": f"{cv:.2f}",
                "margen_bruto": f"{mb:.2f}",
                "margen_porcentaje": f"{_pct(mb, vn):.2f}",
            }
        )
    por_cliente.sort(key=lambda x: Decimal(x["margen_bruto"]), reverse=True)

    por_ruta = []
    for rkey, ra in ruta_agg.items():
        vn = _q2(ra["ventas_netas"])
        cv = _q2(ra["costo_ventas"])
        mb = _q2(vn - cv)
        ginfo = gastos_data["por_ruta_vendedor"].get(rkey)
        gastos_dir = _q2(ginfo["monto"]) if ginfo else ZERO
        mo = _q2(mb - gastos_dir)
        por_ruta.append(
            {
                "ruta_codigo": ra["ruta_codigo"],
                "ruta_nombre": ra["ruta_nombre"],
                "vendedor_id": ra["vendedor_id"],
                "vendedor_nombre": ra["vendedor_nombre"],
                "facturas_count": len(ra["facturas_ids"]),
                "unidades_vendidas": f"{_q3(ra['unidades_vendidas']):.3f}",
                "ventas_netas": f"{vn:.2f}",
                "costo_ventas": f"{cv:.2f}",
                "descuentos_cedidos": f"{_q2(ra['descuentos_cedidos']):.2f}",
                "margen_bruto": f"{mb:.2f}",
                "margen_bruto_porcentaje": f"{_pct(mb, vn):.2f}",
                "gastos_directos": f"{gastos_dir:.2f}",
                "gastos_count": ginfo["count"] if ginfo else 0,
                "margen_operativo": f"{mo:.2f}",
                "margen_operativo_porcentaje": f"{_pct(mo, vn):.2f}",
            }
        )
    por_ruta.sort(key=lambda x: Decimal(x["margen_operativo"]), reverse=True)

    por_punto_venta = []
    for pv in pdv_agg.values():
        vn = _q2(pv["ventas_netas"])
        cv = _q2(pv["costo_ventas"])
        mb = _q2(vn - cv)
        por_punto_venta.append(
            {
                "punto_id": pv["punto_id"],
                "codigo": pv["codigo"],
                "nombre": pv["nombre"],
                "turnos_caja_count": turnos_map.get(pv["punto_id"], 0),
                "facturas_count": len(pv["facturas_ids"]),
                "unidades_vendidas": f"{_q3(pv['unidades_vendidas']):.3f}",
                "ventas_netas": f"{vn:.2f}",
                "costo_ventas": f"{cv:.2f}",
                "descuentos_cedidos": f"{_q2(pv['descuentos_cedidos']):.2f}",
                "margen_bruto": f"{mb:.2f}",
                "margen_porcentaje": f"{_pct(mb, vn):.2f}",
            }
        )
    por_punto_venta.sort(key=lambda x: Decimal(x["margen_bruto"]), reverse=True)

    ventas_netas_q = _q2(ventas_netas_total)
    costo_ventas_q = _q2(costo_ventas_total)
    margen_bruto_q = _q2(ventas_netas_q - costo_ventas_q)
    gastos_ruta_q = gastos_data["total"]
    margen_operativo_q = _q2(margen_bruto_q - gastos_ruta_q)

    impacto_mermas = _calcular_impacto_mermas(filtros, margen_bruto_q, margen_por_producto)

    return {
        "filtros_aplicados": {
            "desde": filtros["desde"].isoformat(),
            "hasta": filtros["hasta"].isoformat(),
            "mes": filtros["mes"],
            "zona": filtros["zona"],
            "bodega": filtros["bodega_id"],
            "vendedor": filtros["vendedor_id"],
            "ruta": filtros["ruta"],
            "punto": filtros["punto_id"],
        },
        "kpis": {
            "facturas_count": len(facturas_ids),
            "ventas_netas": f"{ventas_netas_q:.2f}",
            "costo_ventas": f"{costo_ventas_q:.2f}",
            "descuentos_cedidos": f"{_q2(descuentos_total):.2f}",
            "descuentos_precio_especial": f"{_q2(desc_especial_total):.2f}",
            "margen_bruto": f"{margen_bruto_q:.2f}",
            "margen_bruto_porcentaje": f"{_pct(margen_bruto_q, ventas_netas_q):.2f}",
            "gastos_directos_ruta": f"{gastos_ruta_q:.2f}",
            "margen_operativo": f"{margen_operativo_q:.2f}",
            "margen_operativo_porcentaje": f"{_pct(margen_operativo_q, ventas_netas_q):.2f}",
            "costo_mermas": impacto_mermas["resumen"]["costo_total_mermas"],
            "porcentaje_utilidad_perdida_merma": impacto_mermas["resumen"]["porcentaje_utilidad_perdida"],
            "utilidad_bruta_post_mermas": impacto_mermas["resumen"]["utilidad_bruta_post_mermas"],
        },
        "por_producto": por_producto,
        "por_cliente": por_cliente,
        "por_ruta": por_ruta,
        "por_punto_venta": por_punto_venta,
        "impacto_mermas": impacto_mermas,
        "gastos_directos_detalle": gastos_data["detalle"],
        "catalogos": _obtener_catalogos_filtros(),
    }
