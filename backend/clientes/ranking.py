from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from facturacion.models import EstadoFactura, FacturaLinea
from productos.models import Producto

from .models import Cliente, Zona


def _parse_date(raw: str | None, field_name: str) -> date | None:
    val = (raw or "").strip()
    if not val:
        return None
    try:
        return date.fromisoformat(val)
    except ValueError as exc:
        raise ValidationError({field_name: "Fecha inválida. Use formato YYYY-MM-DD."}) from exc


def _parse_decimal(raw: str | None, field_name: str) -> Decimal | None:
    val = (raw or "").strip()
    if not val:
        return None
    try:
        return Decimal(val)
    except Exception as exc:
        raise ValidationError({field_name: "Valor numérico inválido."}) from exc


def _parse_int(raw: str | None, field_name: str) -> int | None:
    val = (raw or "").strip()
    if not val:
        return None
    try:
        return int(val)
    except (TypeError, ValueError) as exc:
        raise ValidationError({field_name: "Valor entero inválido."}) from exc


def _vendedor_nombre(user) -> str:
    if not user:
        return "Sin asignar"
    full = f"{user.first_name} {user.last_name}".strip()
    return full or user.username


def calcular_ranking_clientes(params: dict) -> dict:
    """Calcula el ranking y análisis de clientes con todos los filtros simultáneos."""
    fecha_inicio = _parse_date(params.get("fecha_inicio"), "fecha_inicio")
    fecha_fin = _parse_date(params.get("fecha_fin"), "fecha_fin")
    if fecha_inicio and fecha_fin and fecha_fin < fecha_inicio:
        raise ValidationError({"fecha_fin": "La fecha de fin no puede ser anterior a la fecha de inicio."})

    mes = _parse_int(params.get("mes"), "mes")
    if mes is not None and not 1 <= mes <= 12:
        raise ValidationError({"mes": "El mes debe estar entre 1 y 12."})

    anio = _parse_int(params.get("anio"), "anio")
    if anio is not None and not 2000 <= anio <= 2100:
        raise ValidationError({"anio": "Año inválido."})

    producto_id = _parse_int(params.get("producto_id"), "producto_id")
    categoria = _parse_int(params.get("categoria"), "categoria")
    min_cantidad = _parse_decimal(params.get("min_cantidad"), "min_cantidad")
    min_monto = _parse_decimal(params.get("min_monto"), "min_monto")

    zona_param = (params.get("zona_id") or params.get("zona") or "").strip()
    zona_codigo = ""
    if zona_param:
        if zona_param.isdigit():
            zona_obj = Zona.objects.filter(id=int(zona_param)).first()
            zona_codigo = zona_obj.codigo if zona_obj else "__inexistente__"
        else:
            zona_codigo = zona_param

    vendedor_id = (params.get("vendedor_id") or "").strip()
    q = (params.get("q") or "").strip()
    orden = (params.get("orden") or "monto").strip().lower()
    if orden not in ("monto", "cantidad", "frecuencia"):
        orden = "monto"

    # 1. Filtrar clientes base
    clientes_qs = Cliente.objects.select_related("vendedor", "punto").filter(activo=True)
    if zona_codigo:
        clientes_qs = clientes_qs.filter(zona=zona_codigo)
    if vendedor_id:
        if vendedor_id == "sin_vendedor":
            clientes_qs = clientes_qs.filter(vendedor__isnull=True)
        else:
            clientes_qs = clientes_qs.filter(vendedor_id=_parse_int(vendedor_id, "vendedor_id"))
    if categoria is not None:
        clientes_qs = clientes_qs.filter(categoria_precio=categoria)
    if q:
        clientes_qs = clientes_qs.filter(Q(nombre__icontains=q) | Q(codigo__icontains=q))

    clientes_map = {c.id: c for c in clientes_qs}
    zona_labels = {z.codigo: z.nombre for z in Zona.objects.all()}

    # 2. Filtrar líneas de factura vigentes
    lineas_qs = FacturaLinea.objects.filter(
        factura__estado=EstadoFactura.VIGENTE,
        factura__cliente_id__in=clientes_map.keys(),
    ).annotate(
        prod_id=Coalesce(
            "despacho_linea__linea__producto_id",
            "carga_linea__producto_id",
            "existencia_pos__producto_id",
        ),
        prod_nombre=Coalesce(
            "despacho_linea__linea__producto__nombre",
            "carga_linea__producto__nombre",
            "existencia_pos__producto__nombre",
            "descripcion",
        ),
        prod_codigo=Coalesce(
            "despacho_linea__linea__producto__codigo",
            "carga_linea__producto__codigo",
            "existencia_pos__producto__codigo",
            "codigo_articulo",
        ),
    )

    if fecha_inicio:
        lineas_qs = lineas_qs.filter(factura__fecha__gte=fecha_inicio)
    if fecha_fin:
        lineas_qs = lineas_qs.filter(factura__fecha__lte=fecha_fin)
    if not fecha_inicio and not fecha_fin:
        if anio is not None:
            lineas_qs = lineas_qs.filter(factura__fecha__year=anio)
        if mes is not None:
            year_for_month = anio if anio is not None else timezone.localdate().year
            lineas_qs = lineas_qs.filter(factura__fecha__year=year_for_month, factura__fecha__month=mes)

    if producto_id is not None:
        lineas_qs = lineas_qs.filter(prod_id=producto_id)

    # 3. Agregación por cliente
    resumen_por_cliente = {}
    if clientes_map:
        for row in (
            lineas_qs.values("factura__cliente_id")
            .annotate(
                monto_total=Coalesce(Sum("importe"), Decimal("0.00")),
                cantidad_total=Coalesce(Sum("cantidad"), Decimal("0.000")),
                numero_facturas=Count("factura_id", distinct=True),
                desc_total=Coalesce(Sum("descuento_total"), Decimal("0.00")),
                desc_legacy=Coalesce(Sum("descuento"), Decimal("0.00")),
                ultima_compra=Max("factura__fecha"),
            )
        ):
            resumen_por_cliente[row["factura__cliente_id"]] = row

    # 4. Desglose por cliente + producto
    productos_por_cliente: dict[int, list[dict]] = {}
    if resumen_por_cliente:
        for row in (
            lineas_qs.filter(factura__cliente_id__in=resumen_por_cliente.keys())
            .values("factura__cliente_id", "prod_id", "prod_nombre", "prod_codigo")
            .annotate(
                monto=Coalesce(Sum("importe"), Decimal("0.00")),
                cantidad=Coalesce(Sum("cantidad"), Decimal("0.000")),
                desc_total=Coalesce(Sum("descuento_total"), Decimal("0.00")),
                desc_legacy=Coalesce(Sum("descuento"), Decimal("0.00")),
                numero_facturas=Count("factura_id", distinct=True),
            )
        ):
            cid = row["factura__cliente_id"]
            desc = row["desc_total"] if row["desc_total"] > 0 else row["desc_legacy"]
            productos_por_cliente.setdefault(cid, []).append(
                {
                    "producto_id": row["prod_id"],
                    "codigo": row["prod_codigo"] or "",
                    "nombre": row["prod_nombre"] or "Producto",
                    "cantidad": f"{Decimal(row['cantidad']):.2f}",
                    "monto": f"{Decimal(row['monto']):.2f}",
                    "descuentos": f"{Decimal(desc):.2f}",
                    "numero_facturas": row["numero_facturas"],
                    "_monto_num": Decimal(row["monto"]),
                    "_cant_num": Decimal(row["cantidad"]),
                }
            )

    # 5. Construir filas, aplicar min_cantidad / min_monto, ordenar
    rows = []
    for cid, agg in resumen_por_cliente.items():
        monto_total = Decimal(agg["monto_total"])
        cantidad_total = Decimal(agg["cantidad_total"])
        num_facturas = agg["numero_facturas"]

        if min_cantidad is not None and cantidad_total < min_cantidad:
            continue
        if min_monto is not None and monto_total < min_monto:
            continue

        c = clientes_map[cid]
        descuentos = agg["desc_total"] if agg["desc_total"] > 0 else agg["desc_legacy"]
        ticket_promedio = (monto_total / num_facturas).quantize(Decimal("0.01")) if num_facturas > 0 else Decimal("0.00")

        prods = productos_por_cliente.get(cid, [])
        prods.sort(key=lambda p: (-p["_monto_num"], -p["_cant_num"], p["nombre"].lower()))

        clean_prods = [
            {
                "producto_id": p["producto_id"],
                "codigo": p["codigo"],
                "nombre": p["nombre"],
                "cantidad": p["cantidad"],
                "monto": p["monto"],
                "descuentos": p["descuentos"],
                "numero_facturas": p["numero_facturas"],
            }
            for p in prods
        ]
        estrella = clean_prods[0] if clean_prods else None

        rows.append(
            {
                "cliente_id": c.id,
                "codigo": c.codigo,
                "nombre": c.nombre,
                "telefono": c.telefono,
                "zona": c.zona,
                "zona_label": zona_labels.get(c.zona, c.zona),
                "vendedor_id": c.vendedor_id,
                "vendedor_nombre": _vendedor_nombre(c.vendedor),
                "categoria_precio": c.categoria_precio or 1,
                "categoria_label": f"Cat {c.categoria_precio or 1}",
                "monto_total": f"{monto_total:.2f}",
                "cantidad_total": f"{cantidad_total:.2f}",
                "numero_facturas": num_facturas,
                "ticket_promedio": f"{ticket_promedio:.2f}",
                "descuentos_acumulados": f"{Decimal(descuentos):.2f}",
                "ultima_compra": agg["ultima_compra"].isoformat() if agg["ultima_compra"] else None,
                "producto_estrella": estrella,
                "productos_comprados": clean_prods,
                "_monto": monto_total,
                "_cantidad": cantidad_total,
                "_frecuencia": num_facturas,
            }
        )

    if orden == "cantidad":
        rows.sort(key=lambda r: (-r["_cantidad"], -r["_monto"], -r["_frecuencia"], r["nombre"].lower()))
    elif orden == "frecuencia":
        rows.sort(key=lambda r: (-r["_frecuencia"], -r["_monto"], -r["_cantidad"], r["nombre"].lower()))
    else:
        rows.sort(key=lambda r: (-r["_monto"], -r["_cantidad"], -r["_frecuencia"], r["nombre"].lower()))

    # 6. Resumen global del filtro actual
    total_vendido = Decimal("0.00")
    total_unidades = Decimal("0.00")
    total_facturas = 0
    total_descuentos = Decimal("0.00")
    global_prods: dict[tuple, dict] = {}

    for idx, r in enumerate(rows, start=1):
        r["posicion"] = idx
        total_vendido += r["_monto"]
        total_unidades += r["_cantidad"]
        total_facturas += r["_frecuencia"]
        total_descuentos += Decimal(r["descuentos_acumulados"])

        for p in r["productos_comprados"]:
            key = (p["producto_id"], p["nombre"])
            entry = global_prods.setdefault(
                key,
                {
                    "producto_id": p["producto_id"],
                    "codigo": p["codigo"],
                    "nombre": p["nombre"],
                    "cantidad": Decimal("0.00"),
                    "monto": Decimal("0.00"),
                },
            )
            entry["cantidad"] += Decimal(p["cantidad"])
            entry["monto"] += Decimal(p["monto"])

        del r["_monto"]
        del r["_cantidad"]
        del r["_frecuencia"]

    cliente_numero_1 = (
        {
            "cliente_id": rows[0]["cliente_id"],
            "nombre": rows[0]["nombre"],
            "monto_total": rows[0]["monto_total"],
            "cantidad_total": rows[0]["cantidad_total"],
            "numero_facturas": rows[0]["numero_facturas"],
        }
        if rows
        else None
    )

    producto_numero_1 = None
    if global_prods:
        top_prod = max(global_prods.values(), key=lambda x: (x["monto"], x["cantidad"]))
        producto_numero_1 = {
            "producto_id": top_prod["producto_id"],
            "codigo": top_prod["codigo"],
            "nombre": top_prod["nombre"],
            "cantidad": f"{top_prod['cantidad']:.2f}",
            "monto": f"{top_prod['monto']:.2f}",
        }

    User = get_user_model()
    vendedores_opt = [
        {"id": u.id, "full_name": _vendedor_nombre(u)}
        for u in User.objects.filter(is_active=True, role__code="vendedor").order_by("first_name", "username")
    ]
    productos_opt = [
        {"id": p.id, "codigo": p.codigo, "nombre": p.nombre}
        for p in Producto.objects.filter(activo=True).order_by("nombre")
    ]
    zonas_opt = [
        {"id": z.id, "code": z.codigo, "name": z.nombre}
        for z in Zona.objects.filter(activa=True).order_by("nombre")
    ]

    return {
        "filtros": {
            "fecha_inicio": fecha_inicio.isoformat() if fecha_inicio else "",
            "fecha_fin": fecha_fin.isoformat() if fecha_fin else "",
            "mes": mes,
            "anio": anio,
            "producto_id": producto_id,
            "zona_id": zona_param,
            "vendedor_id": vendedor_id,
            "categoria": categoria,
            "orden": orden,
            "min_cantidad": str(min_cantidad) if min_cantidad is not None else "",
            "min_monto": str(min_monto) if min_monto is not None else "",
            "q": q,
        },
        "resumen": {
            "total_clientes": len(rows),
            "total_vendido": f"{total_vendido:.2f}",
            "total_unidades": f"{total_unidades:.2f}",
            "total_facturas": total_facturas,
            "total_descuentos": f"{total_descuentos:.2f}",
            "cliente_numero_1": cliente_numero_1,
            "producto_numero_1": producto_numero_1,
        },
        "ranking": rows,
        "opciones": {
            "zonas": zonas_opt,
            "vendedores": vendedores_opt,
            "productos": productos_opt,
            "categorias": [{"value": n, "label": f"Cat {n}"} for n in range(1, 6)],
        },
    }
