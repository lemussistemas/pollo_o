from datetime import datetime, time as dt_time, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from bodega.models import EstadoJornadaBodega, Existencia, JornadaBodega, Movimiento, TipoMovimiento
from clientes.models import Cliente
from distribucion.models import Carga, LiquidacionRuta
from facturacion.models import EstadoFactura, EstadoNota, EstadoTurnoCaja, Factura, FacturaLinea, NotaCredito, Pago, TurnoCaja
from libros.cierre_diario_views import alertas_sar_cai
from libros.models import CierreDiario


def _user_display_name(user):
    if user is None:
        return ""
    return (user.get_full_name() or "").strip() or user.username


def _rango_local(dia):
    tz = timezone.get_current_timezone()
    inicio = timezone.make_aware(datetime.combine(dia, dt_time.min), tz)
    fin = timezone.make_aware(datetime.combine(dia, dt_time.max), tz)
    return inicio, fin


def _clientes_pago_vencido(today):
    facs = list(
        Factura.objects.filter(
            estado=EstadoFactura.VIGENTE,
            fecha_vencimiento__isnull=False,
            fecha_vencimiento__lt=today,
        )
        .values(
            "id",
            "codigo",
            "serie",
            "numero",
            "fecha_vencimiento",
            "cliente_id",
            "cliente__codigo",
            "cliente__nombre",
        )
        .order_by("fecha_vencimiento", "id")
    )
    if not facs:
        return [], Decimal("0.00")

    fac_ids = [f["id"] for f in facs]
    bruto_map = {
        r["factura_id"]: r["total"]
        for r in FacturaLinea.objects.filter(factura_id__in=fac_ids)
        .values("factura_id")
        .annotate(total=Coalesce(Sum("importe"), Decimal("0.00")))
    }
    notas_map = {
        r["factura_id"]: r["total"]
        for r in NotaCredito.objects.filter(factura_id__in=fac_ids, estado=EstadoNota.VIGENTE)
        .values("factura_id")
        .annotate(total=Coalesce(Sum("total"), Decimal("0.00")))
    }
    pagos_map = {
        r["factura_id"]: r["total"]
        for r in Pago.objects.filter(factura_id__in=fac_ids)
        .values("factura_id")
        .annotate(total=Coalesce(Sum("monto"), Decimal("0.00")))
    }

    por_cliente = {}
    total_vencido = Decimal("0.00")
    for f in facs:
        fid = f["id"]
        saldo = bruto_map.get(fid, Decimal("0.00")) - notas_map.get(fid, Decimal("0.00")) - pagos_map.get(fid, Decimal("0.00"))
        if saldo <= Decimal("0.00"):
            continue
        dias_mora = max((today - f["fecha_vencimiento"]).days, 0)
        total_vencido += saldo
        cid = f["cliente_id"]
        if cid not in por_cliente:
            por_cliente[cid] = {
                "cliente_id": cid,
                "cliente_codigo": f["cliente__codigo"],
                "cliente_nombre": f["cliente__nombre"],
                "facturas_vencidas": 0,
                "saldo_vencido": Decimal("0.00"),
                "dias_mora_max": 0,
            }
        entry = por_cliente[cid]
        entry["facturas_vencidas"] += 1
        entry["saldo_vencido"] += saldo
        if dias_mora > entry["dias_mora_max"]:
            entry["dias_mora_max"] = dias_mora

    clientes_vencidos = sorted(por_cliente.values(), key=lambda x: (-x["saldo_vencido"], -x["dias_mora_max"]))
    return clientes_vencidos, total_vencido


