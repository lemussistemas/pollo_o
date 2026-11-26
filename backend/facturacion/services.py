from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from distribucion.models import CargaLinea, DespachoLinea, Retorno

from .models import (
    CanalFactura,
    CondicionDocumento,
    EstadoFactura,
    EstadoNota,
    Factura,
    FacturaLinea,
    FormaDocumento,
    FormaPago,
    NotaCredito,
    NotaCreditoLinea,
    Pago,
    RangoFiscal,
    TipoFiscal,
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
    for pago in pagos:
        if pago["forma"] not in (FormaPago.EFECTIVO, FormaPago.TRANSFERENCIA):
            raise FacturaError("La forma de pago es efectivo o transferencia.")
        monto = dinero(pago["monto"])
        if monto <= 0:
            raise FacturaError("El pago tiene que ser mayor que cero.")
        pagado += monto
        limpios.append((pago["forma"], monto))
    if pagado > total:
        raise FacturaError("El pago pasa el total de la factura.")
    saldo = total - pagado
    if saldo > 0:
        limite = cliente.limite_credito or Decimal("0.00")
        if not cliente.credito_habilitado or limite <= 0:
            raise FacturaError("Este cliente no tiene crédito para el saldo.")
        if saldos_de(cliente, bloquear=True) + saldo > limite:
            raise FacturaError("Ese saldo pasa el límite de crédito.")
    return limpios


def asignar_rango(factura):
    rango = RangoFiscal.objects.select_for_update().filter(punto=factura.punto, activo=True).first()
    if rango is None:
        return
    if factura.fecha > rango.fecha_limite:
        raise FacturaError("El CAI de este punto ya venció.")
    if rango.siguiente > rango.hasta:
        raise FacturaError("El rango fiscal de este punto se agotó.")
    factura.tipo_fiscal = rango.tipo
    factura.serie = rango.serie
    factura.numero = f"{rango.siguiente:08d}"
    factura.cai = rango.cai
    factura.fecha_limite = rango.fecha_limite
    rango.siguiente += 1
    rango.save(update_fields=["siguiente"])
    factura.save(update_fields=["tipo_fiscal", "serie", "numero", "cai", "fecha_limite"])


def cerrar_documento(factura):
    factura = Factura.objects.select_related("cliente").prefetch_related("lineas", "pagos", "notas").get(pk=factura.pk)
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
    factura.rtn = factura.cliente.rtn or ""
    factura.exenta = bruto
    factura.descuento = Decimal("0.00")
    factura.gravada_15 = Decimal("0.00")
    factura.isv_15 = Decimal("0.00")
    factura.gravada_18 = Decimal("0.00")
    factura.isv_18 = Decimal("0.00")
    factura.total_documento = bruto
    factura.condicion = CondicionDocumento.CONTADO if pagado >= neto else CondicionDocumento.CREDITO
    factura.forma_pago = forma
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


@transaction.atomic
def facturar(punto, cliente, fecha, lineas, pagos, usuario, nota=""):
    cliente_bloqueado = cliente.__class__.objects.select_for_update().get(pk=cliente.pk)
    if cliente_bloqueado.punto_id != punto.id:
        raise FacturaError("Ese cliente no pertenece a este punto.")
    if not cliente_bloqueado.activo:
        raise FacturaError("Ese cliente no está activo.")
    if not lineas:
        raise FacturaError("La factura necesita al menos un producto.")

    ids = [item["despacho_linea_id"] for item in lineas]
    if len(ids) != len(set(ids)):
        raise FacturaError("Hay una línea repetida.")
    rows = {
        row.id: row
        for row in DespachoLinea.objects.select_for_update()
        .select_related("despacho", "linea__producto")
        .filter(pk__in=ids)
        .order_by("id")
    }
    if set(rows) != set(ids):
        raise FacturaError("Esa línea no está despachada a este punto.")

    preparadas = []
    total = Decimal("0.00")
    for item in lineas:
        row = rows[item["despacho_linea_id"]]
        if row.despacho.punto_id != punto.id:
            raise FacturaError("Esa línea no está despachada a este punto.")
        cantidad = cantidad_de(item["cantidad"])
        if cantidad <= 0:
            raise FacturaError("La cantidad tiene que ser mayor que cero.")
        pendiente = row.cantidad - _facturado(row)
        if cantidad > pendiente:
            raise FacturaError("Esa cantidad ya no está pendiente de facturar.")
        precio = row.linea.producto.precio_para(cliente_bloqueado)
        if precio <= 0:
            raise FacturaError("Ese producto no tiene precio para este cliente.")
        importe = dinero(cantidad * precio)
        total += importe
        preparadas.append((row, cantidad, precio, importe))
    if total <= 0:
        raise FacturaError("La factura tiene que ser mayor que cero.")

    limpios = _preparar_pagos(cliente_bloqueado, total, pagos)

    factura = Factura.objects.create(
        punto=punto,
        cliente=cliente_bloqueado,
        fecha=fecha,
        nota=(nota or "")[:200],
        creado_por=usuario,
    )
    FacturaLinea.objects.bulk_create(
        [
            FacturaLinea(
                factura=factura,
                despacho_linea=row,
                cantidad=cantidad,
                precio=precio,
                importe=importe,
            )
            for row, cantidad, precio, importe in preparadas
        ]
    )
    Pago.objects.bulk_create(
        [
            Pago(
                factura=factura,
                forma=forma,
                monto=monto,
                referencia=(pago.get("referencia") or "")[:80],
                creado_por=usuario,
            )
            for (forma, monto), pago in zip(limpios, pagos, strict=True)
        ]
    )
    asignar_rango(factura)
    cerrar_documento(factura)
    return factura


@transaction.atomic
def abonar(factura, forma, monto, usuario, referencia=""):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
    if factura.estado != EstadoFactura.VIGENTE:
        raise FacturaError("Esta factura está anulada.")
    if forma not in (FormaPago.EFECTIVO, FormaPago.TRANSFERENCIA):
        raise FacturaError("La forma de pago es efectivo o transferencia.")
    monto = dinero(monto)
    if monto <= 0:
        raise FacturaError("El abono tiene que ser mayor que cero.")
    if monto > factura.saldo():
        raise FacturaError("El abono pasa el saldo.")
    pago = Pago.objects.create(
        factura=factura,
        forma=forma,
        monto=monto,
        referencia=(referencia or "")[:80],
        creado_por=usuario,
    )
    cerrar_documento(factura)
    return pago


@transaction.atomic
def anular(factura, usuario, motivo):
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
    factura.estado = EstadoFactura.ANULADA
    factura.motivo_anulacion = motivo[:200]
    factura.anulado_por = usuario
    factura.anulado_en = timezone.now()
    factura.save(update_fields=["estado", "motivo_anulacion", "anulado_por", "anulado_en"])
    return factura


@transaction.atomic
def emitir_nota(factura, lineas, motivo, usuario, fecha):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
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
def facturar_ruta(cliente, fecha, lineas, pagos, usuario):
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
        .select_related("carga__vehiculo", "producto")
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
        precio = row.producto.precio_para(cliente_bloqueado)
        if precio <= 0:
            raise FacturaError("Ese producto no tiene precio para este cliente.")
        importe = dinero(cantidad * precio)
        total += importe
        preparadas.append((row, cantidad, precio, importe))
    if total <= 0:
        raise FacturaError("La factura tiene que ser mayor que cero.")
    limpios = _preparar_pagos(cliente_bloqueado, total, pagos)
    factura = Factura.objects.create(
        punto=cliente_bloqueado.punto,
        cliente=cliente_bloqueado,
        canal=CanalFactura.RUTA,
        fecha=fecha,
        nota="",
        creado_por=usuario,
    )
    FacturaLinea.objects.bulk_create(
        [
            FacturaLinea(factura=factura, carga_linea=row, cantidad=cantidad, precio=precio, importe=importe)
            for row, cantidad, precio, importe in preparadas
        ]
    )
    Pago.objects.bulk_create(
        [
            Pago(
                factura=factura,
                forma=forma,
                monto=monto,
                referencia=(pago.get("referencia") or "")[:80],
                creado_por=usuario,
            )
            for (forma, monto), pago in zip(limpios, pagos, strict=True)
        ]
    )
    asignar_rango(factura)
    cerrar_documento(factura)
    return factura
