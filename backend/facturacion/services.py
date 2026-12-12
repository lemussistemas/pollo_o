from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from distribucion.models import CargaLinea, DespachoLinea, Retorno
from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto

from .billetes import aplicar_movimiento_desglose, normalizar_desglose, tiene_desglose
from .models import (
    CanalFactura,
    CondicionDocumento,
    EstadoFactura,
    EstadoNota,
    EstadoTurnoCaja,
    Factura,
    FacturaLinea,
    FormaDocumento,
    FormaPago,
    MovimientoCaja,
    NotaCredito,
    NotaCreditoLinea,
    Pago,
    RangoFiscal,
    TipoFiscal,
    TurnoCaja,
)


class FacturaError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)


def dinero(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def cantidad_de(value):
    return Decimal(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def saldos_de(cliente, bloquear=False):
    queryset = Factura.objects.filter(cliente=cliente, estado=EstadoFactura.VIGENTE)
    if bloquear:
        queryset = queryset.select_for_update()
    total = Decimal("0.00")
    for factura in queryset.prefetch_related("lineas", "pagos", "notas"):
        total += factura.saldo()
    return total


def _acreditado(filtro):
    usado = NotaCreditoLinea.objects.filter(
        nota__estado=EstadoNota.VIGENTE,
        factura_linea__factura__estado=EstadoFactura.VIGENTE,
        **filtro,
    ).aggregate(total=Sum("cantidad"))["total"]
    return usado or Decimal("0")


def _facturado(linea):
    usado = FacturaLinea.objects.filter(
        despacho_linea=linea,
        factura__estado=EstadoFactura.VIGENTE,
    ).aggregate(total=Sum("cantidad"))["total"]
    return (usado or Decimal("0")) - _acreditado({"factura_linea__despacho_linea": linea})


def vendido_en_ruta(linea):
    usado = FacturaLinea.objects.filter(
        carga_linea=linea,
        factura__estado=EstadoFactura.VIGENTE,
    ).aggregate(total=Sum("cantidad"))["total"]
    return (usado or Decimal("0")) - _acreditado({"factura_linea__carga_linea": linea})


def en_camion(linea):
    despachado = linea.repartos.aggregate(total=Sum("cantidad"))["total"] or Decimal("0")
    vendido = vendido_en_ruta(linea)
    return despachado, vendido, linea.cantidad - despachado - vendido


def _preparar_pagos(cliente, total, pagos):
    pagado = Decimal("0.00")
    limpios = []
    formas_validas = (FormaPago.EFECTIVO, FormaPago.TRANSFERENCIA, FormaPago.VOUCHER, FormaPago.DEPOSITO)
    for pago in pagos:
        if pago["forma"] not in formas_validas:
            raise FacturaError("Forma de pago inválida.")
        monto = dinero(pago["monto"])
        if monto <= 0:
            raise FacturaError("El pago tiene que ser mayor que cero.")
        pagado += monto
        banco = (pago.get("banco") or "").strip()[:40]
        referencia = (pago.get("referencia") or "").strip()[:80]
        limpios.append((pago["forma"], monto, banco, referencia))
    if pagado > total:
        raise FacturaError("El pago pasa el total de la factura.")
    saldo = total - pagado
    if saldo > 0:
        if (cliente.rtn or "").strip() == "00000000000000" or (cliente.nombre or "").strip().upper() == "CONSUMIDOR FINAL":
            raise FacturaError("Consumidor Final solo permite ventas de contado.")
        if cliente.punto.code == "ruta_foranea":
            raise FacturaError("Ruta foránea solo permite ventas de contado.")
        limite = cliente.limite_credito or Decimal("0.00")
        if not cliente.credito_habilitado or limite <= 0:
            raise FacturaError("Este cliente no tiene crédito para el saldo.")
        if saldos_de(cliente, bloquear=True) + saldo > limite:
            raise FacturaError("Ese saldo pasa el límite de crédito.")
    return limpios


def _snapshot_linea(producto, cantidad, item):
    unidad_medida = "LB" if producto.unidad == "libra" else "UN"
    raw_unidades = item.get("unidades")
    raw_libras = item.get("libras")
    if producto.unidad == "libra":
        libras = cantidad
        unidades = cantidad_de(raw_unidades) if raw_unidades not in (None, "") else Decimal("0.000")
    else:
        unidades = cantidad
        libras = cantidad_de(raw_libras) if raw_libras not in (None, "") else Decimal("0.000")
    if unidades < 0 or libras < 0:
        raise FacturaError("Las unidades y las libras no pueden ser negativas.")
    return {
        "codigo_articulo": producto.codigo or "",
        "descripcion": producto.nombre,
        "categoria_nombre": producto.categoria.nombre if producto.categoria_id else "",
        "unidad_medida": unidad_medida,
        "unidades": unidades,
        "libras": libras,
    }


SAR_SERIE_RE = re.compile(r"^\d{3}-\d{3}-\d{2}$")
SAR_SERIE_LOOSE_RE = re.compile(r"^(\d{3})-(\d{3})-(\d{2})\d+$")


def normalizar_serie_sar(serie, *, strict=True):
    limpia = (serie or "").strip()
    if SAR_SERIE_RE.match(limpia):
        return limpia
    if not strict:
        match = SAR_SERIE_LOOSE_RE.match(limpia)
        if match:
            return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    raise FacturaError(
        "La serie fiscal SAR debe respetar el formato XXX-XXX-XX (ej. 000-001-01) para generar XXX-XXX-XX-00000000."
    )


def asignar_rango(factura, exigir_rango=True):
    rango = RangoFiscal.objects.select_for_update().filter(punto=factura.punto, activo=True).first()
    if rango is None:
        if exigir_rango:
            raise FacturaError(
                "No existe un rango fiscal CAI activo configurado para este punto de venta. "
                "Configura el CAI de Depósito Olanchito o emite como comprobante interno sin CAI."
            )
        return
    if not (rango.cai or "").strip() or not (rango.serie or "").strip():
        raise FacturaError("El rango fiscal activo no tiene CAI o serie válidos configurados.")
    serie_sar = normalizar_serie_sar(rango.serie, strict=False)
    if serie_sar != rango.serie:
        rango.serie = serie_sar
        rango.save(update_fields=["serie"])
    if factura.fecha > rango.fecha_limite:
        raise FacturaError("El CAI de este punto ya venció.")
    if rango.siguiente > rango.hasta:
        raise FacturaError("El rango fiscal de este punto se agotó.")
    factura.lleva_cai = True
    factura.es_documento_fiscal = True
    factura.tipo_fiscal = rango.tipo
    factura.serie = serie_sar
    factura.numero = f"{rango.siguiente:08d}"
    factura.cai = rango.cai
    factura.fecha_limite = rango.fecha_limite
    rango.siguiente += 1
    rango.save(update_fields=["siguiente"])
    factura.save(
        update_fields=[
            "lleva_cai",
            "es_documento_fiscal",
            "tipo_fiscal",
            "serie",
            "numero",
            "cai",
            "fecha_limite",
        ]
    )


def _calcular_impuesto_linea(producto, cantidad, precio, descuento=Decimal("0.00")):
    base = dinero(cantidad * precio) - dinero(descuento)
    if base < 0:
        base = Decimal("0.00")
    tasa = producto.tasa_impuesto
    impuesto = dinero(base * tasa / Decimal("100"))
    importe = base + impuesto
    return tasa, base, impuesto, importe


def _registrar_en_caja_abierta(factura, pagos_creados, tipo_mov, usuario, desglose_entrada=None, desglose_salida=None):
    turno = TurnoCaja.objects.select_for_update().filter(punto=factura.punto, estado=EstadoTurnoCaja.ABIERTA).first()
    if turno is None:
        return
    ent_norm = normalizar_desglose(desglose_entrada) if tiene_desglose(desglose_entrada) else {}
    sal_norm = normalizar_desglose(desglose_salida) if tiene_desglose(desglose_salida) else {}
    desglose_aplicado = False
    for pago in pagos_creados:
        es_efectivo = pago.forma == FormaPago.EFECTIVO
        ent_pago = ent_norm if (es_efectivo and not desglose_aplicado) else {}
        sal_pago = sal_norm if (es_efectivo and not desglose_aplicado) else {}
        if es_efectivo and (ent_pago or sal_pago):
            turno.desglose_actual = aplicar_movimiento_desglose(
                turno.desglose_actual,
                entrada=ent_pago or None,
                salida=sal_pago or None,
            )
            turno.save(update_fields=["desglose_actual"])
            desglose_aplicado = True
        MovimientoCaja.objects.create(
            turno=turno,
            tipo=tipo_mov,
            forma=pago.forma,
            monto=pago.monto,
            desglose_entrada=ent_pago,
            desglose_salida=sal_pago,
            factura=factura,
            referencia=pago.referencia or "",
            nota=f"{factura.codigo} · {factura.cliente.nombre}",
            creado_por=usuario,
        )


def cerrar_documento(factura):
    factura = Factura.objects.select_related("cliente").prefetch_related("lineas", "pagos", "notas").get(pk=factura.pk)
    exenta = Decimal("0.00")
    gravada_15 = Decimal("0.00")
    isv_15 = Decimal("0.00")
    gravada_18 = Decimal("0.00")
    isv_18 = Decimal("0.00")
    descuento_total = Decimal("0.00")

    for linea in factura.lineas.all():
        tasa = Decimal(linea.tasa_impuesto or 0)
        base = linea.base_imponible if (linea.base_imponible or linea.impuesto_monto) else linea.importe
        imp = linea.impuesto_monto or Decimal("0.00")
        descuento_total += linea.descuento or Decimal("0.00")
        if tasa == Decimal("15.00"):
            gravada_15 += base
            isv_15 += imp
        elif tasa == Decimal("18.00"):
            gravada_18 += base
            isv_18 += imp
        else:
            exenta += base

    bruto = factura.total_bruto()
    neto = factura.total()
    pagado = factura.pagado()
    formas = {pago.forma for pago in factura.pagos.all()}
    if not formas:
        forma = FormaDocumento.CREDITO
    elif len(formas) == 1:
        forma = formas.pop()
    else:
        forma = FormaDocumento.MIXTO

    es_credito = pagado < neto
    factura.rtn = factura.cliente.rtn or ""
    factura.exenta = dinero(exenta)
    factura.descuento = dinero(descuento_total)
    factura.gravada_15 = dinero(gravada_15)
    factura.isv_15 = dinero(isv_15)
    factura.gravada_18 = dinero(gravada_18)
    factura.isv_18 = dinero(isv_18)
    factura.total_documento = dinero(bruto)
    factura.condicion = CondicionDocumento.CREDITO if es_credito else CondicionDocumento.CONTADO
    factura.forma_pago = forma
    if es_credito and not factura.fecha_vencimiento:
        dias = getattr(factura.cliente, "dias_credito", 15) or 15
        factura.fecha_vencimiento = factura.fecha + timedelta(days=dias)
    factura.save(
        update_fields=[
            "rtn",
            "exenta",
            "descuento",
            "gravada_15",
            "isv_15",
            "gravada_18",
            "isv_18",
            "total_documento",
            "condicion",
            "forma_pago",
            "fecha_vencimiento",
        ]
    )
    return factura


@transaction.atomic
def abrir_rango(punto, tipo, serie, cai, fecha_limite, desde, hasta):
    serie = (serie or "").strip()
    cai = (cai or "").strip()
    if tipo not in (TipoFiscal.FACTURA, TipoFiscal.TALONARIO):
        raise FacturaError("El tipo es factura o talonario.")
    if not serie or not cai:
        raise FacturaError("La serie y el CAI son obligatorios.")
    serie = normalizar_serie_sar(serie, strict=True)
    try:
        desde = int(desde)
        hasta = int(hasta)
    except (TypeError, ValueError) as exc:
        raise FacturaError("Indica el rango de numeración.") from exc
    if desde < 1 or hasta < desde:
        raise FacturaError("El rango de numeración no es válido.")
    RangoFiscal.objects.filter(punto=punto, activo=True).update(activo=False)
    return RangoFiscal.objects.create(
        punto=punto,
        tipo=tipo,
        serie=serie,
        cai=cai,
        fecha_limite=fecha_limite,
        desde=desde,
        hasta=hasta,
        siguiente=desde,
        activo=True,
    )


def facturar(
    punto,
    cliente,
    fecha,
    lineas,
    pagos,
    usuario,
    nota="",
    lleva_cai=False,
    desglose_entrada=None,
    desglose_salida=None,
):
    try:
        verificar_periodo_abierto(fecha, usuario, "facturacion", punto.name, "emitir_factura")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
    return _facturar_atomic(
        punto,
        cliente,
        fecha,
        lineas,
        pagos,
        usuario,
        nota,
        lleva_cai=bool(lleva_cai),
        desglose_entrada=desglose_entrada,
        desglose_salida=desglose_salida,
    )


@transaction.atomic
def _facturar_atomic(
    punto,
    cliente,
    fecha,
    lineas,
    pagos,
    usuario,
    nota="",
    lleva_cai=False,
    desglose_entrada=None,
    desglose_salida=None,
):
    cliente_bloqueado = cliente.__class__.objects.select_for_update().get(pk=cliente.pk)
    if not cliente_bloqueado.activo:
        raise FacturaError("Ese cliente no está activo.")
    if not lineas:
        raise FacturaError("La factura necesita al menos un producto.")

    ids_desp = [item["despacho_linea_id"] for item in lineas if item.get("despacho_linea_id")]
    ids_pos = [item["existencia_id"] for item in lineas if item.get("existencia_id")]
    if len(ids_desp) != len(set(ids_desp)) or len(ids_pos) != len(set(ids_pos)):
        raise FacturaError("Hay una línea repetida.")
    if len(ids_desp) + len(ids_pos) != len(lineas):
        raise FacturaError("Cada línea debe indicar un despacho o una existencia del punto.")

    rows = {
        row.id: row
        for row in DespachoLinea.objects.select_for_update()
        .select_related("despacho", "linea__producto__categoria")
        .filter(pk__in=ids_desp)
        .order_by("id")
    }
    if set(rows) != set(ids_desp):
        raise FacturaError("Esa línea no está despachada a este punto.")

    from bodega.models import Existencia

    pos_rows = {
        ex.id: ex
        for ex in Existencia.objects.select_for_update()
        .select_related("ubicacion", "producto__categoria")
        .filter(pk__in=ids_pos, ubicacion__punto_venta=punto)
        .order_by("id")
    }
    if set(pos_rows) != set(ids_pos):
        raise FacturaError("Esa existencia no pertenece a este punto de venta.")

    preparadas = []
    total = Decimal("0.00")
    for item in lineas:
        cantidad = cantidad_de(item["cantidad"])
        if cantidad <= 0:
            raise FacturaError("La cantidad tiene que ser mayor que cero.")
        if item.get("despacho_linea_id"):
            row = rows[item["despacho_linea_id"]]
            if row.despacho.punto_id != punto.id:
                raise FacturaError("Esa línea no está despachada a este punto.")
            pendiente = row.cantidad - _facturado(row)
            if cantidad > pendiente:
                raise FacturaError("Esa cantidad ya no está pendiente de facturar.")
            producto = row.linea.producto
            ex_pos = None
        else:
            ex_pos = pos_rows[item["existencia_id"]]
            if cantidad > ex_pos.cantidad:
                raise FacturaError(
                    f"Stock insuficiente en {punto.name} para {ex_pos.producto.nombre} "
                    f"(disponible: {ex_pos.cantidad})."
                )
            ex_pos.cantidad -= cantidad
            ex_pos.save(update_fields=["cantidad"])
            producto = ex_pos.producto
            row = None

        precio = producto.precio_para(cliente_bloqueado)
        if precio <= 0:
            raise FacturaError("Ese producto no tiene precio para este cliente.")
        tasa, base, imp, importe = _calcular_impuesto_linea(producto, cantidad, precio)
        snap = _snapshot_linea(producto, cantidad, item)
        snap.update({"tasa_impuesto": tasa, "base_imponible": base, "impuesto_monto": imp})
        total += importe
        preparadas.append((row, ex_pos, cantidad, precio, importe, snap))
    if total <= 0:
        raise FacturaError("La factura tiene que ser mayor que cero.")

    limpios = _preparar_pagos(cliente_bloqueado, total, pagos)

    cobra_efectivo = any(forma == FormaPago.EFECTIVO and monto > 0 for forma, monto, _, _ in limpios)
    if cobra_efectivo and not TurnoCaja.objects.filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).exists():
        raise FacturaError(
            f"No hay una caja abierta en {punto.name}. Abre un turno de caja en 'Caja y CxC' antes de facturar en efectivo."
        )

    factura = Factura.objects.create(
        punto=punto,
        cliente=cliente_bloqueado,
        fecha=fecha,
        nota=(nota or "")[:200],
        lleva_cai=bool(lleva_cai),
        es_documento_fiscal=bool(lleva_cai),
        tipo_fiscal="" if lleva_cai else "COMPROBANTE_INTERNO",
        creado_por=usuario,
    )
    FacturaLinea.objects.bulk_create(
        [
            FacturaLinea(
                factura=factura,
                despacho_linea=row,
                existencia_pos=ex_pos,
                cantidad=cantidad,
                precio=precio,
                importe=importe,
                **snap,
            )
            for row, ex_pos, cantidad, precio, importe, snap in preparadas
        ]
    )
    pagos_creados = Pago.objects.bulk_create(
        [
            Pago(
                factura=factura,
                forma=forma,
                monto=monto,
                banco=banco,
                referencia=referencia,
                creado_por=usuario,
            )
            for forma, monto, banco, referencia in limpios
        ]
    )
    if lleva_cai:
        asignar_rango(factura, exigir_rango=True)
    cerrar_documento(factura)
    _registrar_en_caja_abierta(
        factura,
        pagos_creados,
        "ingreso_venta",
        usuario,
        desglose_entrada=desglose_entrada,
        desglose_salida=desglose_salida,
    )
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="factura_emitida",
        referencia=factura.codigo,
        detalle=f"Factura {factura.codigo} emitida en {punto.name} para {cliente_bloqueado.nombre} por L {factura.total_documento:.2f}.",
        datos_nuevos={"factura_id": factura.id, "fecha": factura.fecha.isoformat(), "total": f"{factura.total_documento:.2f}"},
    )
    return factura