def _clientes_cerca_limite_credito():
    clientes = list(
        Cliente.objects.filter(
            activo=True,
            credito_habilitado=True,
            limite_credito__isnull=False,
            limite_credito__gt=0,
        ).values("id", "codigo", "nombre", "limite_credito")
    )
    if not clientes:
        return []

    cli_ids = [c["id"] for c in clientes]
    bruto_map = {
        r["factura__cliente_id"]: r["total"]
        for r in FacturaLinea.objects.filter(
            factura__estado=EstadoFactura.VIGENTE,
            factura__cliente_id__in=cli_ids,
        )
        .values("factura__cliente_id")
        .annotate(total=Coalesce(Sum("importe"), Decimal("0.00")))
    }
    notas_map = {
        r["factura__cliente_id"]: r["total"]
        for r in NotaCredito.objects.filter(
            estado=EstadoNota.VIGENTE,
            factura__estado=EstadoFactura.VIGENTE,
            factura__cliente_id__in=cli_ids,
        )
        .values("factura__cliente_id")
        .annotate(total=Coalesce(Sum("total"), Decimal("0.00")))
    }
    pagos_map = {
        r["factura__cliente_id"]: r["total"]
        for r in Pago.objects.filter(
            factura__estado=EstadoFactura.VIGENTE,
            factura__cliente_id__in=cli_ids,
        )
        .values("factura__cliente_id")
        .annotate(total=Coalesce(Sum("monto"), Decimal("0.00")))
    }

    cerca = []
    for c in clientes:
        cid = c["id"]
        limite = c["limite_credito"] or Decimal("0.00")
        if limite <= Decimal("0.00"):
            continue
        saldo = bruto_map.get(cid, Decimal("0.00")) - notas_map.get(cid, Decimal("0.00")) - pagos_map.get(cid, Decimal("0.00"))
        if saldo <= Decimal("0.00"):
            continue
        pct = (saldo / limite) * Decimal("100.0")
        if pct >= Decimal("85.0"):
            cerca.append(
                {
                    "cliente_id": cid,
                    "cliente_codigo": c["codigo"],
                    "cliente_nombre": c["nombre"],
                    "saldo_actual": saldo,
                    "limite_credito": limite,
                    "porcentaje_uso": pct,
                }
            )
    cerca.sort(key=lambda x: (-x["porcentaje_uso"], -x["saldo_actual"]))
    return cerca


