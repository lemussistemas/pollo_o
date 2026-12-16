from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import math

from django.db.models import Count, Sum
from django.utils import timezone

from clientes.models import Cliente, Zona, ZonaCliente
from facturacion.models import CanalFactura, EstadoFactura, Factura, FacturaLinea

from .models import Carga, ConfiguracionRutaVendedor, EstadoCarga


ZERO_MONEY = Decimal("0.00")
ZERO_QTY = Decimal("0.000")


def normalizar_dias_ventana(raw_days, default=45):
    try:
        val = int(raw_days)
    except (TypeError, ValueError):
        return default
    return max(30, min(60, val))


def obtener_zonas_activas():
    zonas = list(Zona.objects.filter(activa=True).order_by("nombre"))
    if zonas:
        return [{"code": z.codigo, "name": z.nombre} for z in zonas]
    return [{"code": code, "name": label} for code, label in ZonaCliente.choices]


def zona_nombre_map():
    mapping = dict(ZonaCliente.choices)
    for z in Zona.objects.all().only("codigo", "nombre"):
        mapping[z.codigo] = z.nombre
    return mapping


def obtener_configuracion_vendedor(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return ConfiguracionRutaVendedor.objects.filter(vendedor=user).first()


def priorizar_clientes_zona(clientes_qs, dias_ventana=45, fecha_referencia=None):
    """
    Ordena los clientes priorizando aquellos con mayor monto y volumen de compra
    en los últimos `dias_ventana` días (30 a 60 días).
    Retorna una lista de tuplas (cliente, metricas_dict).
    """
    dias = normalizar_dias_ventana(dias_ventana)
    ref_date = fecha_referencia or timezone.localdate()
    cutoff = ref_date - timedelta(days=dias)

    clientes = list(clientes_qs)
    if not clientes:
        return []

    client_ids = [c.id for c in clientes]

    facturas_agg = (
        Factura.objects.filter(
            cliente_id__in=client_ids,
            estado=EstadoFactura.VIGENTE,
            fecha__gte=cutoff,
            fecha__lte=ref_date,
        )
        .values("cliente_id")
        .annotate(
            monto_total=Sum("total_documento"),
            compras_count=Count("id"),
        )
    )
    monto_map = {}
    compras_map = {}
    for row in facturas_agg:
        cid = row["cliente_id"]
        monto_map[cid] = (row["monto_total"] or ZERO_MONEY).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        compras_map[cid] = int(row["compras_count"] or 0)

    lineas_agg = (
        FacturaLinea.objects.filter(
            factura__cliente_id__in=client_ids,
            factura__estado=EstadoFactura.VIGENTE,
            factura__fecha__gte=cutoff,
            factura__fecha__lte=ref_date,
        )
        .values("factura__cliente_id")
        .annotate(volumen_total=Sum("cantidad"))
    )
    volumen_map = {
        row["factura__cliente_id"]: (row["volumen_total"] or ZERO_QTY).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        for row in lineas_agg
    }

    enriched = []
    for c in clientes:
        monto = monto_map.get(c.id, ZERO_MONEY)
        volumen = volumen_map.get(c.id, ZERO_QTY)
        compras = compras_map.get(c.id, 0)
        promedio = (monto / compras).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if compras > 0 else ZERO_MONEY
        enriched.append(
            {
                "cliente": c,
                "monto": monto,
                "volumen": volumen,
                "compras": compras,
                "promedio": promedio,
            }
        )

    enriched.sort(key=lambda item: (-item["monto"], -item["volumen"], (item["cliente"].nombre or "").lower()))

    purchasers = [item for item in enriched if item["monto"] > ZERO_MONEY]
    top_cutoff = max(1, math.ceil(len(purchasers) * 0.25)) if purchasers else 0

    result = []
    for idx, item in enumerate(enriched, start=1):
        has_purchases = item["monto"] > ZERO_MONEY
        is_top = has_purchases and idx <= top_cutoff
        if is_top:
            etiqueta = "Top cliente"
        elif has_purchases and item["compras"] >= 2:
            etiqueta = "Frecuente"
        elif has_purchases:
            etiqueta = "Activo"
        else:
            etiqueta = ""

        metrics = {
            "ranking_zona": idx if has_purchases else None,
            "es_top_cliente": is_top,
            "etiqueta_prioridad": etiqueta,
            "monto_ultimos_dias": f"{item['monto']:.2f}",
            "volumen_ultimos_dias": f"{item['volumen']:.3f}",
            "compras_ultimos_dias": item["compras"],
            "monto_promedio": f"{item['promedio']:.2f}",
            "dias_ventana": dias,
        }
        result.append((item["cliente"], metrics))
    return result


def _pct_variation(current_val, avg_val):
    if avg_val <= 0:
        return None
    diff = ((current_val - avg_val) / avg_val) * Decimal("100")
    return float(diff.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def analizar_historial_rutas(zona="", vendedor_id=None, fecha_desde=None, fecha_hasta=None, limit=30):
    """
    Compara cada jornada de ruta (Carga) contra el promedio histórico de la misma
    zona y vendedor, detectando desviaciones (>20% en ticket/volumen, clientes
    frecuentes omitidos, exceso de descuentos o devoluciones).
    """
    cargas_qs = (
        Carga.objects.select_related("vehiculo", "vehiculo__vendedor", "retorno")
        .prefetch_related("lineas", "retorno__lineas")
        .exclude(estado=EstadoCarga.CANCELADA)
        .order_by("-fecha", "-id")
    )
    if vendedor_id:
        cargas_qs = cargas_qs.filter(vehiculo__vendedor_id=vendedor_id)

    all_cargas = list(cargas_qs[:200])
    if not all_cargas:
        return []

    carga_ids = [c.id for c in all_cargas]
    vendedor_ids = {c.vehiculo.vendedor_id for c in all_cargas if c.vehiculo and c.vehiculo.vendedor_id}
    config_map = {
        cfg.vendedor_id: cfg.zona_codigo
        for cfg in ConfiguracionRutaVendedor.objects.filter(vendedor_id__in=vendedor_ids)
    }

    # Cargar facturas de ruta ligadas a estas cargas
    facturas_qs = (
        Factura.objects.filter(
            canal=CanalFactura.RUTA,
            estado=EstadoFactura.VIGENTE,
            lineas__carga_linea__carga_id__in=carga_ids,
        )
        .select_related("cliente")
        .prefetch_related("lineas__carga_linea")
        .distinct()
    )

    facturas_por_carga = defaultdict(list)
    for fac in facturas_qs:
        carga_id_set = {ln.carga_linea.carga_id for ln in fac.lineas.all() if ln.carga_linea_id}
        for cid in carga_id_set:
            if cid in carga_ids:
                facturas_por_carga[cid].append(fac)

    z_names = zona_nombre_map()
    snapshots = []

    for carga in all_cargas:
        facs = facturas_por_carga.get(carga.id, [])
        vend_id = carga.vehiculo.vendedor_id if carga.vehiculo else None
        vend_name = (
            (carga.vehiculo.vendedor.get_full_name().strip() or carga.vehiculo.vendedor.username)
            if (carga.vehiculo and carga.vehiculo.vendedor)
            else "Sin vendedor"
        )

        # Determinar zona efectiva de la carga
        zona_eff = (carga.zona_codigo or "").strip()
        if not zona_eff and facs:
            zone_counts = Counter(f.cliente.zona for f in facs if f.cliente and f.cliente.zona)
            if zone_counts:
                zona_eff = zone_counts.most_common(1)[0][0]
        if not zona_eff and vend_id:
            zona_eff = (config_map.get(vend_id) or "").strip()

        clientes_ids = set()
        monto_total = ZERO_MONEY
        volumen_total = ZERO_QTY
        descuento_total = ZERO_MONEY

        for f in facs:
            clientes_ids.add(f.cliente_id)
            monto_total += f.total_documento or ZERO_MONEY
            fac_desc_lineas = ZERO_MONEY
            for ln in f.lineas.all():
                if ln.carga_linea and ln.carga_linea.carga_id == carga.id:
                    volumen_total += ln.cantidad or ZERO_QTY
                    fac_desc_lineas += ln.descuento_total or ZERO_MONEY
            descuento_total += fac_desc_lineas if fac_desc_lineas > 0 else (f.descuento or ZERO_MONEY)

        facturas_count = len(facs)
        ticket_promedio = (
            (monto_total / facturas_count).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if facturas_count > 0
            else ZERO_MONEY
        )
        base_bruta = monto_total + descuento_total
        descuento_pct = (
            ((descuento_total / base_bruta) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            if base_bruta > 0
            else Decimal("0.0")
        )

        cantidad_cargada = sum((ln.cantidad or ZERO_QTY for ln in carga.lineas.all()), ZERO_QTY)
        retorno = getattr(carga, "retorno", None)
        if retorno is not None:
            cantidad_devuelta = sum(
                ((rl.regresado or ZERO_QTY) + (rl.danado or ZERO_QTY) for rl in retorno.lineas.all()),
                ZERO_QTY,
            )
        elif carga.estado == EstadoCarga.CERRADA:
            cantidad_devuelta = max(ZERO_QTY, cantidad_cargada - volumen_total)
        else:
            cantidad_devuelta = ZERO_QTY

        tasa_devolucion_pct = (
            ((cantidad_devuelta / cantidad_cargada) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            if cantidad_cargada > 0
            else Decimal("0.0")
        )

        snapshots.append(
            {
                "carga": carga,
                "vendedor_id": vend_id,
                "vendedor_nombre": vend_name,
                "zona_codigo": zona_eff,
                "zona_nombre": z_names.get(zona_eff, zona_eff) if zona_eff else "Sin zona definida",
                "clientes_ids": clientes_ids,
                "facturas_count": facturas_count,
                "monto_total": monto_total,
                "ticket_promedio": ticket_promedio,
                "volumen_total": volumen_total,
                "descuento_total": descuento_total,
                "descuento_pct": descuento_pct,
                "cantidad_cargada": cantidad_cargada,
                "cantidad_devuelta": cantidad_devuelta,
                "tasa_devolucion_pct": tasa_devolucion_pct,
            }
        )

    # Pre-cargar nombres de clientes activos por vendedor para alertas de omitidos
    clientes_info = {
        c.id: c
        for c in Cliente.objects.filter(activo=True).only("id", "nombre", "zona", "vendedor_id")
    }

    resultados = []
    for snap in snapshots:
        c = snap["carga"]
        if zona and snap["zona_codigo"] != zona:
            continue
        if fecha_desde and c.fecha < fecha_desde:
            continue
        if fecha_hasta and c.fecha > fecha_hasta:
            continue

        # Baseline histórico: mismas jornadas de ese vendedor y zona (excluyendo la actual)
        baseline = [
            other
            for other in snapshots
            if other["carga"].id != c.id
            and other["vendedor_id"] == snap["vendedor_id"]
            and (not snap["zona_codigo"] or other["zona_codigo"] == snap["zona_codigo"])
        ]
        if not baseline and snap["zona_codigo"]:
            baseline = [
                other
                for other in snapshots
                if other["carga"].id != c.id and other["vendedor_id"] == snap["vendedor_id"]
            ]

        n_base = len(baseline)
        if n_base > 0:
            avg_monto = (sum((b["monto_total"] for b in baseline), ZERO_MONEY) / n_base).quantize(Decimal("0.01"))
            base_with_sales = [b for b in baseline if b["facturas_count"] > 0]
            avg_ticket = (
                (sum((b["ticket_promedio"] for b in base_with_sales), ZERO_MONEY) / len(base_with_sales)).quantize(Decimal("0.01"))
                if base_with_sales
                else ZERO_MONEY
            )
            avg_volumen = (sum((b["volumen_total"] for b in baseline), ZERO_QTY) / n_base).quantize(Decimal("0.001"))
            avg_desc_pct = (sum((b["descuento_pct"] for b in baseline), Decimal("0.0")) / n_base).quantize(Decimal("0.1"))
            avg_dev_pct = (sum((b["tasa_devolucion_pct"] for b in baseline), Decimal("0.0")) / n_base).quantize(Decimal("0.1"))
        else:
            avg_monto = ZERO_MONEY
            avg_ticket = ZERO_MONEY
            avg_volumen = ZERO_QTY
            avg_desc_pct = Decimal("0.0")
            avg_dev_pct = Decimal("0.0")

        var_monto = _pct_variation(snap["monto_total"], avg_monto)
        var_ticket = _pct_variation(snap["ticket_promedio"], avg_ticket) if snap["facturas_count"] > 0 else None
        var_volumen = _pct_variation(snap["volumen_total"], avg_volumen)

        hallazgos = []

        # 1. Clientes frecuentes de la zona que no compraron hoy
        if n_base > 0:
            freq_counter = Counter()
            for b in baseline:
                for cid in b["clientes_ids"]:
                    freq_counter[cid] += 1
            min_freq = 2 if n_base >= 2 else 1
            omitidos = []
            for cid, cnt in freq_counter.most_common():
                if cnt >= min_freq and cid not in snap["clientes_ids"]:
                    cli = clientes_info.get(cid)
                    if cli is None:
                        continue
                    if snap["zona_codigo"] and cli.zona and cli.zona != snap["zona_codigo"]:
                        continue
                    omitidos.append({"id": cid, "nombre": cli.nombre, "jornadas_previas": cnt})
            if omitidos:
                nombres = ", ".join(item["nombre"] for item in omitidos[:4])
                extra = f" (+{len(omitidos) - 4} más)" if len(omitidos) > 4 else ""
                hallazgos.append(
                    {
                        "tipo": "clientes_omitidos",
                        "severidad": "critica" if len(omitidos) >= 3 else "advertencia",
                        "titulo": f"{len(omitidos)} cliente(s) frecuente(s) no compraron hoy",
                        "descripcion": f"Clientes habituales de esta zona sin compra en la jornada: {nombres}{extra}.",
                        "clientes": omitidos,
                    }
                )

        # 2. Variación significativa en volumen total (>20%)
        if var_volumen is not None and abs(var_volumen) > 20:
            es_caida = var_volumen < 0
            hallazgos.append(
                {
                    "tipo": "volumen_variacion",
                    "severidad": "advertencia" if es_caida else "positiva",
                    "titulo": "Caída significativa de volumen (>20%)" if es_caida else "Aumento significativo de volumen (>20%)",
                    "descripcion": (
                        f"El volumen vendido ({snap['volumen_total']:.1f} und/lb) varió "
                        f"{var_volumen:+.1f}% respecto al promedio histórico ({avg_volumen:.1f})."
                    ),
                    "variacion_pct": var_volumen,
                }
            )

        # 3. Variación significativa en ticket promedio (>20%)
        if var_ticket is not None and abs(var_ticket) > 20:
            es_caida = var_ticket < 0
            hallazgos.append(
                {
                    "tipo": "ticket_variacion",
                    "severidad": "advertencia" if es_caida else "positiva",
                    "titulo": "Caída en el ticket promedio (>20%)" if es_caida else "Aumento en el ticket promedio (>20%)",
                    "descripcion": (
                        f"El ticket promedio (L {snap['ticket_promedio']:,.2f}) varió "
                        f"{var_ticket:+.1f}% frente al promedio histórico (L {avg_ticket:,.2f})."
                    ),
                    "variacion_pct": var_ticket,
                }
            )

        # 4. Exceso de descuentos otorgados
        desc_umbral = max(avg_desc_pct * Decimal("1.25"), avg_desc_pct + Decimal("2.0"))
        if snap["descuento_pct"] >= Decimal("3.0") and (
            (n_base > 0 and snap["descuento_pct"] > desc_umbral) or (n_base == 0 and snap["descuento_pct"] >= Decimal("5.0"))
        ):
            hallazgos.append(
                {
                    "tipo": "exceso_descuentos",
                    "severidad": "advertencia",
                    "titulo": "Exceso de descuentos otorgados",
                    "descripcion": (
                        f"Se otorgó {snap['descuento_pct']:.1f}% en descuentos (L {snap['descuento_total']:,.2f}), "
                        f"por encima del promedio histórico ({avg_desc_pct:.1f}%)."
                    ),
                }
            )

        # 5. Exceso de productos devueltos / no vendidos
        dev_umbral = max(avg_dev_pct * Decimal("1.25"), avg_dev_pct + Decimal("5.0"))
        if snap["tasa_devolucion_pct"] >= Decimal("10.0") and (
            (n_base > 0 and snap["tasa_devolucion_pct"] > dev_umbral) or (n_base == 0 and snap["tasa_devolucion_pct"] >= Decimal("20.0"))
        ):
            hallazgos.append(
                {
                    "tipo": "exceso_devoluciones",
                    "severidad": "advertencia",
                    "titulo": "Alto retorno / producto no vendido",
                    "descripcion": (
                        f"Retornó o quedó sin vender el {snap['tasa_devolucion_pct']:.1f}% de la carga "
                        f"({snap['cantidad_devuelta']:.1f} und/lb), frente a un promedio histórico de {avg_dev_pct:.1f}%."
                    ),
                }
            )

        resultados.append(
            {
                "carga_id": c.id,
                "fecha": c.fecha.isoformat(),
                "vehiculo_id": c.vehiculo_id,
                "vehiculo_nombre": c.vehiculo.nombre if c.vehiculo else "",
                "vendedor_id": snap["vendedor_id"],
                "vendedor_nombre": snap["vendedor_nombre"],
                "zona_codigo": snap["zona_codigo"],
                "zona_nombre": snap["zona_nombre"],
                "ruta_autorizada": c.ruta_autorizada,
                "estado": c.estado,
                "estado_label": c.get_estado_display(),
                "jornadas_historicas": n_base,
                "metricas": {
                    "facturas_count": snap["facturas_count"],
                    "clientes_atendidos": len(snap["clientes_ids"]),
                    "monto_total": f"{snap['monto_total']:.2f}",
                    "ticket_promedio": f"{snap['ticket_promedio']:.2f}",
                    "volumen_total": f"{snap['volumen_total']:.3f}",
                    "descuento_total": f"{snap['descuento_total']:.2f}",
                    "descuento_pct": f"{snap['descuento_pct']:.1f}",
                    "cantidad_cargada": f"{snap['cantidad_cargada']:.3f}",
                    "cantidad_devuelta": f"{snap['cantidad_devuelta']:.3f}",
                    "tasa_devolucion_pct": f"{snap['tasa_devolucion_pct']:.1f}",
                },
                "historico": {
                    "monto_total": f"{avg_monto:.2f}",
                    "ticket_promedio": f"{avg_ticket:.2f}",
                    "volumen_total": f"{avg_volumen:.3f}",
                    "descuento_pct": f"{avg_desc_pct:.1f}",
                    "tasa_devolucion_pct": f"{avg_dev_pct:.1f}",
                },
                "variaciones": {
                    "monto_pct": var_monto,
                    "ticket_pct": var_ticket,
                    "volumen_pct": var_volumen,
                },
                "hallazgos": hallazgos,
                "es_diferente": len(hallazgos) > 0,
            }
        )
        if len(resultados) >= limit:
            break

    return resultados