def abonar(factura, forma, monto, usuario, referencia="", banco="", desglose_entrada=None, desglose_salida=None):
    try:
        verificar_periodo_abierto(factura.fecha, usuario, "facturacion", factura.codigo, "registrar_abono")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
    return _abonar_atomic(
        factura,
        forma,
        monto,
        usuario,
        referencia,
        banco=banco,
        desglose_entrada=desglose_entrada,
        desglose_salida=desglose_salida,
    )


@transaction.atomic
def _abonar_atomic(factura, forma, monto, usuario, referencia="", banco="", desglose_entrada=None, desglose_salida=None):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
    if factura.estado != EstadoFactura.VIGENTE:
        raise FacturaError("Esta factura está anulada.")
    if forma not in (FormaPago.EFECTIVO, FormaPago.TRANSFERENCIA, FormaPago.VOUCHER, FormaPago.DEPOSITO):
        raise FacturaError("Forma de pago inválida.")
    monto = dinero(monto)
    if monto <= 0:
        raise FacturaError("El abono tiene que ser mayor que cero.")
    if monto > factura.saldo():
        raise FacturaError("El abono pasa el saldo.")
    pago = Pago.objects.create(
        factura=factura,
        forma=forma,
        banco=(banco or "").strip()[:40],
        monto=monto,
        referencia=(referencia or "")[:80],
        creado_por=usuario,
    )
    cerrar_documento(factura)
    _registrar_en_caja_abierta(
        factura,
        [pago],
        "abono_cxc",
        usuario,
        desglose_entrada=desglose_entrada,
        desglose_salida=desglose_salida,
    )
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="abono_registrado",
        referencia=factura.codigo,
        detalle=f"Abono de L {monto:.2f} ({forma}) registrado en factura {factura.codigo}.",
        datos_nuevos={"pago_id": pago.id, "monto": f"{monto:.2f}", "forma": forma},
    )
    return pago