def _construir_resumen_ayer(today):
    ayer = today - timedelta(days=1)
    inicio_ayer, fin_ayer = _rango_local(ayer)

    facturas_ayer = list(Factura.objects.filter(fecha=ayer, estado=EstadoFactura.VIGENTE))
    ventas_contado = sum(
        (f.total_documento for f in facturas_ayer if f.condicion == "contado"),
        Decimal("0.00"),
    )
    ventas_credito = sum(
        (f.total_documento for f in facturas_ayer if f.condicion == "credito"),
        Decimal("0.00"),
    )
    ventas_totales = ventas_contado + ventas_credito

    cierre_ayer = CierreDiario.objects.filter(fecha=ayer).first()
    cajas_auto = list(
        TurnoCaja.objects.filter(
            fecha_apertura__range=(inicio_ayer, fin_ayer),
            cierre_automatico=True,
        )
        .select_related("punto")
        .order_by("id")
    )
    camiones_auto = list(
        Carga.objects.filter(fecha=ayer, cierre_automatico=True)
        .select_related("vehiculo")
        .order_by("id")
    )
    bodega_dejada_abierta = (
        JornadaBodega.objects.filter(fecha=ayer)
        .filter(Q(estado=EstadoJornadaBodega.ABIERTA) | Q(cerrada_en__gt=fin_ayer))
        .exists()
    )
    tuvo_cierre_automatico = bool(
        cajas_auto
        or camiones_auto
        or bodega_dejada_abierta
        or (cierre_ayer and cierre_ayer.cierre_automatico and ventas_totales > Decimal("0.00"))
    )

    turnos_dif = {}
    for t in (
        TurnoCaja.objects.filter(
            Q(fecha_apertura__range=(inicio_ayer, fin_ayer))
            | Q(fecha_cierre__range=(inicio_ayer, fin_ayer))
        )
        .exclude(diferencia_efectivo=0)
        .select_related("punto", "usuario_cierre", "usuario_apertura")
    ):
        turnos_dif[t.id] = {
            "turno_id": t.id,
            "punto": t.punto.name,
            "usuario": _user_display_name(t.usuario_cierre or t.usuario_apertura) or "Sistema",
            "diferencia": f"{t.diferencia_efectivo:.2f}",
        }
    diferencias_arqueo = list(turnos_dif.values())

    liqs_dif = {}
    for liq in (
        LiquidacionRuta.objects.filter(
            Q(carga__fecha=ayer) | Q(creado_en__range=(inicio_ayer, fin_ayer))
        )
        .filter(
            Q(diferencia_monetaria__lt=0)
            | Q(diferencia_monetaria__gt=0)
            | Q(tiene_diferencia_fisica=True)
        )
        .select_related("carga__vehiculo", "creado_por")
    ):
        liqs_dif[liq.id] = {
            "liquidacion_id": liq.id,
            "carga_id": liq.carga_id,
            "vehiculo": liq.carga.vehiculo.nombre,
            "usuario": _user_display_name(liq.creado_por) or "Sistema",
            "diferencia_monetaria": f"{liq.diferencia_monetaria:.2f}",
            "tiene_diferencia_fisica": liq.tiene_diferencia_fisica,
            "detalle_diferencia_fisica": liq.detalle_diferencia_fisica,
        }
    diferencias_ruta = list(liqs_dif.values())

    anuladas_ayer = list(
        Factura.objects.filter(estado=EstadoFactura.ANULADA)
        .filter(Q(anulado_en__range=(inicio_ayer, fin_ayer)) | Q(anulado_en__isnull=True, fecha=ayer))
        .select_related("anulado_por", "creado_por", "cliente")
        .order_by("-anulado_en", "-id")
    )
    anulaciones_total = sum((f.total_documento for f in anuladas_ayer), Decimal("0.00"))

    mermas_ayer = list(
        Movimiento.objects.filter(
            tipo=TipoMovimiento.SALIDA_DANADO,
            creado_en__range=(inicio_ayer, fin_ayer),
        )
    )
    mermas_unidades = sum((abs(m.cantidad) for m in mermas_ayer), Decimal("0.000"))
    mermas_valor = sum((m.costo_total for m in mermas_ayer), Decimal("0.00"))

    es_relevante = bool(
        ventas_totales > Decimal("0.00")
        or tuvo_cierre_automatico
        or diferencias_arqueo
        or diferencias_ruta
        or anuladas_ayer
        or mermas_unidades > Decimal("0.000")
        or mermas_valor > Decimal("0.00")
    )
    if not es_relevante:
        return None

    partes = [f"Ventas L {ventas_totales:,.2f}"]
    if tuvo_cierre_automatico:
        auto_cnt = len(cajas_auto) + len(camiones_auto) + (1 if bodega_dejada_abierta else 0)
        if auto_cnt > 0:
            partes.append(f"{auto_cnt} cierre(s) automático(s)")
        else:
            partes.append("1 cierre automático")
    if anuladas_ayer:
        partes.append(f"{len(anuladas_ayer)} anulación(es)")
    if diferencias_arqueo:
        partes.append(f"{len(diferencias_arqueo)} diferencia(s) en caja")
    if diferencias_ruta:
        partes.append(f"{len(diferencias_ruta)} diferencia(s) en ruta")
    if mermas_valor > Decimal("0.00") or mermas_unidades > Decimal("0.000"):
        partes.append(f"mermas L {mermas_valor:,.2f}")

    fecha_ddmm = ayer.strftime("%d/%m")
    return {
        "fecha": ayer.isoformat(),
        "fecha_label": fecha_ddmm,
        "resumen_linea": f"Resumen de ayer ({fecha_ddmm}): " + " · ".join(partes),
        "ventas_totales": f"{ventas_totales:.2f}",
        "ventas_contado": f"{ventas_contado:.2f}",
        "ventas_credito": f"{ventas_credito:.2f}",
        "facturas_count": len(facturas_ayer),
        "tuvo_cierre_automatico": tuvo_cierre_automatico,
        "cajas_auto_cerradas": [
            {"turno_id": t.id, "punto": t.punto.name} for t in cajas_auto
        ],
        "camiones_auto_cerrados": [
            {"carga_id": c.id, "vehiculo": c.vehiculo.nombre} for c in camiones_auto
        ],
        "bodega_dejada_abierta": bodega_dejada_abierta,
        "diferencias_arqueo_caja": diferencias_arqueo,
        "diferencias_liquidacion_ruta": diferencias_ruta,
        "facturas_anuladas": [
            {
                "numero": f"{f.serie}-{f.numero}" if f.numero else f.codigo,
                "cliente": f.cliente.nombre,
                "usuario": _user_display_name(f.anulado_por or f.creado_por) or "Sistema",
                "motivo": f.motivo_anulacion or "Sin motivo registrado",
                "monto": f"{f.total_documento:.2f}",
            }
            for f in anuladas_ayer[:30]
        ],
        "anulaciones_total": f"{anulaciones_total:.2f}",
        "mermas_unidades": f"{mermas_unidades:.3f}",
        "mermas_valor": f"{mermas_valor:.2f}",
        "accion_label": "Cierre del Día",
        "accion_ruta": f"/cierre-dia?fecha={ayer.isoformat()}",
    }


