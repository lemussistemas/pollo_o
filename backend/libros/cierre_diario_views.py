from datetime import date, datetime, time
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from bodega.models import Compra, EstadoCompra, Existencia, Movimiento, SolicitudAjusteInventario, TipoMovimiento, Ubicacion
from clientes.models import PuntoVenta
from distribucion.models import Carga, EstadoCarga, LiquidacionRuta, Vehiculo
from facturacion.billetes import alertas_sencillo_turno, normalizar_desglose
from facturacion.models import (
    DENOMINACIONES_BILLETES,
    EstadoFactura,
    EstadoTurnoCaja,
    Factura,
    FacturaLinea,
    FormaPago,
    MovimientoCaja,
    Pago,
    RangoFiscal,
    TurnoCaja,
)

from .models import BitacoraContable, CierreDiario, EstadoCierreDiario, InstantaneaAperturaDiaria


def _es_gerencia_o_contabilidad(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


def _puede_ver_cierre_diario(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(_es_gerencia_o_contabilidad(user) or role_code == "chequeo")


def _parse_fecha(raw):
    if not raw:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Fecha inválida. Usa formato YYYY-MM-DD."}) from exc


def _rango_dia(dia):
    tz = timezone.get_current_timezone()
    inicio = timezone.make_aware(datetime.combine(dia, time.min), tz)
    fin = timezone.make_aware(datetime.combine(dia, time.max), tz)
    return inicio, fin


def _user_label(user):
    if not user:
        return "Sistema"
    return user.get_full_name().strip() or user.username


def _capturar_estado_actual():
    ubicaciones = list(Ubicacion.objects.filter(activa=True).select_related("punto_venta", "vehiculo"))
    por_ubicacion = {}
    total_qty = Decimal("0.000")
    total_valor = Decimal("0.00")

    for ub in ubicaciones:
        por_ubicacion[ub.id] = {
            "ubicacion_id": ub.id,
            "codigo": ub.codigo,
            "nombre": ub.nombre,
            "tipo": ub.tipo,
            "tipo_label": ub.get_tipo_display(),
            "cantidad": Decimal("0.000"),
            "valor": Decimal("0.00"),
        }

    sin_ub_qty = Decimal("0.000")
    sin_ub_val = Decimal("0.00")
    for ex in Existencia.objects.select_related("ubicacion", "producto").all():
        qty = ex.cantidad or Decimal("0.000")
        costo = ex.costo_unitario or ex.producto.costo_ultimo or Decimal("0.00")
        val = (qty * costo).quantize(Decimal("0.01"))
        total_qty += qty
        total_valor += val
        if ex.ubicacion_id and ex.ubicacion_id in por_ubicacion:
            por_ubicacion[ex.ubicacion_id]["cantidad"] += qty
            por_ubicacion[ex.ubicacion_id]["valor"] += val
        else:
            sin_ub_qty += qty
            sin_ub_val += val

    ubicaciones_list = [
        {
            "ubicacion_id": row["ubicacion_id"],
            "codigo": row["codigo"],
            "nombre": row["nombre"],
            "tipo": row["tipo"],
            "tipo_label": row["tipo_label"],
            "cantidad": f"{row['cantidad']:.3f}",
            "valor": f"{row['valor']:.2f}",
        }
        for row in por_ubicacion.values()
    ]
    if sin_ub_qty != 0:
        ubicaciones_list.append(
            {
                "ubicacion_id": None,
                "codigo": "SIN-UB",
                "nombre": "Sin ubicación asignada",
                "tipo": "general",
                "tipo_label": "General",
                "cantidad": f"{sin_ub_qty:.3f}",
                "valor": f"{sin_ub_val:.2f}",
            }
        )

    cajas = []
    for punto in PuntoVenta.objects.all():
        turno = TurnoCaja.objects.filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).first()
        cajas.append(
            {
                "punto_id": punto.id,
                "punto_nombre": punto.name,
                "monto_inicial": f"{turno.monto_inicial:.2f}" if turno else "0.00",
                "desglose_inicial": normalizar_desglose(turno.desglose_inicial) if turno else {},
            }
        )

    flota = {
        "camiones_activos": Vehiculo.objects.filter(activo=True).count(),
        "vehiculos": list(Vehiculo.objects.filter(activo=True).values("id", "codigo", "nombre", "tipo")),
    }

    return (
        {
            "cantidad_total": f"{total_qty:.3f}",
            "valor_total": f"{total_valor:.2f}",
            "por_ubicacion": ubicaciones_list,
        },
        cajas,
        flota,
    )


def asegurar_fotografia_apertura(dia, usuario=None, forzar=False):
    existente = InstantaneaAperturaDiaria.objects.filter(fecha=dia).first()
    if existente and not forzar:
        return existente
    inv, cajas, flota = _capturar_estado_actual()
    if existente:
        existente.inventario_global = inv
        existente.cajas_iniciales = cajas
        existente.flota_inicial = flota
        existente.capturada_por = usuario
        existente.capturada_en = timezone.now()
        existente.save()
        return existente
    return InstantaneaAperturaDiaria.objects.create(
        fecha=dia,
        capturada_por=usuario,
        inventario_global=inv,
        cajas_iniciales=cajas,
        flota_inicial=flota,
    )


def _construir_bloque_inventario(dia, snapshot):
    inicio_dt, fin_dt = _rango_dia(dia)
    ubicaciones = list(Ubicacion.objects.filter(activa=True).select_related("punto_venta"))
    ub_by_punto = {u.punto_venta_id: u.id for u in ubicaciones if u.punto_venta_id}
    bodega_principal = next((u for u in ubicaciones if u.tipo == "bodega_principal"), ubicaciones[0] if ubicaciones else None)

    snap_map = {}
    snap_val_map = {}
    if snapshot and isinstance(snapshot.inventario_global, dict):
        for row in snapshot.inventario_global.get("por_ubicacion", []):
            snap_map[row.get("ubicacion_id")] = Decimal(str(row.get("cantidad", "0")))
            snap_val_map[row.get("ubicacion_id")] = Decimal(str(row.get("valor", "0")))

    actual_map = {}
    actual_val_map = {}
    for ex in Existencia.objects.select_related("producto").all():
        qty = ex.cantidad or Decimal("0.000")
        costo = ex.costo_unitario or ex.producto.costo_ultimo or Decimal("0.00")
        val = (qty * costo).quantize(Decimal("0.01"))
        actual_map[ex.ubicacion_id] = actual_map.get(ex.ubicacion_id, Decimal("0.000")) + qty
        actual_val_map[ex.ubicacion_id] = actual_val_map.get(ex.ubicacion_id, Decimal("0.00")) + val

    entradas_map = {}
    entradas_val_map = {}
    mermas_map = {}
    mermas_val_map = {}
    otros_map = {}
    otros_val_map = {}

    for mov in Movimiento.objects.filter(creado_en__range=(inicio_dt, fin_dt)).select_related("ubicacion", "producto"):
        uid = mov.ubicacion_id or (bodega_principal.id if bodega_principal else None)
        qty = mov.cantidad or Decimal("0.000")
        costo_u = mov.costo_unitario or mov.producto.costo_referencia or Decimal("0.00")
        val = mov.costo_total if mov.costo_total else (abs(qty) * costo_u).quantize(Decimal("0.01"))
        if mov.tipo == TipoMovimiento.INGRESO:
            entradas_map[uid] = entradas_map.get(uid, Decimal("0.000")) + abs(qty)
            entradas_val_map[uid] = entradas_val_map.get(uid, Decimal("0.00")) + val
        elif mov.tipo == TipoMovimiento.SALIDA_DANADO:
            mermas_map[uid] = mermas_map.get(uid, Decimal("0.000")) + abs(qty)
            mermas_val_map[uid] = mermas_val_map.get(uid, Decimal("0.00")) + val
        else:
            signed_val = val if qty >= 0 else -val
            otros_map[uid] = otros_map.get(uid, Decimal("0.000")) + qty
            otros_val_map[uid] = otros_val_map.get(uid, Decimal("0.00")) + signed_val

    ventas_map = {}
    ventas_val_map = {}
    fact_lineas = FacturaLinea.objects.filter(
        factura__fecha=dia,
        factura__estado=EstadoFactura.VIGENTE,
    ).select_related("factura", "existencia_pos")
    for fl in fact_lineas:
        if fl.existencia_pos_id and fl.existencia_pos.ubicacion_id:
            uid = fl.existencia_pos.ubicacion_id
        else:
            uid = ub_by_punto.get(fl.factura.punto_id) or (bodega_principal.id if bodega_principal else None)
        ventas_map[uid] = ventas_map.get(uid, Decimal("0.000")) + (fl.cantidad or Decimal("0.000"))
        ventas_val_map[uid] = ventas_val_map.get(uid, Decimal("0.00")) + (fl.costo_total or Decimal("0.00"))

    from facturacion.models import EstadoNota, NotaCreditoLinea

    for ncl in NotaCreditoLinea.objects.filter(
        nota__fecha=dia,
        nota__estado=EstadoNota.VIGENTE,
    ).select_related("factura_linea__factura", "factura_linea__existencia_pos"):
        fl = ncl.factura_linea
        if fl.existencia_pos_id and fl.existencia_pos.ubicacion_id:
            uid = fl.existencia_pos.ubicacion_id
        else:
            uid = ub_by_punto.get(fl.factura.punto_id) or (bodega_principal.id if bodega_principal else None)
        ventas_map[uid] = max(Decimal("0.000"), ventas_map.get(uid, Decimal("0.000")) - (ncl.cantidad or Decimal("0.000")))
        ventas_val_map[uid] = max(Decimal("0.00"), ventas_val_map.get(uid, Decimal("0.00")) - (ncl.costo_total or Decimal("0.00")))

    filas = []
    tot_inicio = Decimal("0.000")
    tot_inicio_val = Decimal("0.00")
    tot_entradas = Decimal("0.000")
    tot_entradas_val = Decimal("0.00")
    tot_ventas = Decimal("0.000")
    tot_ventas_val = Decimal("0.00")
    tot_mermas = Decimal("0.000")
    tot_mermas_val = Decimal("0.00")
    tot_otros = Decimal("0.000")
    tot_otros_val = Decimal("0.00")
    tot_cierre = Decimal("0.000")
    tot_cierre_val = Decimal("0.00")

    es_hoy = dia == timezone.localdate()

    for ub in ubicaciones:
        ent = entradas_map.get(ub.id, Decimal("0.000"))
        ent_val = entradas_val_map.get(ub.id, Decimal("0.00"))
        vta = ventas_map.get(ub.id, Decimal("0.000"))
        vta_val = ventas_val_map.get(ub.id, Decimal("0.00"))
        mer = mermas_map.get(ub.id, Decimal("0.000"))
        mer_val = mermas_val_map.get(ub.id, Decimal("0.00"))
        otr = otros_map.get(ub.id, Decimal("0.000"))
        otr_val = otros_val_map.get(ub.id, Decimal("0.00"))
        cierre = actual_map.get(ub.id, Decimal("0.000"))
        cierre_val = actual_val_map.get(ub.id, Decimal("0.00"))
        if ub.id in snap_map:
            inicio = snap_map[ub.id]
            inicio_val = snap_val_map.get(ub.id, Decimal("0.00"))
            if not es_hoy:
                cierre = inicio + ent - vta - mer + otr
                cierre_val = max(Decimal("0.00"), inicio_val + ent_val - vta_val - mer_val + otr_val)
        else:
            inicio = max(Decimal("0.000"), cierre - ent + vta + mer - otr)
            inicio_val = max(Decimal("0.00"), cierre_val - ent_val + vta_val + mer_val - otr_val)

        tot_inicio += inicio
        tot_inicio_val += inicio_val
        tot_entradas += ent
        tot_entradas_val += ent_val
        tot_ventas += vta
        tot_ventas_val += vta_val
        tot_mermas += mer
        tot_mermas_val += mer_val
        tot_otros += otr
        tot_otros_val += otr_val
        tot_cierre += cierre
        tot_cierre_val += cierre_val

        filas.append(
            {
                "ubicacion_id": ub.id,
                "codigo": ub.codigo,
                "nombre": ub.nombre,
                "tipo_label": ub.get_tipo_display(),
                "inicio_dia": f"{inicio:.3f}",
                "inicio_valor": f"{inicio_val:.2f}",
                "entradas_compras": f"{ent:.3f}",
                "entradas_valor": f"{ent_val:.2f}",
                "ventas": f"{vta:.3f}",
                "ventas_valor": f"{vta_val:.2f}",
                "mermas": f"{mer:.3f}",
                "mermas_valor": f"{mer_val:.2f}",
                "traslados_ajustes": f"{otr:.3f}",
                "traslados_ajustes_valor": f"{otr_val:.2f}",
                "cierre_dia": f"{cierre:.3f}",
                "cierre_valor": f"{cierre_val:.2f}",
            }
        )

    compras_dia = Compra.objects.filter(fecha=dia, estado=EstadoCompra.CONFIRMADA)
    monto_compras = compras_dia.aggregate(t=Sum("total"))["t"] or Decimal("0.00")

    return {
        "tiene_fotografia_apertura": snapshot is not None,
        "capturada_en": snapshot.capturada_en.isoformat() if snapshot else None,
        "global": {
            "inicio_dia": f"{tot_inicio:.3f}",
            "inicio_valor": f"{tot_inicio_val:.2f}",
            "entradas_compras": f"{tot_entradas:.3f}",
            "entradas_valor": f"{tot_entradas_val:.2f}",
            "ventas": f"{tot_ventas:.3f}",
            "ventas_valor": f"{tot_ventas_val:.2f}",
            "mermas": f"{tot_mermas:.3f}",
            "mermas_valor": f"{tot_mermas_val:.2f}",
            "traslados_ajustes": f"{tot_otros:.3f}",
            "traslados_ajustes_valor": f"{tot_otros_val:.2f}",
            "cierre_dia": f"{tot_cierre:.3f}",
            "cierre_valor": f"{tot_cierre_val:.2f}",
            "compras_count": compras_dia.count(),
            "compras_monto": f"{monto_compras:.2f}",
        },
        "por_ubicacion": filas,
    }


def _construir_bloque_finanzas(dia):
    inicio_dt, fin_dt = _rango_dia(dia)
    puntos = list(PuntoVenta.objects.all())

    facturas_dia = list(
        Factura.objects.filter(fecha=dia, estado=EstadoFactura.VIGENTE)
        .select_related("punto", "cliente")
        .prefetch_related("pagos")
    )
    pagos_dia = list(
        Pago.objects.filter(creado_en__range=(inicio_dt, fin_dt), factura__estado=EstadoFactura.VIGENTE)
        .select_related("factura__punto", "cuenta_bancaria")
    )
    turnos_dia = list(
        TurnoCaja.objects.filter(fecha_apertura__range=(inicio_dt, fin_dt))
        .select_related("punto", "usuario_apertura", "usuario_cierre")
        .prefetch_related("movimientos")
        .order_by("fecha_apertura")
    )
    # También incluir turnos que quedaron abiertos desde antes si es hoy
    if dia == timezone.localdate():
        ids_ya = {t.id for t in turnos_dia}
        abiertos_prev = (
            TurnoCaja.objects.filter(estado=EstadoTurnoCaja.ABIERTA)
            .exclude(id__in=ids_ya)
            .select_related("punto", "usuario_apertura", "usuario_cierre")
            .prefetch_related("movimientos")
        )
        turnos_dia.extend(abiertos_prev)

    cajas_por_punto = []
    tot_inicial = Decimal("0.00")
    tot_ventas_contado = Decimal("0.00")
    tot_ventas_credito = Decimal("0.00")
    tot_transferencias = Decimal("0.00")
    tot_cobros_cxc = Decimal("0.00")
    tot_egresos = Decimal("0.00")
    tot_esperado = Decimal("0.00")
    tot_contado = Decimal("0.00")
    tot_diferencia = Decimal("0.00")

    for punto in puntos:
        t_punto = [t for t in turnos_dia if t.punto_id == punto.id]
        f_punto = [f for f in facturas_dia if f.punto_id == punto.id]
        p_punto = [p for p in pagos_dia if p.factura.punto_id == punto.id]

        ef_inicial = sum((t.monto_inicial for t in t_punto), Decimal("0.00"))
        ventas_contado = sum(
            (f.total_documento for f in f_punto if f.condicion == "contado"),
            Decimal("0.00"),
        )
        ventas_credito = sum(
            (f.total_documento for f in f_punto if f.condicion == "credito"),
            Decimal("0.00"),
        )
        transferencias = sum(
            (p.monto for p in p_punto if p.forma == FormaPago.TRANSFERENCIA),
            Decimal("0.00"),
        )
        cobros_cxc = sum(
            (p.monto for p in p_punto if p.factura.fecha < dia),
            Decimal("0.00"),
        )
        egresos = Decimal("0.00")
        ing_ef_turnos = Decimal("0.00")
        for t in t_punto:
            for m in t.movimientos.all():
                if m.tipo == "egreso" and m.forma == FormaPago.EFECTIVO:
                    egresos += m.monto
                elif m.tipo in ("ingreso_venta", "abono_cxc") and m.forma == FormaPago.EFECTIVO:
                    ing_ef_turnos += m.monto

        # Si hubo cobros en efectivo en facturas pero sin turno abierto (ej. ruta), sumar para transparencia
        ultimo_turno = t_punto[-1] if t_punto else None
        ef_esperado = ef_inicial + ing_ef_turnos - egresos
        ef_contado = ultimo_turno.efectivo_contado if (ultimo_turno and ultimo_turno.efectivo_contado is not None) else None
        diferencia = (ef_contado - ef_esperado) if ef_contado is not None else Decimal("0.00")

        desglose_final = {}
        alertas = []
        estado_caja = "Sin apertura"
        if ultimo_turno:
            estado_caja = ultimo_turno.get_estado_display()
            desglose_final = normalizar_desglose(ultimo_turno.desglose_cierre or ultimo_turno.desglose_actual)
            alertas = alertas_sencillo_turno(ultimo_turno)

        tot_inicial += ef_inicial
        tot_ventas_contado += ventas_contado
        tot_ventas_credito += ventas_credito
        tot_transferencias += transferencias
        tot_cobros_cxc += cobros_cxc
        tot_egresos += egresos
        tot_esperado += ef_esperado
        if ef_contado is not None:
            tot_contado += ef_contado
            tot_diferencia += diferencia

        cajas_por_punto.append(
            {
                "punto_id": punto.id,
                "punto_nombre": punto.name,
                "turnos_count": len(t_punto),
                "estado": estado_caja,
                "efectivo_inicial": f"{ef_inicial:.2f}",
                "ventas_contado": f"{ventas_contado:.2f}",
                "ventas_credito": f"{ventas_credito:.2f}",
                "transferencias_recibidas": f"{transferencias:.2f}",
                "cobros_cxc": f"{cobros_cxc:.2f}",
                "egresos": f"{egresos:.2f}",
                "efectivo_esperado": f"{ef_esperado:.2f}",
                "efectivo_contado": f"{ef_contado:.2f}" if ef_contado is not None else None,
                "diferencia": f"{diferencia:.2f}",
                "desglose_final": desglose_final,
                "alertas_sencillo": alertas,
            }
        )

    from facturacion.caja_cxc_views import resumen_medios_y_cuentas_pagos

    ingresos_por_medio, ingresos_por_cuenta_bancaria = resumen_medios_y_cuentas_pagos(
        (p.forma, p.monto, p.banco, p.cuenta_bancaria) for p in pagos_dia
    )

    return {
        "denominaciones": list(DENOMINACIONES_BILLETES),
        "ingresos_por_medio": ingresos_por_medio,
        "ingresos_por_cuenta_bancaria": ingresos_por_cuenta_bancaria,
        "totales": {
            "efectivo_inicial": f"{tot_inicial:.2f}",
            "ventas_contado": f"{tot_ventas_contado:.2f}",
            "ventas_credito": f"{tot_ventas_credito:.2f}",
            "ventas_totales": f"{(tot_ventas_contado + tot_ventas_credito):.2f}",
            "transferencias_recibidas": f"{tot_transferencias:.2f}",
            "cobros_cxc": f"{tot_cobros_cxc:.2f}",
            "egresos": f"{tot_egresos:.2f}",
            "efectivo_esperado": f"{tot_esperado:.2f}",
            "efectivo_contado": f"{tot_contado:.2f}",
            "diferencia": f"{tot_diferencia:.2f}",
        },
        "por_punto": cajas_por_punto,
    }


def _construir_bloque_flota(dia):
    camiones_activos = Vehiculo.objects.filter(activo=True).count()
    cargas = list(
        Carga.objects.filter(fecha=dia)
        .select_related("vehiculo", "vehiculo__vendedor", "retorno", "liquidacion")
        .prefetch_related("lineas", "retorno__lineas", "despachos__lineas")
    )

    rutas_detalle = []
    tot_cargado = Decimal("0.000")
    tot_retornado = Decimal("0.000")
    tot_danado = Decimal("0.000")
    dif_pendientes = 0
    dif_aprobadas = 0

    for c in cargas:
        cant_cargada = sum((l.cantidad for l in c.lineas.all()), Decimal("0.000"))
        tot_cargado += cant_cargada

        ret_bueno = Decimal("0.000")
        ret_danado = Decimal("0.000")
        tiene_retorno = False
        try:
            retorno = c.retorno
            if retorno is not None:
                tiene_retorno = True
                for rl in retorno.lineas.all():
                    ret_bueno += rl.regresado or Decimal("0.000")
                    ret_danado += rl.danado or Decimal("0.000")
        except Carga.retorno.RelatedObjectDoesNotExist:
            pass

        tot_retornado += ret_bueno
        tot_danado += ret_danado

        liq_estado = "Sin liquidar"
        dif_monetaria = Decimal("0.00")
        tiene_dif_fisica = False
        try:
            liq = c.liquidacion
            if liq is not None:
                liq_estado = liq.get_estado_display()
                dif_monetaria = liq.diferencia_monetaria
                tiene_dif_fisica = liq.tiene_diferencia_fisica
                if liq.estado == "pendiente_aprobacion":
                    dif_pendientes += 1
                elif liq.estado == "aprobada":
                    dif_aprobadas += 1
        except Carga.liquidacion.RelatedObjectDoesNotExist:
            pass

        vendedor_nombre = _user_label(c.vehiculo.vendedor) if c.vehiculo.vendedor_id else "Sin asignar"
        ruta_raw = c.ruta_autorizada or c.vehiculo.ruta_predeterminada or ""
        ruta_labels = {"olanchito": "Olanchito", "valle_arriba": "Valle Arriba"}
        ruta_display = ruta_labels.get(ruta_raw, ruta_raw)
        rutas_detalle.append(
            {
                "carga_id": c.id,
                "vehiculo": c.vehiculo.nombre,
                "vendedor": vendedor_nombre,
                "ruta": ruta_display,
                "estado": c.get_estado_display(),
                "cantidad_cargada": f"{cant_cargada:.3f}",
                "tiene_retorno": tiene_retorno,
                "retornado_bueno": f"{ret_bueno:.3f}",
                "danado": f"{ret_danado:.3f}",
                "liquidacion_estado": liq_estado,
                "diferencia_monetaria": f"{dif_monetaria:.2f}",
                "tiene_diferencia_fisica": tiene_dif_fisica,
            }
        )

    return {
        "camiones_activos": camiones_activos,
        "rutas_realizadas": len(cargas),
        "cargas_despachadas_total": f"{tot_cargado:.3f}",
        "retornos_buen_estado": f"{tot_retornado:.3f}",
        "retornos_danado": f"{tot_danado:.3f}",
        "diferencias_pendientes": dif_pendientes,
        "diferencias_aprobadas": dif_aprobadas,
        "rutas": rutas_detalle,
    }


def _construir_bitacora_dia(dia):
    inicio_dt, fin_dt = _rango_dia(dia)
    eventos = []

    def _add(ts, modulo, accion, usuario, ubicacion, referencia, detalle, monto=None):
        local_ts = timezone.localtime(ts) if timezone.is_aware(ts) else ts
        eventos.append(
            {
                "timestamp": local_ts.isoformat(),
                "hora": local_ts.strftime("%H:%M"),
                "modulo": modulo,
                "accion": accion,
                "usuario": usuario,
                "ubicacion": ubicacion,
                "referencia": referencia,
                "detalle": detalle,
                "monto": f"{monto:.2f}" if monto is not None else None,
            }
        )

    for cmp in Compra.objects.filter(creado_en__range=(inicio_dt, fin_dt)).select_related("proveedor", "ubicacion_destino", "creado_por"):
        _add(
            cmp.creado_en,
            "Compras",
            f"Compra ({cmp.get_estado_display()})",
            _user_label(cmp.creado_por),
            cmp.ubicacion_destino.nombre,
            cmp.codigo,
            f"Proveedor: {cmp.proveedor.nombre} · Factura {cmp.numero_factura}",
            cmp.total,
        )

    for mov in Movimiento.objects.filter(creado_en__range=(inicio_dt, fin_dt)).select_related("ubicacion", "producto", "creado_por"):
        _add(
            mov.creado_en,
            "Inventario",
            mov.get_tipo_display(),
            _user_label(mov.creado_por),
            mov.ubicacion.nombre if mov.ubicacion_id else "Bodega Principal",
            mov.producto.codigo or f"PROD-{mov.producto_id}",
            f"{mov.producto.nombre} ({mov.cantidad}) {('· ' + mov.nota) if mov.nota else ''}".strip(),
            None,
        )

    for fac in Factura.objects.filter(creado_en__range=(inicio_dt, fin_dt)).select_related("punto", "cliente", "creado_por"):
        num = f"{fac.serie}-{fac.numero}" if fac.numero else fac.codigo
        _add(
            fac.creado_en,
            "Facturación",
            f"Factura {fac.get_condicion_display()} ({fac.get_estado_display()})",
            _user_label(fac.creado_por),
            fac.punto.name,
            num,
            f"Cliente: {fac.cliente.nombre} · Pago: {fac.forma_pago}",
            fac.total_documento,
        )

    for pago in Pago.objects.filter(creado_en__range=(inicio_dt, fin_dt)).select_related("factura__punto", "factura__cliente", "creado_por"):
        if pago.factura.fecha < dia:
            _add(
                pago.creado_en,
                "CxC / Cobros",
                f"Abono ({pago.get_forma_display()})",
                _user_label(pago.creado_por),
                pago.factura.punto.name,
                pago.factura.codigo,
                f"Abono de {pago.factura.cliente.nombre}",
                pago.monto,
            )

    for turno in TurnoCaja.objects.filter(fecha_apertura__range=(inicio_dt, fin_dt)).select_related("punto", "usuario_apertura", "usuario_cierre"):
        _add(
            turno.fecha_apertura,
            "Caja",
            "Apertura de caja",
            _user_label(turno.usuario_apertura),
            turno.punto.name,
            f"CAJA-{turno.id}",
            f"Fondo inicial en efectivo",
            turno.monto_inicial,
        )
        if turno.fecha_cierre and inicio_dt <= turno.fecha_cierre <= fin_dt:
            _add(
                turno.fecha_cierre,
                "Caja",
                "Cierre de caja",
                _user_label(turno.usuario_cierre),
                turno.punto.name,
                f"CAJA-{turno.id}",
                f"Arqueo contado vs esperado (Dif: L {turno.diferencia_efectivo:.2f})",
                turno.efectivo_contado,
            )

    for mc in MovimientoCaja.objects.filter(creado_en__range=(inicio_dt, fin_dt), tipo="egreso").select_related("turno__punto", "creado_por"):
        _add(
            mc.creado_en,
            "Caja",
            "Egreso de efectivo",
            _user_label(mc.creado_por),
            mc.turno.punto.name,
            f"CAJA-{mc.turno_id}",
            mc.nota or "Egreso registrado",
            mc.monto,
        )

    for liq in LiquidacionRuta.objects.filter(creado_en__range=(inicio_dt, fin_dt)).select_related("carga__vehiculo", "creado_por"):
        _add(
            liq.creado_en,
            "Flota y Rutas",
            f"Liquidación ({liq.get_estado_display()})",
            _user_label(liq.creado_por),
            liq.carga.vehiculo.nombre,
            f"CARGA-{liq.carga_id}",
            f"Efectivo entregado: L {liq.efectivo_entregado:.2f} · Dif: L {liq.diferencia_monetaria:.2f}",
            liq.efectivo_entregado,
        )

    # Eventos contables adicionales (ajustes / anulaciones / cierres de período)
    for bit in BitacoraContable.objects.filter(
        fecha_hora__range=(inicio_dt, fin_dt),
        accion__in=("factura_anulada", "periodo_cerrado", "periodo_reabierto", "ajuste_aprobado"),
    ).select_related("usuario"):
        _add(
            bit.fecha_hora,
            "Contabilidad",
            bit.accion.replace("_", " ").capitalize(),
            _user_label(bit.usuario),
            bit.modulo.capitalize(),
            bit.referencia,
            bit.detalle,
            None,
        )

    eventos.sort(key=lambda e: e["timestamp"])
    return eventos


def alertas_sar_cai():
    today = timezone.localdate()
    alertas = []
    for rango in RangoFiscal.objects.filter(activo=True).select_related("punto").order_by("punto__name", "id"):
        restantes = max((rango.hasta - rango.siguiente) + 1, 0)
        dias_restantes = (rango.fecha_limite - today).days
        punto_nombre = rango.punto.name if rango.punto_id else "PDV"
        if restantes <= 0:
            alertas.append(
                {
                    "rango_id": rango.id,
                    "punto": punto_nombre,
                    "cai": rango.cai,
                    "tipo": "agotado",
                    "severidad": "critica",
                    "restantes": 0,
                    "dias_restantes": dias_restantes,
                    "mensaje": f"El CAI de {punto_nombre} ({rango.cai}) se agotó.",
                }
            )
        elif restantes < 50:
            alertas.append(
                {
                    "rango_id": rango.id,
                    "punto": punto_nombre,
                    "cai": rango.cai,
                    "tipo": "correlativos_bajos",
                    "severidad": "advertencia",
                    "restantes": restantes,
                    "dias_restantes": dias_restantes,
                    "mensaje": f"Quedan {restantes} correlativos disponibles en el CAI de {punto_nombre}.",
                }
            )
        if dias_restantes < 0:
            alertas.append(
                {
                    "rango_id": rango.id,
                    "punto": punto_nombre,
                    "cai": rango.cai,
                    "tipo": "vencido",
                    "severidad": "critica",
                    "restantes": restantes,
                    "dias_restantes": dias_restantes,
                    "mensaje": f"El CAI de {punto_nombre} ({rango.cai}) venció el {rango.fecha_limite:%Y-%m-%d}.",
                }
            )
        elif dias_restantes < 7:
            alertas.append(
                {
                    "rango_id": rango.id,
                    "punto": punto_nombre,
                    "cai": rango.cai,
                    "tipo": "proximo_a_vencer",
                    "severidad": "advertencia",
                    "restantes": restantes,
                    "dias_restantes": dias_restantes,
                    "mensaje": f"El CAI de {punto_nombre} vence en {dias_restantes} día(s) ({rango.fecha_limite:%Y-%m-%d}).",
                }
            )
    return alertas


def _construir_checklist_cierre(dia):
    cajas_abiertas = [
        {
            "id": t.id,
            "punto": t.punto.name,
            "usuario": _user_label(t.usuario_apertura),
            "fecha_apertura": t.fecha_apertura.isoformat(),
        }
        for t in TurnoCaja.objects.filter(estado=EstadoTurnoCaja.ABIERTA)
        .select_related("punto", "usuario_apertura")
        .order_by("fecha_apertura", "id")
    ]
    rutas_sin_liquidar = [
        {
            "id": c.id,
            "vehiculo": c.vehiculo.nombre,
            "fecha": c.fecha.isoformat(),
            "estado": c.estado,
            "estado_label": c.get_estado_display(),
        }
        for c in Carga.objects.exclude(
            estado__in=[
                EstadoCarga.CERRADA,
                EstadoCarga.CANCELADA,
                EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
            ]
        )
        .select_related("vehiculo")
        .order_by("fecha", "id")
    ]
    recepciones_pendientes = [
        {
            "id": comp.id,
            "codigo": comp.codigo,
            "proveedor": comp.proveedor.nombre,
            "numero_factura": comp.numero_factura,
        }
        for comp in Compra.objects.filter(estado=EstadoCompra.PENDIENTE_BODEGA)
        .select_related("proveedor")
        .order_by("fecha", "id")
    ]
    mermas_sin_aprobar = [
        {
            "id": sol.id,
            "producto": sol.existencia.producto.nombre,
            "diferencia": f"{sol.diferencia:.3f}",
            "motivo": sol.motivo,
        }
        for sol in SolicitudAjusteInventario.objects.filter(estado="pendiente_aprobacion")
        .select_related("existencia__producto")
        .order_by("creado_en", "id")
    ]
    alertas = []
    if cajas_abiertas:
        alertas.append(f"Hay {len(cajas_abiertas)} caja(s) abierta(s) sin arquear.")
    if rutas_sin_liquidar:
        alertas.append(f"Hay {len(rutas_sin_liquidar)} ruta(s)/carga(s) sin liquidar.")
    if recepciones_pendientes:
        alertas.append(f"Hay {len(recepciones_pendientes)} recepción(es) física(s) pendiente(s) en bodega.")
    if mermas_sin_aprobar:
        alertas.append(f"Hay {len(mermas_sin_aprobar)} merma(s)/ajuste(s) sin aprobar.")

    sar_alertas = alertas_sar_cai()
    for a in sar_alertas:
        alertas.append(a["mensaje"])

    return {
        "cajas_abiertas": cajas_abiertas,
        "rutas_sin_liquidar": rutas_sin_liquidar,
        "recepciones_pendientes": recepciones_pendientes,
        "mermas_sin_aprobar": mermas_sin_aprobar,
        "alertas": alertas,
        "alertas_sar": sar_alertas,
        "puede_cerrar": len(cajas_abiertas) == 0,
    }


def _construir_bloque_auditoria_descuentos(dia):
    from decimal import ROUND_HALF_UP

    facturas = (
        Factura.objects.filter(fecha=dia, estado=EstadoFactura.VIGENTE)
        .select_related("creado_por", "cliente__vendedor")
        .prefetch_related("lineas")
    )

    por_vendedor = {}
    tot_facturas = 0
    tot_venta_lista = Decimal("0.00")
    tot_venta_real = Decimal("0.00")
    tot_desc_especial = Decimal("0.00")
    tot_desc_manual = Decimal("0.00")
    tot_desc_total = Decimal("0.00")
    tot_lineas_especial = 0
    tot_lineas_manual = 0

    for f in facturas:
        vendedor_obj = f.creado_por or (f.cliente.vendedor if f.cliente_id else None)
        vid = vendedor_obj.id if vendedor_obj else 0
        vname = _user_label(vendedor_obj) if vendedor_obj else "Sin vendedor"
        if vid not in por_vendedor:
            por_vendedor[vid] = {
                "vendedor_id": vid,
                "vendedor": vname,
                "facturas_count": 0,
                "venta_precio_lista": Decimal("0.00"),
                "venta_real": Decimal("0.00"),
                "descuento_especial": Decimal("0.00"),
                "descuento_manual": Decimal("0.00"),
                "descuento_total": Decimal("0.00"),
                "lineas_especial": 0,
                "lineas_manual": 0,
            }
        entry = por_vendedor[vid]
        entry["facturas_count"] += 1
        tot_facturas += 1

        for line in f.lineas.all():
            p_lista = line.precio_lista if (line.precio_lista and line.precio_lista > 0) else line.precio
            p_aplicado = line.precio_aplicado if (line.precio_aplicado and line.precio_aplicado > 0) else line.precio
            qty = line.cantidad or Decimal("0.000")
            venta_lista_l = (p_lista * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            venta_real_l = (p_aplicado * qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            desc_l = line.descuento_total if (line.descuento_total and line.descuento_total > 0) else max(Decimal("0.00"), venta_lista_l - venta_real_l)

            entry["venta_precio_lista"] += venta_lista_l
            entry["venta_real"] += venta_real_l
            entry["descuento_total"] += desc_l
            tot_venta_lista += venta_lista_l
            tot_venta_real += venta_real_l
            tot_desc_total += desc_l

            if line.uso_precio_especial or line.tipo_precio == "especial_cliente":
                entry["descuento_especial"] += desc_l
                entry["lineas_especial"] += 1
                tot_desc_especial += desc_l
                tot_lineas_especial += 1
            elif line.uso_descuento_manual or line.tipo_precio == "descuento_manual" or desc_l > 0:
                entry["descuento_manual"] += desc_l
                entry["lineas_manual"] += 1
                tot_desc_manual += desc_l
                tot_lineas_manual += 1

    def _pct(desc, lista):
        if lista <= 0 or desc <= 0:
            return "0.00"
        return f"{((desc / lista) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"

    filas = []
    for entry in sorted(por_vendedor.values(), key=lambda x: (-x["descuento_total"], x["vendedor"].lower())):
        filas.append(
            {
                "vendedor_id": entry["vendedor_id"],
                "vendedor": entry["vendedor"],
                "facturas_count": entry["facturas_count"],
                "venta_precio_lista": f"{entry['venta_precio_lista']:.2f}",
                "venta_real": f"{entry['venta_real']:.2f}",
                "descuento_especial": f"{entry['descuento_especial']:.2f}",
                "descuento_manual": f"{entry['descuento_manual']:.2f}",
                "descuento_total": f"{entry['descuento_total']:.2f}",
                "margen_descuento_pct": _pct(entry["descuento_total"], entry["venta_precio_lista"]),
                "lineas_especial": entry["lineas_especial"],
                "lineas_manual": entry["lineas_manual"],
            }
        )

    return {
        "totales": {
            "facturas_count": tot_facturas,
            "venta_precio_lista": f"{tot_venta_lista:.2f}",
            "venta_real": f"{tot_venta_real:.2f}",
            "descuento_especial": f"{tot_desc_especial:.2f}",
            "descuento_manual": f"{tot_desc_manual:.2f}",
            "descuento_total": f"{tot_desc_total:.2f}",
            "margen_descuento_pct": _pct(tot_desc_total, tot_venta_lista),
            "lineas_especial": tot_lineas_especial,
            "lineas_manual": tot_lineas_manual,
        },
        "por_vendedor": filas,
    }


class CierreResumenDiaView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_cierre_diario(request.user):
            raise PermissionDenied("Solo Gerencia, Contabilidad o Chequeo tienen acceso al Panel de Cierre Diario.")
        from .cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(request.user)
        dia = _parse_fecha(request.query_params.get("fecha"))
        snapshot = InstantaneaAperturaDiaria.objects.filter(fecha=dia).first()
        if snapshot is None and dia == timezone.localdate():
            snapshot = asegurar_fotografia_apertura(dia, request.user)
        checklist = _construir_checklist_cierre(dia)
        cierre_obj = CierreDiario.objects.filter(fecha=dia).first()

        return Response(
            {
                "fecha": dia.isoformat(),
                "cierre_diario": (
                    {
                        "id": cierre_obj.id,
                        "estado": cierre_obj.estado,
                        "estado_label": cierre_obj.get_estado_display(),
                        "cierre_automatico": cierre_obj.cierre_automatico,
                        "requiere_revision": cierre_obj.requiere_revision,
                        "motivo_revision": cierre_obj.motivo_revision,
                    }
                    if cierre_obj
                    else None
                ),
                "inventario": _construir_bloque_inventario(dia, snapshot),
                "finanzas_cajas": _construir_bloque_finanzas(dia),
                "flota_rutas": _construir_bloque_flota(dia),
                "auditoria_descuentos": _construir_bloque_auditoria_descuentos(dia),
                "bitacora": _construir_bitacora_dia(dia),
                "checklist": checklist,
                "alertas_sar": checklist["alertas_sar"],
            }
        )

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia y Contabilidad tienen acceso al Panel de Cierre Diario.")
        dia = _parse_fecha(request.data.get("fecha"))
        checklist = _construir_checklist_cierre(dia)

        if checklist["cajas_abiertas"]:
            forzar = bool(request.data.get("forzar_cierre_gerencia"))
            if not forzar:
                return Response(
                    {
                        "detail": "No se puede cerrar el día mientras existan cajas abiertas.",
                        "checklist": checklist,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            role_code = getattr(getattr(request.user, "role", None), "code", "")
            if not (request.user.is_superuser or role_code in ("admin", "gerencia")):
                raise PermissionDenied("Solo Gerencia puede forzar el cierre del día con cajas abiertas.")
            motivo = str(request.data.get("motivo") or "").strip()
            if not motivo:
                raise ValidationError(
                    {"motivo": "Debes indicar un motivo obligatorio para forzar el cierre de gerencia."}
                )
            registrar_auditoria(
                usuario=request.user,
                modulo="CONTABILIDAD",
                accion="CIERRE_DIA_FORZADO",
                detalle=(
                    f"Cierre del día {dia:%Y-%m-%d} forzado por Gerencia con "
                    f"{len(checklist['cajas_abiertas'])} caja(s) abierta(s). Motivo: {motivo}"
                ),
                referencia=f"CIERRE-{dia:%Y-%m-%d}",
                origen="WEB",
            )
        else:
            registrar_auditoria(
                usuario=request.user,
                modulo="CONTABILIDAD",
                accion="CIERRE_DIA",
                detalle=f"Cierre del día {dia:%Y-%m-%d} ejecutado.",
                referencia=f"CIERRE-{dia:%Y-%m-%d}",
                origen="WEB",
            )

        facturas_dia = Factura.objects.filter(fecha=dia, estado=EstadoFactura.VIGENTE)
        tot = facturas_dia.aggregate(
            total=Sum("total_documento"),
            exenta=Sum("exenta"),
            gravada=Sum("gravada_15"),
            impuesto=Sum("isv_15"),
        )
        from .resumen_gerencia import calcular_metricas_ganancia_dia

        metricas = calcular_metricas_ganancia_dia(dia)
        CierreDiario.objects.update_or_create(
            fecha=dia,
            defaults={
                "concepto": f"Cierre Diario {dia:%Y-%m-%d}",
                "venta_libre": tot["exenta"] or Decimal("0.00"),
                "venta_gravada": tot["gravada"] or Decimal("0.00"),
                "impuesto": tot["impuesto"] or Decimal("0.00"),
                "total": tot["total"] or Decimal("0.00"),
                "estado": EstadoCierreDiario.MANUAL,
                "cierre_automatico": False,
                "requiere_revision": bool(checklist["cajas_abiertas"] or checklist["rutas_sin_liquidar"]),
                "motivo_revision": "; ".join(checklist["alertas"])[:240],
                **metricas,
            },
        )
        return Response(
            {
                "fecha": dia.isoformat(),
                "detail": f"Cierre del día {dia:%Y-%m-%d} registrado correctamente.",
                "checklist": checklist,
            },
            status=status.HTTP_200_OK,
        )


class CapturarAperturaDiaView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia y Contabilidad pueden capturar la fotografía de apertura.")
        dia = _parse_fecha(request.data.get("fecha"))
        snapshot = asegurar_fotografia_apertura(dia, request.user, forzar=True)
        return Response(
            {
                "fecha": snapshot.fecha.isoformat(),
                "capturada_en": snapshot.capturada_en.isoformat(),
                "detail": f"Fotografía de apertura del día {snapshot.fecha.isoformat()} registrada correctamente.",
            }
        )