def _marcar_cierre_revision(fecha, motivo_texto):
    from libros.models import CierreDiario

    CierreDiario.objects.filter(fecha=fecha).update(
        requiere_revision=True,
        motivo_revision=motivo_texto[:240],
    )


def anular(factura, usuario, motivo, modo="anular"):
    try:
        verificar_periodo_abierto(factura.fecha, usuario, "facturacion", factura.codigo, "anular_factura")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
    return _anular_atomic(factura, usuario, motivo, modo=modo)


@transaction.atomic
def _anular_atomic(factura, usuario, motivo, modo="anular"):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise FacturaError("Indica el motivo de la anulación.")
    if factura.estado != EstadoFactura.VIGENTE:
        raise FacturaError("Esta factura ya está anulada.")
    if NotaCredito.objects.filter(factura=factura, estado=EstadoNota.VIGENTE).exists():
        raise FacturaError("Esta factura tiene una nota de crédito.")
    if factura.canal == CanalFactura.RUTA and Retorno.objects.filter(carga__lineas__facturas_ruta__factura=factura).exists():
        raise FacturaError("Esta carga ya regresó. Esa factura ya no se puede anular.")

    es_fiscal = bool(factura.lleva_cai or factura.es_documento_fiscal)
    if es_fiscal and modo == "eliminar":
        raise FacturaError("Las facturas fiscales (CAI) no se pueden eliminar físicamente para proteger los correlativos SAR.")

    if not es_fiscal and modo == "eliminar":
        codigo = factura.codigo
        fecha = factura.fecha
        registrar_trazabilidad(
            usuario=usuario,
            modulo="facturacion",
            accion="comprobante_eliminado",
            referencia=codigo,
            detalle=f"Comprobante interno {codigo} eliminado definitivamente. Motivo: {motivo[:200]}",
            datos_anteriores={"estado": "vigente", "fecha": fecha.isoformat()},
            datos_nuevos={"eliminado": True, "motivo": motivo[:200]},
        )
        _marcar_cierre_revision(fecha, f"Comprobante interno {codigo} eliminado; requiere recálculo de cierre.")
        factura.delete()
        return None

    factura.estado = EstadoFactura.ANULADA
    factura.motivo_anulacion = motivo[:200]
    factura.anulado_por = usuario
    factura.anulado_en = timezone.now()
    factura.save(update_fields=["estado", "motivo_anulacion", "anulado_por", "anulado_en"])
    _marcar_cierre_revision(
        factura.fecha,
        f"Factura {'fiscal ' if es_fiscal else ''}{factura.codigo} anulada ({factura.motivo_anulacion}).",
    )
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="factura_anulada",
        referencia=factura.codigo,
        detalle=f"Factura {factura.codigo} anulada. Motivo: {factura.motivo_anulacion}",
        datos_anteriores={"estado": "vigente"},
        datos_nuevos={"estado": "anulada", "motivo": factura.motivo_anulacion},
    )
    return factura