def construir_novedades_gerencia(
    *,
    today,
    cajas,
    jornada_abierta,
    sol_aprobacion,
    sol_por_cargar,
    cargas_regreso,
    compras_pendientes,
    creditos_pendientes,
    stock_criticos,
    inactividad_recientes,
    precios_bajo_min,
):
    inicio_hoy, fin_hoy = _rango_local(today)
    items = []

    # 1. Operación por abrir / bloqueos inmediatos
    cajas_abiertas = sum(1 for c in cajas if c["estado"] == "ABIERTA")
    if len(cajas) == 0 or cajas_abiertas == 0:
        items.append(
            {
                "id": "abrir_caja",
                "categoria": "operacion",
                "prioridad": "critica",
                "titulo": "Abrir caja para comenzar a facturar",
                "accion_label": "Ir a Caja",
                "accion_ruta": "/caja",
                "detalles": [],
            }
        )
    elif cajas_abiertas < len(cajas):
        cerradas = [c for c in cajas if c["estado"] != "ABIERTA"]
        items.append(
            {
                "id": "cajas_cerradas_parcial",
                "categoria": "operacion",
                "prioridad": "advertencia",
                "titulo": f"{len(cerradas)} caja(s) cerrada(s)",
                "accion_label": "Ir a Caja",
                "accion_ruta": "/caja",
                "detalles": [
                    {"titulo": c["punto_nombre"], "detalle": "Caja cerrada"}
                    for c in cerradas
                ],
            }
        )

    if jornada_abierta is None:
        items.append(
            {
                "id": "abrir_bodega",
                "categoria": "operacion",
                "prioridad": "critica",
                "titulo": "Abrir bodega para registrar entradas y despachos",
                "accion_label": "Ir a Bodega",
                "accion_ruta": "/bodega",
                "detalles": [],
            }
        )

    if cargas_regreso > 0:
        items.append(
            {
                "id": "regresos_pendientes",
                "categoria": "operacion",
                "prioridad": "critica",
                "titulo": f"{cargas_regreso} camión(es) pendiente(s) de chequeo de regreso",
                "accion_label": "Chequear regreso",
                "accion_ruta": "/regreso",
                "detalles": [],
            }
        )
    if sol_aprobacion > 0:
        items.append(
            {
                "id": "solicitudes_carga",
                "categoria": "operacion",
                "prioridad": "advertencia",
                "titulo": f"{sol_aprobacion} solicitud(es) de carga por aprobar",
                "accion_label": "Ir a Despacho",
                "accion_ruta": "/despacho",
                "detalles": [],
            }
        )
    if sol_por_cargar > 0:
        items.append(
            {
                "id": "camiones_por_cargar",
                "categoria": "operacion",
                "prioridad": "advertencia",
                "titulo": f"{sol_por_cargar} camión(es) aprobado(s) pendiente(s) de cargar en Bodega",
                "accion_label": "Ir a Despacho",
                "accion_ruta": "/despacho",
                "detalles": [],
            }
        )
    if compras_pendientes > 0:
        items.append(
            {
                "id": "compras_pendientes_bodega",
                "categoria": "operacion",
                "prioridad": "advertencia",
                "titulo": f"{compras_pendientes} compra(s) pendiente(s) de recepción física",
                "accion_label": "Ir a Bodega",
                "accion_ruta": "/bodega",
                "detalles": [],
            }
        )
    if creditos_pendientes > 0:
        items.append(
            {
                "id": "creditos_pendientes",
                "categoria": "clientes_cobros",
                "prioridad": "info",
                "titulo": f"{creditos_pendientes} solicitud(es) de crédito pendiente(s) de aprobación",
                "accion_label": "Revisar créditos",
                "accion_ruta": "/clientes",
                "detalles": [],
            }
        )

    # 2. Control del día (hoy)
    anuladas_hoy = list(
        Factura.objects.filter(estado=EstadoFactura.ANULADA)
        .filter(Q(anulado_en__range=(inicio_hoy, fin_hoy)) | Q(anulado_en__isnull=True, fecha=today))
        .select_related("anulado_por", "creado_por", "cliente")
        .order_by("-anulado_en", "-id")
    )
    if anuladas_hoy:
        total_anuladas = sum((f.total_documento for f in anuladas_hoy), Decimal("0.00"))
        items.append(
            {
                "id": "facturas_anuladas_hoy",
                "categoria": "control_dia",
                "prioridad": "advertencia",
                "titulo": f"{len(anuladas_hoy)} factura(s) anulada(s) hoy (L {total_anuladas:,.2f})",
                "accion_label": "Ver Facturas",
                "accion_ruta": "/facturas",
                "detalles": [
                    {
                        "numero": f"{f.serie}-{f.numero}" if f.numero else f.codigo,
                        "cliente": f.cliente.nombre,
                        "usuario": _user_display_name(f.anulado_por or f.creado_por) or "Sistema",
                        "motivo": f.motivo_anulacion or "Sin motivo registrado",
                        "monto": f"{f.total_documento:.2f}",
                    }
                    for f in anuladas_hoy[:30]
                ],
            }
        )

    diferencias_hoy = []
    for t in (
        TurnoCaja.objects.filter(
            estado__in=[EstadoTurnoCaja.CERRADA, EstadoTurnoCaja.CIERRE_AUTOMATICO_PENDIENTE],
            fecha_cierre__range=(inicio_hoy, fin_hoy),
        )
        .exclude(diferencia_efectivo=0)
        .select_related("punto", "usuario_cierre", "usuario_apertura")
    ):
        diferencias_hoy.append(
            {
                "tipo": "Arqueo de caja",
                "referencia": t.punto.name,
                "usuario": _user_display_name(t.usuario_cierre or t.usuario_apertura) or "Sistema",
                "detalle": f"Diferencia de efectivo: L {t.diferencia_efectivo:.2f}",
                "monto": f"{t.diferencia_efectivo:.2f}",
            }
        )
    for liq in (
        LiquidacionRuta.objects.filter(creado_en__range=(inicio_hoy, fin_ayer_or_hoy := fin_hoy))
        .filter(
            Q(diferencia_monetaria__lt=0)
            | Q(diferencia_monetaria__gt=0)
            | Q(tiene_diferencia_fisica=True)
        )
        .select_related("carga__vehiculo", "creado_por")
    ):
        _ = fin_ayer_or_hoy
        partes_dif = []
        if liq.diferencia_monetaria != 0:
            partes_dif.append(f"Dif. monetaria L {liq.diferencia_monetaria:.2f}")
        if liq.tiene_diferencia_fisica:
            partes_dif.append(liq.detalle_diferencia_fisica or "Diferencia física/dañado")
        diferencias_hoy.append(
            {
                "tipo": "Liquidación de ruta",
                "referencia": liq.carga.vehiculo.nombre,
                "usuario": _user_display_name(liq.creado_por) or "Sistema",
                "detalle": " · ".join(partes_dif),
                "monto": f"{liq.diferencia_monetaria:.2f}",
            }
        )
    if diferencias_hoy:
        items.append(
            {
                "id": "diferencia_arqueo_liquidacion",
                "categoria": "control_dia",
                "prioridad": "critica",
                "titulo": "Diferencia detectada en arqueo de caja / liquidación de ruta",
                "accion_label": "Cierre del Día",
                "accion_ruta": "/cierre-dia",
                "detalles": diferencias_hoy,
            }
        )

    cai_alertas = alertas_sar_cai()
    if cai_alertas:
        items.append(
            {
                "id": "cai_alerta",
                "categoria": "control_dia",
                "prioridad": "critica" if any(a["severidad"] == "critica" for a in cai_alertas) else "advertencia",
                "titulo": "CAI próximo a vencer o agotarse",
                "accion_label": "Revisar CAI",
                "accion_ruta": "/facturas",
                "detalles": cai_alertas,
            }
        )

    precios_hoy = [p for p in precios_bajo_min if timezone.localdate(p.creado_en) == today]
    if precios_hoy:
        items.append(
            {
                "id": "precios_bajo_minimo",
                "categoria": "control_dia",
                "prioridad": "advertencia",
                "titulo": f"{len(precios_hoy)} precio(s) bajo mínimo de ganancia hoy",
                "accion_label": "Revisar Productos",
                "accion_ruta": "/productos",
                "detalles": [
                    {
                        "modulo": p.modulo,
                        "usuario": _user_display_name(p.usuario) or "Sistema",
                        "detalle": p.detalle,
                        "creado_en": p.creado_en.isoformat(),
                    }
                    for p in precios_hoy[:20]
                ],
            }
        )

    # 3. Inventario
    if stock_criticos:
        items.append(
            {
                "id": "stock_bajo",
                "categoria": "inventario",
                "prioridad": "critica" if any(al.existencia_actual <= 0 for al in stock_criticos) else "advertencia",
                "titulo": f"Stock bajo en {len(stock_criticos)} producto(s)",
                "accion_label": "Ver en Bodega",
                "accion_ruta": "/bodega",
                "detalles": [
                    {
                        "producto_id": al.producto_id,
                        "producto_nombre": al.producto.nombre,
                        "producto_codigo": al.producto.codigo,
                        "ubicacion": al.ubicacion.nombre,
                        "existencia_actual": f"{al.existencia_actual:.3f}",
                        "stock_minimo": f"{al.stock_minimo:.3f}",
                    }
                    for al in stock_criticos
                ],
            }
        )

    limite_vence = today + timedelta(days=7)
    lotes_vencer = list(
        Existencia.objects.filter(
            cantidad__gt=0,
            fecha_vencimiento__isnull=False,
            fecha_vencimiento__lte=limite_vence,
        )
        .select_related("producto", "ubicacion")
        .order_by("fecha_vencimiento", "producto__nombre")[:50]
    )
    if lotes_vencer:
        items.append(
            {
                "id": "proximos_vencer",
                "categoria": "inventario",
                "prioridad": "critica" if any(ex.fecha_vencimiento <= today for ex in lotes_vencer) else "advertencia",
                "titulo": f"{len(lotes_vencer)} producto(s) cercanos a vencer (≤ 7 días)",
                "accion_label": "Ver en Bodega",
                "accion_ruta": "/bodega",
                "detalles": [
                    {
                        "producto_id": ex.producto_id,
                        "producto_nombre": ex.producto.nombre,
                        "producto_codigo": ex.producto.codigo,
                        "ubicacion": ex.ubicacion.nombre if ex.ubicacion_id else "Bodega Principal",
                        "lote": ex.lote or "Sin lote",
                        "fecha_vencimiento": ex.fecha_vencimiento.isoformat(),
                        "dias_restantes": (ex.fecha_vencimiento - today).days,
                        "cantidad": f"{ex.cantidad:.3f}",
                    }
                    for ex in lotes_vencer
                ],
            }
        )

    # 4. Clientes y Cobros
    clientes_vencidos, total_vencido = _clientes_pago_vencido(today)
    if clientes_vencidos:
        items.append(
            {
                "id": "pagos_vencidos",
                "categoria": "clientes_cobros",
                "prioridad": "advertencia",
                "titulo": f"{len(clientes_vencidos)} cliente(s) con pago vencido (Total: L {total_vencido:,.2f})",
                "accion_label": "Ir a CxC",
                "accion_ruta": "/caja?tab=cxc",
                "detalles": [
                    {
                        "cliente_id": c["cliente_id"],
                        "cliente_codigo": c["cliente_codigo"],
                        "cliente_nombre": c["cliente_nombre"],
                        "facturas_vencidas": c["facturas_vencidas"],
                        "saldo_vencido": f"{c['saldo_vencido']:.2f}",
                        "dias_mora_max": c["dias_mora_max"],
                    }
                    for c in clientes_vencidos[:50]
                ],
            }
        )

    inactivos_unicos = []
    seen_inactivos = set()
    for h in inactividad_recientes:
        if h.cliente_id not in seen_inactivos:
            seen_inactivos.add(h.cliente_id)
            inactivos_unicos.append(h)
    if inactivos_unicos:
        items.append(
            {
                "id": "clientes_inactividad_cat1",
                "categoria": "clientes_cobros",
                "prioridad": "info",
                "titulo": f"{len(inactivos_unicos)} cliente(s) sin compras en más de 1 mes perdieron sus descuentos (Cat 1)",
                "accion_label": "Ver Clientes",
                "accion_ruta": "tab:clientes",
                "detalles": [
                    {
                        "cliente_id": h.cliente_id,
                        "cliente_codigo": h.cliente.codigo,
                        "cliente_nombre": h.cliente.nombre,
                        "detalle": h.detalle,
                        "creado_en": h.creado_en.isoformat(),
                    }
                    for h in inactivos_unicos
                ],
            }
        )

    cerca_limite = _clientes_cerca_limite_credito()
    if cerca_limite:
        items.append(
            {
                "id": "clientes_cerca_limite_credito",
                "categoria": "clientes_cobros",
                "prioridad": "info",
                "titulo": f"{len(cerca_limite)} cliente(s) cerca de su límite de crédito (≥ 85%)",
                "accion_label": "Ir a CxC",
                "accion_ruta": "/caja?tab=cxc",
                "detalles": [
                    {
                        "cliente_id": c["cliente_id"],
                        "cliente_codigo": c["cliente_codigo"],
                        "cliente_nombre": c["cliente_nombre"],
                        "saldo_actual": f"{c['saldo_actual']:.2f}",
                        "limite_credito": f"{c['limite_credito']:.2f}",
                        "porcentaje_uso": f"{c['porcentaje_uso']:.1f}",
                    }
                    for c in cerca_limite[:50]
                ],
            }
        )

    prioridad_rank = {"critica": 0, "advertencia": 1, "info": 2}
    categoria_rank = {"operacion": 0, "control_dia": 1, "inventario": 2, "clientes_cobros": 3}
    items.sort(
        key=lambda it: (
            prioridad_rank.get(it["prioridad"], 9),
            categoria_rank.get(it["categoria"], 9),
        )
    )

    resumen_ayer = _construir_resumen_ayer(today)
    criticas_cnt = sum(1 for it in items if it["prioridad"] == "critica")
    adv_cnt = sum(1 for it in items if it["prioridad"] == "advertencia")

    return {
        "fecha": today.isoformat(),
        "fecha_ayer": (today - timedelta(days=1)).isoformat(),
        "total_pendientes": len(items),
        "criticas": criticas_cnt,
        "advertencias": adv_cnt,
        "items": items,
        "resumen_ayer": resumen_ayer,
    }