@transaction.atomic
def compensar_factura(factura, usuario, motivo, fecha_aplicacion="actual"):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
    if factura.estado != EstadoFactura.VIGENTE:
        raise FacturaError("Esta factura está anulada.")
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise FacturaError("Indica el motivo de la compensación.")
    fecha_nota = timezone.localdate() if fecha_aplicacion == "actual" else factura.fecha
    try:
        verificar_periodo_abierto(fecha_nota, usuario, "facturacion", factura.codigo, "compensar_factura")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc

    preparadas = []
    total = Decimal("0.00")
    for row in FacturaLinea.objects.select_for_update().filter(factura=factura):
        usado = (
            NotaCreditoLinea.objects.filter(factura_linea=row, nota__estado=EstadoNota.VIGENTE).aggregate(total=Sum("cantidad"))[
                "total"
            ]
            or Decimal("0")
        )
        disponible = row.cantidad - usado
        if disponible > 0:
            importe = dinero(disponible * row.precio)
            total += importe
            preparadas.append((row, disponible, importe))
    if not preparadas:
        raise FacturaError("Esta factura ya fue compensada o acreditada en su totalidad.")

    nota = NotaCredito.objects.create(
        factura=factura,
        fecha=fecha_nota,
        motivo=f"Compensación: {motivo}"[:200],
        total=total,
        creado_por=usuario,
    )
    NotaCreditoLinea.objects.bulk_create(
        [
            NotaCreditoLinea(nota=nota, factura_linea=row, cantidad=cantidad, importe=importe)
            for row, cantidad, importe in preparadas
        ]
    )
    cerrar_documento(factura)
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="factura_compensada",
        referencia=factura.codigo,
        detalle=f"Compensación {nota.codigo} por L {total:.2f} aplicada con fecha {fecha_nota.isoformat()}. Motivo: {motivo[:200]}",
        datos_nuevos={"nota_id": nota.id, "nota_codigo": nota.codigo, "fecha": fecha_nota.isoformat(), "total": f"{total:.2f}"},
    )
    return nota


@transaction.atomic
def emitir_nota(factura, lineas, motivo, usuario, fecha):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
    try:
        verificar_periodo_abierto(factura.fecha, usuario, "facturacion", factura.codigo, "emitir_nota_credito")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
    if factura.estado != EstadoFactura.VIGENTE:
        raise FacturaError("Esta factura está anulada.")
    if factura.canal == CanalFactura.RUTA and Retorno.objects.filter(carga__lineas__facturas_ruta__factura=factura).exists():
        raise FacturaError("Esta carga ya regresó. Esa factura ya no se puede corregir.")
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise FacturaError("Indica el motivo de la nota de crédito.")
    if not lineas:
        raise FacturaError("La nota necesita al menos un producto.")
    ids = [item["factura_linea_id"] for item in lineas]
    if len(ids) != len(set(ids)):
        raise FacturaError("Hay una línea repetida.")
    rows = {row.id: row for row in FacturaLinea.objects.select_for_update().filter(factura=factura, pk__in=ids)}
    if set(rows) != set(ids):
        raise FacturaError("Esa línea no pertenece a la factura.")
    preparadas = []
    total = Decimal("0.00")
    for item in lineas:
        row = rows[item["factura_linea_id"]]
        cantidad = cantidad_de(item["cantidad"])
        if cantidad <= 0:
            raise FacturaError("La cantidad tiene que ser mayor que cero.")
        usado = (
            NotaCreditoLinea.objects.filter(factura_linea=row, nota__estado=EstadoNota.VIGENTE).aggregate(total=Sum("cantidad"))[
                "total"
            ]
            or Decimal("0")
        )
        if cantidad > row.cantidad - usado:
            raise FacturaError("Esa cantidad ya no está en la factura.")
        importe = dinero(cantidad * row.precio)
        total += importe
        preparadas.append((row, cantidad, importe))
    if total > factura.saldo():
        raise FacturaError("La nota dejaría la factura por debajo de lo cobrado.")
    nota = NotaCredito.objects.create(
        factura=factura,
        fecha=fecha,
        motivo=motivo[:200],
        total=total,
        creado_por=usuario,
    )
    NotaCreditoLinea.objects.bulk_create(
        [
            NotaCreditoLinea(nota=nota, factura_linea=row, cantidad=cantidad, importe=importe)
            for row, cantidad, importe in preparadas
        ]
    )
    cerrar_documento(factura)
    return nota


@transaction.atomic
def facturar_ruta(cliente, fecha, lineas, pagos, usuario, lleva_cai=False):
    cliente_bloqueado = cliente.__class__.objects.select_for_update().get(pk=cliente.pk)
    if not cliente_bloqueado.activo:
        raise FacturaError("Ese cliente no está activo.")
    if not lineas:
        raise FacturaError("La factura necesita al menos un producto.")
    ids = [item["carga_linea_id"] for item in lineas]
    if len(ids) != len(set(ids)):
        raise FacturaError("Hay una línea repetida.")
    rows = {
        row.id: row
        for row in CargaLinea.objects.select_for_update()
        .select_related("carga__vehiculo", "producto__categoria")
        .filter(pk__in=ids)
        .order_by("id")
    }
    if set(rows) != set(ids):
        raise FacturaError("Esa línea no está en el vehículo.")
    cargas = {row.carga_id for row in rows.values()}
    if len(cargas) != 1:
        raise FacturaError("La factura tiene que salir de una sola carga.")
    carga = next(iter(rows.values())).carga
    if Retorno.objects.filter(carga=carga).exists():
        raise FacturaError("Esta carga ya regresó.")
    vendedor = carga.vehiculo.vendedor
    if vendedor is None:
        raise FacturaError("Este vehículo no tiene vendedor.")
    level = usuario.access_map().get("facturacion.ruta", "none")
    if level == "own" and vendedor.id != usuario.id:
        raise FacturaError("Ese vehículo no es el tuyo.")
    if not usuario.has_access("facturacion.ruta", "own"):
        raise FacturaError("No tienes permiso para facturar en ruta.")
    if cliente_bloqueado.vendedor_id != vendedor.id:
        raise FacturaError("Ese cliente no está en la ruta de este vendedor.")

    preparadas = []
    total = Decimal("0.00")
    for item in lineas:
        row = rows[item["carga_linea_id"]]
        cantidad = cantidad_de(item["cantidad"])
        if cantidad <= 0:
            raise FacturaError("La cantidad tiene que ser mayor que cero.")
        _despachado, _vendido, pendiente = en_camion(row)
        if cantidad > pendiente:
            raise FacturaError("Esa cantidad ya no está en el vehículo.")
        producto = row.producto
        precio = producto.precio_para(cliente_bloqueado)
        if precio <= 0:
            raise FacturaError("Ese producto no tiene precio para este cliente.")
        tasa, base, imp, importe = _calcular_impuesto_linea(producto, cantidad, precio)
        snap = _snapshot_linea(producto, cantidad, item)
        snap.update({"tasa_impuesto": tasa, "base_imponible": base, "impuesto_monto": imp})
        total += importe
        preparadas.append((row, cantidad, precio, importe, snap))
    if total <= 0:
        raise FacturaError("La factura tiene que ser mayor que cero.")
    limpios = _preparar_pagos(cliente_bloqueado, total, pagos)

    cobra_efectivo = any(forma == FormaPago.EFECTIVO and monto > 0 for forma, monto, _, _ in limpios)
    if cobra_efectivo and not TurnoCaja.objects.filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).exists():
        raise FacturaError(
            f"No hay una caja abierta en {punto.name}. Abre un turno de caja en 'Caja y CxC' antes de facturar en efectivo."
        )
    factura = Factura.objects.create(
        punto=cliente_bloqueado.punto,
        cliente=cliente_bloqueado,
        canal=CanalFactura.RUTA,
        fecha=fecha,
        nota="",
        lleva_cai=bool(lleva_cai),
        es_documento_fiscal=bool(lleva_cai),
        tipo_fiscal="" if lleva_cai else "COMPROBANTE_INTERNO",
        creado_por=usuario,
    )
    FacturaLinea.objects.bulk_create(
        [
            FacturaLinea(
                factura=factura,
                carga_linea=row,
                cantidad=cantidad,
                precio=precio,
                importe=importe,
                **snap,
            )
            for row, cantidad, precio, importe, snap in preparadas
        ]
    )
    pagos_creados = Pago.objects.bulk_create(
        [
            Pago(
                factura=factura,
                forma=forma,
                monto=monto,
                banco=banco,
                referencia=referencia,
                creado_por=usuario,
            )
            for forma, monto, banco, referencia in limpios
        ]
    )
    if lleva_cai:
        asignar_rango(factura, exigir_rango=True)
    cerrar_documento(factura)
    _registrar_en_caja_abierta(
        factura,
        pagos_creados,
        "ingreso_venta",
        usuario,
        desglose_entrada=desglose_entrada,
        desglose_salida=desglose_salida,
    )
    return factura
