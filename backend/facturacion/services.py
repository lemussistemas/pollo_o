from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from accounts.audit import registrar_auditoria
from bodega.kardex import (
    costo_vigente_producto,
    registrar_kardex_entrada,
    registrar_kardex_salida,
    ubicacion_de_punto,
    ubicacion_de_vehiculo,
)
from bodega.models import Existencia, TipoKardex, TipoUbicacion, clave_de
from bodega.services import es_cliente_pollolandia, run_with_sqlite_retry, ubicacion_default, verificar_stock_minimo
from config.models_protection import NO_DELETE_TRANSACTIONAL_MSG
from distribucion.models import CargaLinea, DespachoLinea, Retorno
from libros.accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from libros.motor_contable import (
    contabilizar_anulacion_factura,
    contabilizar_cobro_cxc,
    contabilizar_factura,
    contabilizar_nota_credito,
)

from .billetes import aplicar_movimiento_desglose, normalizar_desglose, tiene_desglose
from .models import (
    CanalFactura,
    CondicionDocumento,
    CuentaBancaria,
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
    TipoPrecioLinea,
    TurnoCaja,
)


class FacturaError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)


class PosibleDuplicadoError(Exception):
    def __init__(
        self,
        message="Ya existe una factura reciente por el mismo monto para este cliente. ¿Deseas emitirla de todos modos?",
    ):
        self.message = message
        super().__init__(message)


def _verificar_posible_duplicado(
    cliente,
    total,
    *,
    lleva_cai=None,
    client_uuid=None,
    exclude_factura_id=None,
):
    hace_3_min = timezone.now() - timedelta(minutes=3)
    qs = Factura.objects.filter(
        cliente=cliente,
        estado=EstadoFactura.VIGENTE,
        creado_en__gte=hace_3_min,
        total_documento=total,
    )
    if lleva_cai is not None:
        qs = qs.filter(lleva_cai=bool(lleva_cai))
    if exclude_factura_id is not None:
        qs = qs.exclude(pk=exclude_factura_id)
    if client_uuid is not None:
        qs = qs.exclude(client_uuid=client_uuid)
    if qs.exists():
        raise PosibleDuplicadoError()


def dinero(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def cantidad_de(value):
    return Decimal(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def es_usuario_vendedor(usuario):
    if usuario is None:
        return False
    role = getattr(usuario, "role", None)
    return bool(role and getattr(role, "code", "") == "vendedor")


def _es_gerencia_o_admin(usuario):
    if usuario is None:
        return False
    if getattr(usuario, "is_superuser", False):
        return True
    role = getattr(usuario, "role", None)
    return bool(role and getattr(role, "code", "") in ("admin", "gerencia"))


def validar_y_auditar_precio_linea(
    producto,
    cliente,
    precio_unitario,
    cantidad,
    descuento_linea=Decimal("0.00"),
    *,
    es_venta_vendedor=False,
    usuario=None,
    confirmar_venta_bajo_costo=False,
    motivo_venta_bajo_costo="",
):
    from productos.models import PrecioEspecialCliente

    precio_lista = dinero(producto.precio_base or Decimal("0.00"))
    precio_unit = dinero(precio_unitario)
    desc_linea = dinero(descuento_linea or Decimal("0.00"))
    qty = Decimal(cantidad)

    if desc_linea < 0:
        raise FacturaError("El descuento no puede ser negativo.")
    if qty > 0 and desc_linea > dinero(qty * precio_unit):
        raise FacturaError("El descuento no puede superar el subtotal de la línea (100%).")

    if desc_linea > 0 and qty > 0:
        precio_aplicado = dinero(precio_unit - (desc_linea / qty))
    else:
        precio_aplicado = precio_unit

    costo_ref = dinero(producto.costo_referencia or Decimal("0.00"))
    motivo_bc = (motivo_venta_bajo_costo or "").strip()
    venta_bajo_costo_autorizada = False
    if costo_ref > 0 and precio_aplicado < costo_ref:
        if not confirmar_venta_bajo_costo:
            raise FacturaError(
                f"El precio aplicado (L {precio_aplicado:.2f}) para '{producto.nombre}' "
                f"es menor al costo promedio/referencia (L {costo_ref:.2f}). "
                "Requiere autorización explícita de Gerencia o Administración con motivo."
            )
        if not _es_gerencia_o_admin(usuario):
            raise FacturaError(
                "Solo usuarios con rol Gerencia o Administración pueden autorizar ventas por debajo del costo."
            )
        if not motivo_bc:
            raise FacturaError(
                "Debes indicar un motivo obligatorio para autorizar una venta por debajo del costo."
            )
        venta_bajo_costo_autorizada = True

    especial = None
    if cliente is not None and es_venta_vendedor:
        especial = PrecioEspecialCliente.objects.filter(
            cliente=cliente,
            producto=producto,
            activo=True,
        ).first()

    if es_venta_vendedor and not venta_bajo_costo_autorizada:
        piso_efectivo = dinero(producto.precio_piso or Decimal("0.00"))
        if especial is not None and especial.autorizado_bajo_minimo and especial.precio_especial < piso_efectivo:
            piso_efectivo = dinero(especial.precio_especial)
        if piso_efectivo > 0 and precio_aplicado < piso_efectivo:
            raise FacturaError(
                f"El precio aplicado (L {precio_aplicado:.2f}) para '{producto.nombre}' "
                f"es menor al precio mínimo permitido (L {piso_efectivo:.2f})."
            )

    descuento_unitario = max(Decimal("0.00"), dinero(precio_lista - precio_aplicado))
    descuento_total = max(Decimal("0.00"), dinero((precio_lista - precio_aplicado) * qty))

    if es_venta_vendedor and especial is not None and precio_aplicado == dinero(especial.precio_especial):
        tipo_precio = TipoPrecioLinea.ESPECIAL_CLIENTE
        uso_precio_especial = True
        uso_descuento_manual = False
    elif precio_aplicado < precio_lista or desc_linea > 0:
        tipo_precio = TipoPrecioLinea.DESCUENTO_MANUAL
        uso_precio_especial = False
        uso_descuento_manual = True
    else:
        tipo_precio = TipoPrecioLinea.LISTA
        uso_precio_especial = False
        uso_descuento_manual = False

    piso_ganancia = dinero(producto.precio_minimo_ganancia_efectivo or Decimal("0.00"))
    bajo_minimo_ganancia = bool(piso_ganancia > 0 and precio_aplicado < piso_ganancia)

    return {
        "precio_lista": precio_lista,
        "precio_aplicado": precio_aplicado,
        "descuento_unitario": descuento_unitario,
        "descuento_total": descuento_total,
        "tipo_precio": tipo_precio,
        "uso_precio_especial": uso_precio_especial,
        "uso_descuento_manual": uso_descuento_manual,
        "bajo_minimo_ganancia": bajo_minimo_ganancia,
        "precio_minimo_ganancia": piso_ganancia,
        "venta_bajo_costo_autorizada": venta_bajo_costo_autorizada,
        "costo_referencia": costo_ref,
    }


def _resolver_linea_kardex(factura, linea):
    if linea.existencia_pos_id:
        ex = linea.existencia_pos
        return ex.producto, (ex.ubicacion or ubicacion_de_punto(factura.punto)), ex.lote
    if linea.despacho_linea_id:
        cl = linea.despacho_linea.linea
        return cl.producto, ubicacion_de_punto(factura.punto), cl.lote
    cl = linea.carga_linea
    return cl.producto, ubicacion_de_vehiculo(cl.carga.vehiculo), cl.lote


def _revertir_linea_kardex(factura, linea, cantidad, *, tipo_kardex, documento, nota, usuario):
    producto, ub, lote = _resolver_linea_kardex(factura, linea)
    prev_global_qty = None
    prev_loc_qty = None
    if linea.existencia_pos_id:
        ex = Existencia.objects.select_for_update().get(pk=linea.existencia_pos_id)
        prev_global_qty = Existencia.objects.filter(producto=producto).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
        prev_loc_qty = Existencia.objects.filter(producto=producto, ubicacion=ub).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
        ex.cantidad += cantidad
        ex.save(update_fields=["cantidad"])
    elif linea.carga_linea_id and Retorno.objects.filter(carga=linea.carga_linea.carga).exists():
        # Si la carga de ruta/móvil ya cerró con Retorno, el reingreso físico vuelve a Bodega Principal
        ub_bp = ubicacion_default()
        cl = linea.carga_linea
        prev_global_qty = Existencia.objects.filter(producto=producto).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
        prev_loc_qty = Existencia.objects.filter(producto=producto, ubicacion=ub_bp).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
        clave = clave_de(cl.lote, cl.fecha_vencimiento, ub_bp.id)
        ex_bp = Existencia.objects.select_for_update().filter(
            producto=producto,
            ubicacion=ub_bp,
            clave=clave,
        ).first()
        if ex_bp is None:
            Existencia.objects.create(
                producto=producto,
                ubicacion=ub_bp,
                lote=cl.lote,
                fecha_vencimiento=cl.fecha_vencimiento,
                cantidad=cantidad,
                costo_unitario=linea.costo_unitario if linea.costo_unitario and linea.costo_unitario > 0 else costo_vigente_producto(producto),
            )
        else:
            ex_bp.cantidad += cantidad
            ex_bp.save(update_fields=["cantidad"])
        ub = ub_bp
    cu = linea.costo_unitario if linea.costo_unitario and linea.costo_unitario > 0 else costo_vigente_producto(producto)
    ct = dinero(cantidad * cu)
    registrar_kardex_entrada(
        producto=producto,
        ubicacion=ub,
        cantidad=cantidad,
        costo_unitario=cu,
        tipo_movimiento=tipo_kardex,
        documento=documento,
        lote=lote,
        nota=nota,
        usuario=usuario,
        recalcular_cpp=True,
        actualizar_ultimo_costo=False,
        fallback_global_qty=prev_global_qty,
        fallback_loc_qty=prev_loc_qty,
    )
    return cu, ct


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


def _resolver_pago_meta(
    forma,
    banco="",
    cuenta_bancaria=None,
    cuenta_bancaria_id=None,
    numero_cheque="",
    banco_emisor_cheque="",
    referencia="",
):
    formas_validas = (
        FormaPago.EFECTIVO,
        FormaPago.TRANSFERENCIA,
        FormaPago.VOUCHER,
        FormaPago.DEPOSITO,
        FormaPago.CHEQUE,
    )
    if forma not in formas_validas:
        raise FacturaError("Forma de pago inválida.")
    if cuenta_bancaria is None and cuenta_bancaria_id not in (None, "", 0, "0"):
        try:
            cb_id = int(cuenta_bancaria_id)
        except (TypeError, ValueError) as exc:
            raise FacturaError("Cuenta bancaria inválida.") from exc
        cuenta_bancaria = CuentaBancaria.objects.select_related("cuenta_contable").filter(pk=cb_id).first()
        if cuenta_bancaria is None:
            raise FacturaError("La cuenta bancaria seleccionada no existe.")
    if cuenta_bancaria is not None and not cuenta_bancaria.activa:
        raise FacturaError("La cuenta bancaria seleccionada está inactiva.")

    ref_clean = (referencia or "").strip()[:80]
    if forma == FormaPago.EFECTIVO:
        return "", None, "", "", ref_clean

    banco_clean = (banco or "").strip()[:40]
    if cuenta_bancaria is not None and not banco_clean:
        banco_clean = cuenta_bancaria.banco
    num_cheque_clean = (numero_cheque or "").strip()[:40] if forma == FormaPago.CHEQUE else ""
    banco_emisor_clean = (banco_emisor_cheque or "").strip()[:60] if forma == FormaPago.CHEQUE else ""
    return banco_clean, cuenta_bancaria, num_cheque_clean, banco_emisor_clean, ref_clean


def _preparar_pagos(cliente, total, pagos):
    pagado = Decimal("0.00")
    limpios = []
    for pago in pagos:
        monto = dinero(pago["monto"])
        if monto <= 0:
            raise FacturaError("El pago tiene que ser mayor que cero.")
        pagado += monto
        banco_clean, cb, num_cheque, banco_emisor, ref_clean = _resolver_pago_meta(
            pago["forma"],
            banco=pago.get("banco") or "",
            cuenta_bancaria=pago.get("cuenta_bancaria"),
            cuenta_bancaria_id=pago.get("cuenta_bancaria_id"),
            numero_cheque=pago.get("numero_cheque") or "",
            banco_emisor_cheque=pago.get("banco_emisor_cheque") or "",
            referencia=pago.get("referencia") or "",
        )
        limpios.append(
            {
                "forma": pago["forma"],
                "monto": monto,
                "banco": banco_clean,
                "cuenta_bancaria": cb,
                "numero_cheque": num_cheque,
                "banco_emisor_cheque": banco_emisor,
                "referencia": ref_clean,
            }
        )
    if pagado > total:
        raise FacturaError("El pago pasa el total de la factura.")
    saldo = total - pagado
    if saldo > 0:
        if (cliente.rtn or "").strip() == "00000000000000" or (cliente.nombre or "").strip().upper() == "CONSUMIDOR FINAL":
            raise FacturaError("Consumidor Final solo permite ventas de contado.")
        if cliente.punto.code == "ruta_foranea":
            raise FacturaError("Ruta foránea solo permite ventas de contado.")
        if not getattr(cliente, "credito_autorizado", cliente.credito_habilitado):
            raise FacturaError("El cliente no tiene crédito autorizado.")
        limite = cliente.limite_credito or Decimal("0.00")
        if limite <= 0:
            raise FacturaError("Este cliente no tiene límite de crédito configurado para el saldo.")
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
SAR_NUMERO_COMPLETO_RE = re.compile(r"^(\d{3}-\d{3}-\d{2})-(\d{8})$")


def parsear_numero_sar(valor, campo="rango"):
    limpio = (valor or "").strip()
    match = SAR_NUMERO_COMPLETO_RE.match(limpio)
    if not match:
        raise FacturaError(
            f"El campo {campo} debe respetar el formato SAR XXX-XXX-XX-XXXXXXXX (ej. 000-001-01-00000001)."
        )
    serie = match.group(1)
    numero = int(match.group(2))
    if numero < 1:
        raise FacturaError(f"El correlativo en {campo} debe ser mayor o igual a 1.")
    return serie, numero


def validar_sin_solapamiento_rango(punto, serie, desde, hasta):
    conflicto = (
        RangoFiscal.objects.select_related("punto")
        .filter(activo=True, serie=serie, desde__lte=hasta, hasta__gte=desde)
        .exclude(punto=punto)
        .order_by("id")
        .first()
    )
    if conflicto is not None:
        raise FacturaError(
            f"El rango {serie}-{desde:08d} a {serie}-{hasta:08d} se solapa con el Punto de Venta "
            f"'{conflicto.punto.name}' ({conflicto.serie}-{conflicto.desde:08d} a {conflicto.serie}-{conflicto.hasta:08d})."
        )


def alertas_rango_fiscal(rango, hoy=None):
    hoy = hoy or timezone.localdate()
    facturas_restantes = max(0, rango.hasta - rango.siguiente + 1)
    alerta_vencido = bool(rango.fecha_limite and hoy > rango.fecha_limite)
    alerta_agotado = facturas_restantes <= 0
    alerta_pocas_facturas = facturas_restantes < 50
    alertas = []
    if alerta_vencido:
        alertas.append(
            {
                "codigo": "fecha_limite_vencida",
                "severidad": "critica",
                "mensaje": f"El CAI de {rango.punto.name} venció el {rango.fecha_limite.isoformat()}.",
            }
        )
    if alerta_agotado:
        alertas.append(
            {
                "codigo": "rango_agotado",
                "severidad": "critica",
                "mensaje": f"El rango fiscal de {rango.punto.name} está agotado.",
            }
        )
    elif alerta_pocas_facturas:
        alertas.append(
            {
                "codigo": "pocas_facturas",
                "severidad": "advertencia",
                "mensaje": f"Quedan {facturas_restantes} facturas disponibles en {rango.punto.name}.",
            }
        )
    return {
        "facturas_restantes": facturas_restantes,
        "alerta_vencido": alerta_vencido,
        "alerta_pocas_facturas": alerta_pocas_facturas,
        "alerta_agotado": alerta_agotado,
        "alertas": alertas,
    }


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
    bruto = dinero(cantidad * precio)
    desc = dinero(descuento or Decimal("0.00"))
    if desc < 0:
        raise FacturaError("El descuento no puede ser negativo.")
    if desc > bruto:
        raise FacturaError("El descuento no puede superar el subtotal de la línea (100%).")
    base = bruto - desc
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
            pago=pago,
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
def abrir_rango(
    punto,
    tipo,
    serie,
    cai,
    fecha_limite,
    desde,
    hasta,
    siguiente=None,
    rango_desde=None,
    rango_hasta=None,
    correlativo_actual=None,
):
    tipo = (tipo or TipoFiscal.FACTURA).strip()
    cai = (cai or "").strip()
    if tipo not in (TipoFiscal.FACTURA, TipoFiscal.TALONARIO):
        raise FacturaError("El tipo es factura o talonario.")
    if not cai:
        raise FacturaError("El CAI es obligatorio.")
    if fecha_limite is None:
        raise FacturaError("La fecha límite de emisión es obligatoria.")

    if rango_desde not in (None, "") or rango_hasta not in (None, ""):
        if rango_desde in (None, "") or rango_hasta in (None, ""):
            raise FacturaError("Debes indicar tanto rango_desde como rango_hasta en formato XXX-XXX-XX-XXXXXXXX.")
        serie_desde, desde = parsear_numero_sar(rango_desde, campo="rango_desde")
        serie_hasta, hasta = parsear_numero_sar(rango_hasta, campo="rango_hasta")
        if serie_desde != serie_hasta:
            raise FacturaError("El prefijo SAR (XXX-XXX-XX) de rango_desde y rango_hasta debe coincidir.")
        serie = serie_desde
    else:
        serie = (serie or "").strip()
        if not serie:
            raise FacturaError("La serie y el CAI son obligatorios.")
        serie = normalizar_serie_sar(serie, strict=True)
        try:
            desde = int(desde)
            hasta = int(hasta)
        except (TypeError, ValueError) as exc:
            raise FacturaError("Indica el rango de numeración.") from exc

    if desde < 1 or hasta > 99999999:
        raise FacturaError("El rango de numeración debe estar entre 00000001 y 99999999.")
    if desde > hasta:
        raise FacturaError("El rango inicial (rango_desde) no puede ser mayor que el rango final (rango_hasta).")

    raw_corr = correlativo_actual if correlativo_actual not in (None, "") else siguiente
    if raw_corr in (None, ""):
        corr = desde
    elif isinstance(raw_corr, str) and "-" in raw_corr:
        serie_corr, corr = parsear_numero_sar(raw_corr, campo="correlativo_actual")
        if serie_corr != serie:
            raise FacturaError("El prefijo SAR de correlativo_actual debe coincidir con el del rango.")
    else:
        try:
            corr = int(raw_corr)
        except (TypeError, ValueError) as exc:
            raise FacturaError("El correlativo actual debe ser un número entero o formato SAR XXX-XXX-XX-XXXXXXXX.") from exc

    if corr < desde or corr > hasta:
        raise FacturaError("El correlativo actual debe estar dentro del rango autorizado (entre rango_desde y rango_hasta).")

    validar_sin_solapamiento_rango(punto, serie, desde, hasta)

    RangoFiscal.objects.filter(punto=punto, activo=True).update(activo=False)
    return RangoFiscal.objects.create(
        punto=punto,
        tipo=tipo,
        serie=serie,
        cai=cai,
        fecha_limite=fecha_limite,
        desde=desde,
        hasta=hasta,
        siguiente=corr,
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
    client_uuid=None,
    is_offline_sync=False,
    no_constancia_exonerada="",
    nro_orden_exenta="",
    registro_sag="",
    fecha_vencimiento=None,
    confirmar_duplicado=False,
    confirmar_venta_bajo_costo=False,
    motivo_venta_bajo_costo="",
):
    try:
        verificar_periodo_abierto(fecha, usuario, "facturacion", punto.name, "emitir_factura")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
    return run_with_sqlite_retry(
        _facturar_atomic,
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
        client_uuid=client_uuid,
        is_offline_sync=bool(is_offline_sync),
        no_constancia_exonerada=no_constancia_exonerada,
        nro_orden_exenta=nro_orden_exenta,
        registro_sag=registro_sag,
        fecha_vencimiento=fecha_vencimiento,
        confirmar_duplicado=bool(confirmar_duplicado),
        confirmar_venta_bajo_costo=bool(confirmar_venta_bajo_costo),
        motivo_venta_bajo_costo=motivo_venta_bajo_costo,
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
    client_uuid=None,
    is_offline_sync=False,
    no_constancia_exonerada="",
    nro_orden_exenta="",
    registro_sag="",
    fecha_vencimiento=None,
    confirmar_duplicado=False,
    confirmar_venta_bajo_costo=False,
    motivo_venta_bajo_costo="",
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
        .select_related("ubicacion", "producto__categoria", "producto__bodega_asignada")
        .filter(pk__in=ids_pos)
        .filter(Q(ubicacion__punto_venta=punto) | Q(ubicacion__tipo=TipoUbicacion.BODEGA_SECA))
        .order_by("id")
    }
    if set(pos_rows) != set(ids_pos):
        raise FacturaError("Esa existencia no pertenece a este punto de venta.")

    ub_punto = ubicacion_de_punto(punto)
    preparadas = []
    diferencias_offline = []
    total = Decimal("0.00")
    hoy = timezone.localdate()
    for item in lineas:
        cantidad = cantidad_de(item["cantidad"])
        if cantidad <= 0:
            raise FacturaError("La cantidad tiene que ser mayor que cero.")
        prev_global_qty = None
        prev_loc_qty = None
        if item.get("despacho_linea_id"):
            row = rows[item["despacho_linea_id"]]
            if row.despacho.punto_id != punto.id:
                raise FacturaError("Esa línea no está despachada a este punto.")
            if row.linea.fecha_vencimiento and row.linea.fecha_vencimiento < hoy:
                raise FacturaError(
                    f"El lote {row.linea.lote or 'seleccionado'} de {row.linea.producto.nombre} "
                    f"está vencido ({row.linea.fecha_vencimiento:%Y-%m-%d}) y no puede facturarse."
                )
            pendiente = row.cantidad - _facturado(row)
            if cantidad > pendiente:
                raise FacturaError("Esa cantidad ya no está pendiente de facturar.")
            producto = row.linea.producto
            ex_pos = None
            ub_linea = ub_punto
            lote_linea = row.linea.lote
        else:
            ex_pos = pos_rows[item["existencia_id"]]
            if ex_pos.fecha_vencimiento and ex_pos.fecha_vencimiento < hoy:
                raise FacturaError(
                    f"El lote {ex_pos.lote or 'seleccionado'} de {ex_pos.producto.nombre} "
                    f"está vencido ({ex_pos.fecha_vencimiento:%Y-%m-%d}) y no puede facturarse."
                )
            if cantidad > ex_pos.cantidad:
                if is_offline_sync or client_uuid is not None:
                    diferencias_offline.append((ex_pos.producto, cantidad - ex_pos.cantidad))
                else:
                    raise FacturaError(
                        f"Stock insuficiente en {punto.name} para {ex_pos.producto.nombre} "
                        f"(disponible: {ex_pos.cantidad})."
                    )
            ub_linea = ex_pos.ubicacion or ub_punto
            prev_global_qty = Existencia.objects.filter(producto=ex_pos.producto).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
            prev_loc_qty = Existencia.objects.filter(producto=ex_pos.producto, ubicacion=ub_linea).aggregate(t=Sum("cantidad"))["t"] or Decimal("0.000")
            ex_pos.cantidad -= cantidad
            ex_pos.save(update_fields=["cantidad"])
            producto = ex_pos.producto
            row = None
            lote_linea = ex_pos.lote

        if (
            (ex_pos is not None and ex_pos.ubicacion_id and ex_pos.ubicacion.tipo == TipoUbicacion.BODEGA_SECA)
            or (producto.bodega_asignada_id and producto.bodega_asignada.tipo == TipoUbicacion.BODEGA_SECA)
        ) and not es_cliente_pollolandia(cliente_bloqueado):
            raise FacturaError("Los productos de Bodega Seca solo pueden facturarse al cliente Pollolandia.")

        raw_precio_item = item.get("precio_unitario") if item.get("precio_unitario") not in (None, "") else item.get("precio")
        if raw_precio_item not in (None, ""):
            precio = dinero(raw_precio_item)
        else:
            precio = producto.precio_para(cliente_bloqueado)
        if precio <= 0:
            raise FacturaError("Ese producto no tiene precio para este cliente.")
        descuento_linea = dinero(item.get("descuento") or Decimal("0.00"))
        auditoria_precio = validar_y_auditar_precio_linea(
            producto=producto,
            cliente=cliente_bloqueado,
            precio_unitario=precio,
            cantidad=cantidad,
            descuento_linea=descuento_linea,
            es_venta_vendedor=es_usuario_vendedor(usuario),
            usuario=usuario,
            confirmar_venta_bajo_costo=confirmar_venta_bajo_costo,
            motivo_venta_bajo_costo=motivo_venta_bajo_costo,
        )
        tasa, base, imp, importe = _calcular_impuesto_linea(producto, cantidad, precio, descuento=descuento_linea)
        snap = _snapshot_linea(producto, cantidad, item)
        snap.update(
            {
                "descuento": descuento_linea,
                "tasa_impuesto": tasa,
                "base_imponible": base,
                "impuesto_monto": imp,
                **auditoria_precio,
            }
        )
        total += importe
        preparadas.append((row, ex_pos, producto, ub_linea, lote_linea, prev_global_qty, prev_loc_qty, cantidad, precio, importe, snap))
    if total <= 0:
        raise FacturaError("La factura tiene que ser mayor que cero.")

    limpios = _preparar_pagos(cliente_bloqueado, total, pagos)

    pagado_total = sum(p["monto"] for p in limpios)
    es_contado = pagado_total >= total
    cobra_efectivo = any(p["forma"] == FormaPago.EFECTIVO and p["monto"] > 0 for p in limpios)
    turno_abierto = TurnoCaja.objects.filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).order_by("-fecha_apertura").first()
    if es_contado and turno_abierto is not None and timezone.localdate(turno_abierto.fecha_apertura) < timezone.localdate():
        raise FacturaError(
            "Hay una caja abierta de un día anterior. Debe cerrarse y arquearse antes de facturar hoy."
        )
    if cobra_efectivo and turno_abierto is None:
        raise FacturaError(
            f"No hay una caja abierta en {punto.name}. Abre un turno de caja en 'Caja y CxC' antes de facturar en efectivo."
        )

    factura = Factura.objects.create(
        client_uuid=client_uuid,
        punto=punto,
        cliente=cliente_bloqueado,
        fecha=fecha,
        fecha_vencimiento=fecha_vencimiento,
        no_constancia_exonerada=(no_constancia_exonerada or "").strip()[:80],
        nro_orden_exenta=(nro_orden_exenta or "").strip()[:80],
        registro_sag=(registro_sag or "").strip()[:80],
        nota=(nota or "")[:200],
        lleva_cai=bool(lleva_cai),
        es_documento_fiscal=bool(lleva_cai),
        tipo_fiscal="" if lleva_cai else "COMPROBANTE_INTERNO",
        creado_por=usuario,
    )
    if lleva_cai:
        asignar_rango(factura, exigir_rango=True)
    if not confirmar_duplicado:
        _verificar_posible_duplicado(
            cliente_bloqueado,
            total,
            lleva_cai=bool(lleva_cai),
            client_uuid=client_uuid,
            exclude_factura_id=factura.pk,
        )
    if diferencias_offline:
        from bodega.models import AlertaStockOffline

        for prod_diff, diff_qty in diferencias_offline:
            AlertaStockOffline.objects.create(
                mensaje=(
                    f"Diferencia de stock en venta offline: {prod_diff.nombre} "
                    f"en factura {factura.codigo} (diferencia: {diff_qty})"
                ),
                producto=prod_diff,
                factura=factura,
                diferencia=diff_qty,
            )
    doc_ref = f"{factura.serie}-{factura.numero}" if factura.numero else factura.codigo
    lineas_crear = []
    alertas_precio = []
    ventas_bajo_costo = []
    ubicaciones_verificadas = set()
    for row, ex_pos, producto, ub_linea, lote_linea, prev_g, prev_l, cantidad, precio, importe, snap in preparadas:
        bajo_min = bool(snap.pop("bajo_minimo_ganancia", False))
        piso_gan = snap.pop("precio_minimo_ganancia", Decimal("0.00"))
        bajo_costo_auth = bool(snap.pop("venta_bajo_costo_autorizada", False))
        costo_ref_linea = snap.pop("costo_referencia", Decimal("0.00"))
        if bajo_min:
            alertas_precio.append((producto, snap["precio_aplicado"], piso_gan))
        if bajo_costo_auth:
            ventas_bajo_costo.append((producto, snap["precio_aplicado"], costo_ref_linea))
        _k, cu_out, ct_out = registrar_kardex_salida(
            producto=producto,
            ubicacion=ub_linea,
            cantidad=cantidad,
            tipo_movimiento=TipoKardex.VENTA,
            documento=doc_ref,
            lote=lote_linea,
            nota=f"Venta {factura.codigo} · {cliente_bloqueado.nombre}",
            usuario=usuario,
            fallback_global_qty=prev_g,
            fallback_loc_qty=prev_l,
        )
        lineas_crear.append(
            FacturaLinea(
                factura=factura,
                despacho_linea=row,
                existencia_pos=ex_pos,
                cantidad=cantidad,
                precio=precio,
                importe=importe,
                costo_unitario=cu_out,
                costo_total=ct_out,
                **snap,
            )
        )
        if ex_pos is not None and ub_linea is not None:
            ubicaciones_verificadas.add((producto.id, producto, ub_linea))
    FacturaLinea.objects.bulk_create(lineas_crear)
    for _pid, prod_v, ub_v in ubicaciones_verificadas:
        verificar_stock_minimo(
            prod_v,
            ub_v,
            origen="venta",
            referencia=doc_ref,
            usuario=usuario,
        )
    for prod_al, precio_ap, piso_gan in alertas_precio:
        registrar_auditoria(
            usuario=usuario,
            modulo="FACTURACION",
            accion="ALERTA_PRECIO_BAJO_MINIMO",
            detalle=(
                f"Facturación bajo mínimo de ganancia en {factura.codigo} ({cliente_bloqueado.nombre}): "
                f"{prod_al.nombre} a L {precio_ap:.2f} (mín. ganancia L {piso_gan:.2f})."
            ),
            referencia=doc_ref,
            monto=precio_ap,
            origen="WEB",
        )
    motivo_bc_clean = (motivo_venta_bajo_costo or "").strip()
    for prod_bc, precio_ap, costo_ref_bc in ventas_bajo_costo:
        registrar_auditoria(
            usuario=usuario,
            modulo="FACTURACION",
            accion="VENTA_BAJO_COSTO_AUTORIZADA",
            detalle=(
                f"Venta bajo costo autorizada en {factura.codigo} ({cliente_bloqueado.nombre}): "
                f"{prod_bc.nombre} a L {precio_ap:.2f} (costo ref. L {costo_ref_bc:.2f}). "
                f"Motivo: {motivo_bc_clean}"
            ),
            referencia=doc_ref,
            monto=precio_ap,
            origen="WEB",
        )
    pagos_creados = [
        Pago.objects.create(
            factura=factura,
            forma=p["forma"],
            monto=p["monto"],
            banco=p["banco"],
            cuenta_bancaria=p["cuenta_bancaria"],
            numero_cheque=p["numero_cheque"],
            banco_emisor_cheque=p["banco_emisor_cheque"],
            referencia=p["referencia"],
            creado_por=usuario,
        )
        for p in limpios
    ]
    factura = cerrar_documento(factura)
    contabilizar_factura(factura, usuario=usuario)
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
    registrar_auditoria(
        usuario=usuario,
        modulo="FACTURACION",
        accion="FACTURA_EMITIDA",
        detalle=f"Factura {doc_ref} para {cliente_bloqueado.nombre} ({factura.condicion})",
        referencia=doc_ref,
        monto=factura.total_documento,
        origen="WEB",
    )
    return factura


def abonar(
    factura,
    forma,
    monto,
    usuario,
    referencia="",
    banco="",
    desglose_entrada=None,
    desglose_salida=None,
    cuenta_bancaria=None,
    cuenta_bancaria_id=None,
    numero_cheque="",
    banco_emisor_cheque="",
):
    try:
        verificar_periodo_abierto(factura.fecha, usuario, "facturacion", factura.codigo, "registrar_abono")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
    return run_with_sqlite_retry(
        _abonar_atomic,
        factura,
        forma,
        monto,
        usuario,
        referencia,
        banco=banco,
        desglose_entrada=desglose_entrada,
        desglose_salida=desglose_salida,
        cuenta_bancaria=cuenta_bancaria,
        cuenta_bancaria_id=cuenta_bancaria_id,
        numero_cheque=numero_cheque,
        banco_emisor_cheque=banco_emisor_cheque,
    )


@transaction.atomic
def _abonar_atomic(
    factura,
    forma,
    monto,
    usuario,
    referencia="",
    banco="",
    desglose_entrada=None,
    desglose_salida=None,
    cuenta_bancaria=None,
    cuenta_bancaria_id=None,
    numero_cheque="",
    banco_emisor_cheque="",
):
    factura = Factura.objects.select_for_update().get(pk=factura.pk)
    if factura.estado != EstadoFactura.VIGENTE:
        raise FacturaError("Esta factura está anulada.")
    banco_clean, cb, num_cheque_clean, banco_emisor_clean, ref_clean = _resolver_pago_meta(
        forma,
        banco=banco,
        cuenta_bancaria=cuenta_bancaria,
        cuenta_bancaria_id=cuenta_bancaria_id,
        numero_cheque=numero_cheque,
        banco_emisor_cheque=banco_emisor_cheque,
        referencia=referencia,
    )
    monto = dinero(monto)
    if monto <= 0:
        raise FacturaError("El abono tiene que ser mayor que cero.")
    if monto > factura.saldo():
        raise FacturaError("El abono pasa el saldo.")
    if forma == FormaPago.EFECTIVO:
        turno_abierto = (
            TurnoCaja.objects.select_for_update()
            .filter(punto=factura.punto, estado=EstadoTurnoCaja.ABIERTA)
            .first()
        )
        if turno_abierto is None:
            raise FacturaError(
                f"No hay una caja abierta en {factura.punto.name}. "
                "Abre un turno de caja en 'Caja y CxC' antes de registrar abonos en efectivo."
            )
    pago = Pago.objects.create(
        factura=factura,
        forma=forma,
        banco=banco_clean,
        cuenta_bancaria=cb,
        numero_cheque=num_cheque_clean,
        banco_emisor_cheque=banco_emisor_clean,
        monto=monto,
        referencia=ref_clean,
        creado_por=usuario,
    )
    cerrar_documento(factura)
    contabilizar_cobro_cxc(pago, usuario=usuario)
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
    return run_with_sqlite_retry(_anular_atomic, factura, usuario, motivo, modo=modo)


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
    if modo == "eliminar":
        raise FacturaError(
            "Las facturas fiscales (CAI) no se pueden eliminar físicamente para proteger los correlativos SAR."
            if es_fiscal
            else NO_DELETE_TRANSACTIONAL_MSG
        )

    lineas_anular = list(
        FacturaLinea.objects.select_for_update()
        .select_related(
            "despacho_linea__linea__producto",
            "carga_linea__producto",
            "carga_linea__carga__vehiculo",
            "existencia_pos__producto",
            "existencia_pos__ubicacion",
        )
        .filter(factura=factura)
    )
    costo_revertido = Decimal("0.00")
    for linea in lineas_anular:
        _cu, ct = _revertir_linea_kardex(
            factura,
            linea,
            linea.cantidad,
            tipo_kardex=TipoKardex.ANULACION,
            documento=f"ANUL {factura.codigo}",
            nota=f"Reversión por anulación de {factura.codigo}: {motivo}",
            usuario=usuario,
        )
        costo_revertido += ct

    factura.estado = EstadoFactura.ANULADA
    factura.motivo_anulacion = motivo[:200]
    factura.anulado_por = usuario
    factura.anulado_en = timezone.now()
    factura.save(update_fields=["estado", "motivo_anulacion", "anulado_por", "anulado_en"])

    movs_efectivo = list(
        MovimientoCaja.objects.select_for_update()
        .select_related("turno")
        .filter(
            factura=factura,
            forma=FormaPago.EFECTIVO,
            tipo__in=("ingreso_venta", "abono_cxc"),
        )
        .order_by("id")
    )
    if movs_efectivo:
        egresos_previos = (
            MovimientoCaja.objects.filter(
                factura=factura,
                forma=FormaPago.EFECTIVO,
                tipo="egreso",
            ).aggregate(t=Sum("monto"))["t"]
            or Decimal("0.00")
        )
        por_turno = {}
        turnos_por_id = {}
        for mc in movs_efectivo:
            por_turno[mc.turno_id] = por_turno.get(mc.turno_id, Decimal("0.00")) + mc.monto
            turnos_por_id[mc.turno_id] = mc.turno
        remanente_egresos = egresos_previos
        turno_abierto_punto = None
        for turno_id_src, monto_ing in por_turno.items():
            if remanente_egresos > 0:
                cubierto = min(monto_ing, remanente_egresos)
                monto_ing -= cubierto
                remanente_egresos -= cubierto
            if monto_ing <= 0:
                continue
            turno_src = turnos_por_id[turno_id_src]
            if turno_src.estado == EstadoTurnoCaja.ABIERTA:
                turno_destino = turno_src
            else:
                if turno_abierto_punto is None:
                    turno_abierto_punto = (
                        TurnoCaja.objects.select_for_update()
                        .filter(punto=factura.punto, estado=EstadoTurnoCaja.ABIERTA)
                        .first()
                    )
                turno_destino = turno_abierto_punto
            if turno_destino is not None:
                MovimientoCaja.objects.create(
                    turno=turno_destino,
                    tipo="egreso",
                    forma=FormaPago.EFECTIVO,
                    monto=monto_ing,
                    factura=factura,
                    referencia=f"ANUL-{factura.codigo}",
                    nota=f"Reversión efectivo por anulación de {factura.codigo}: {motivo}"[:200],
                    creado_por=usuario,
                )

    contabilizar_anulacion_factura(factura, costo_revertido=costo_revertido, usuario=usuario)
    _marcar_cierre_revision(
        factura.fecha,
        f"Factura {'fiscal ' if es_fiscal else ''}{factura.codigo} anulada ({factura.motivo_anulacion}).",
    )
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="factura_anulada",
        referencia=factura.codigo,
        detalle=f"Factura {factura.codigo} anulada (costo revertido L {costo_revertido:.2f}). Motivo: {factura.motivo_anulacion}",
        datos_anteriores={"estado": "vigente", "total": f"{factura.total_documento:.2f}"},
        datos_nuevos={"estado": "anulada", "costo_revertido": f"{costo_revertido:.2f}", "motivo": factura.motivo_anulacion},
    )
    registrar_auditoria(
        usuario=usuario,
        modulo="FACTURACION",
        accion="FACTURA_ANULADA",
        detalle=f"Factura {factura.codigo} anulada. Motivo: {factura.motivo_anulacion}",
        referencia=factura.codigo,
        monto=factura.total_documento,
        origen="WEB",
    )
    return factura


def compensar_factura(factura, usuario, motivo, fecha_aplicacion="actual"):
    return run_with_sqlite_retry(_compensar_factura_atomic, factura, usuario, motivo, fecha_aplicacion=fecha_aplicacion)


@transaction.atomic
def _compensar_factura_atomic(factura, usuario, motivo, fecha_aplicacion="actual"):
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

    saldo_anterior = factura.saldo()
    notas_anteriores = factura.notas_total()
    preparadas = []
    total = Decimal("0.00")
    for row in (
        FacturaLinea.objects.select_for_update()
        .select_related(
            "despacho_linea__linea__producto",
            "carga_linea__producto",
            "carga_linea__carga__vehiculo",
            "existencia_pos__producto",
            "existencia_pos__ubicacion",
        )
        .filter(factura=factura)
    ):
        usado = (
            NotaCreditoLinea.objects.filter(factura_linea=row, nota__estado=EstadoNota.VIGENTE).aggregate(total=Sum("cantidad"))[
                "total"
            ]
            or Decimal("0")
        )
        disponible = row.cantidad - usado
        if disponible > 0:
            importe = dinero(row.importe) if disponible == row.cantidad else dinero(row.importe * disponible / row.cantidad)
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
    nc_lineas = []
    costo_revertido = Decimal("0.00")
    for row, cantidad, importe in preparadas:
        cu_rev, ct_rev = _revertir_linea_kardex(
            factura,
            row,
            cantidad,
            tipo_kardex=TipoKardex.COMPENSACION,
            documento=f"{nota.codigo} ({factura.codigo})",
            nota=f"Compensación {nota.codigo}: {motivo}",
            usuario=usuario,
        )
        costo_revertido += ct_rev
        nc_lineas.append(
            NotaCreditoLinea(
                nota=nota,
                factura_linea=row,
                cantidad=cantidad,
                importe=importe,
                costo_unitario=cu_rev,
                costo_total=ct_rev,
            )
        )
    NotaCreditoLinea.objects.bulk_create(nc_lineas)
    cerrar_documento(factura)
    contabilizar_nota_credito(nota, costo_revertido=costo_revertido, usuario=usuario)
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="factura_compensada",
        referencia=factura.codigo,
        detalle=(
            f"Compensación {nota.codigo} por L {total:.2f} (costo revertido L {costo_revertido:.2f}) "
            f"aplicada con fecha {fecha_nota.isoformat()}. Motivo: {motivo[:200]}"
        ),
        datos_anteriores={
            "saldo": f"{saldo_anterior:.2f}",
            "notas_total": f"{notas_anteriores:.2f}",
        },
        datos_nuevos={
            "nota_id": nota.id,
            "nota_codigo": nota.codigo,
            "fecha": fecha_nota.isoformat(),
            "total": f"{total:.2f}",
            "costo_revertido": f"{costo_revertido:.2f}",
            "saldo": f"{factura.saldo():.2f}",
        },
    )
    return nota


def emitir_nota(factura, lineas, motivo, usuario, fecha):
    return run_with_sqlite_retry(_emitir_nota_atomic, factura, lineas, motivo, usuario, fecha)


@transaction.atomic
def _emitir_nota_atomic(factura, lineas, motivo, usuario, fecha):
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
    rows = {
        row.id: row
        for row in FacturaLinea.objects.select_for_update()
        .select_related(
            "despacho_linea__linea__producto",
            "carga_linea__producto",
            "carga_linea__carga__vehiculo",
            "existencia_pos__producto",
            "existencia_pos__ubicacion",
        )
        .filter(factura=factura, pk__in=ids)
    }
    if set(rows) != set(ids):
        raise FacturaError("Esa línea no pertenece a la factura.")
    saldo_anterior = factura.saldo()
    notas_anteriores = factura.notas_total()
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
        importe = dinero(row.importe) if cantidad == row.cantidad else dinero(row.importe * cantidad / row.cantidad)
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
    nc_lineas = []
    costo_revertido = Decimal("0.00")
    for row, cantidad, importe in preparadas:
        cu_rev, ct_rev = _revertir_linea_kardex(
            factura,
            row,
            cantidad,
            tipo_kardex=TipoKardex.COMPENSACION,
            documento=f"{nota.codigo} ({factura.codigo})",
            nota=f"Nota de crédito {nota.codigo}: {motivo}",
            usuario=usuario,
        )
        costo_revertido += ct_rev
        nc_lineas.append(
            NotaCreditoLinea(
                nota=nota,
                factura_linea=row,
                cantidad=cantidad,
                importe=importe,
                costo_unitario=cu_rev,
                costo_total=ct_rev,
            )
        )
    NotaCreditoLinea.objects.bulk_create(nc_lineas)
    cerrar_documento(factura)
    contabilizar_nota_credito(nota, costo_revertido=costo_revertido, usuario=usuario)
    registrar_trazabilidad(
        usuario=usuario,
        modulo="facturacion",
        accion="nota_credito_emitida",
        referencia=nota.codigo,
        detalle=(
            f"Nota de crédito {nota.codigo} sobre {factura.codigo} por L {total:.2f} "
            f"(costo revertido L {costo_revertido:.2f}). Motivo: {motivo[:200]}"
        ),
        datos_anteriores={
            "factura": factura.codigo,
            "saldo": f"{saldo_anterior:.2f}",
            "notas_total": f"{notas_anteriores:.2f}",
        },
        datos_nuevos={
            "nota_codigo": nota.codigo,
            "total": f"{total:.2f}",
            "costo_revertido": f"{costo_revertido:.2f}",
            "saldo": f"{factura.saldo():.2f}",
        },
    )
    return nota


def facturar_ruta(
    cliente,
    fecha,
    lineas,
    pagos,
    usuario,
    lleva_cai=False,
    no_constancia_exonerada="",
    nro_orden_exenta="",
    registro_sag="",
    fecha_vencimiento=None,
    client_uuid=None,
    confirmar_duplicado=False,
    confirmar_venta_bajo_costo=False,
    motivo_venta_bajo_costo="",
):
    return run_with_sqlite_retry(
        _facturar_ruta_atomic,
        cliente,
        fecha,
        lineas,
        pagos,
        usuario,
        lleva_cai=lleva_cai,
        no_constancia_exonerada=no_constancia_exonerada,
        nro_orden_exenta=nro_orden_exenta,
        registro_sag=registro_sag,
        fecha_vencimiento=fecha_vencimiento,
        client_uuid=client_uuid,
        confirmar_duplicado=bool(confirmar_duplicado),
        confirmar_venta_bajo_costo=bool(confirmar_venta_bajo_costo),
        motivo_venta_bajo_costo=motivo_venta_bajo_costo,
    )


@transaction.atomic
def _facturar_ruta_atomic(
    cliente,
    fecha,
    lineas,
    pagos,
    usuario,
    lleva_cai=False,
    no_constancia_exonerada="",
    nro_orden_exenta="",
    registro_sag="",
    fecha_vencimiento=None,
    client_uuid=None,
    confirmar_duplicado=False,
    confirmar_venta_bajo_costo=False,
    motivo_venta_bajo_costo="",
):
    try:
        verificar_periodo_abierto(fecha, usuario, "facturacion", "Ruta", "emitir_factura_ruta")
    except PeriodoCerradoError as exc:
        raise FacturaError(exc.message) from exc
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
        if producto.bodega_asignada_id and producto.bodega_asignada.tipo == TipoUbicacion.BODEGA_SECA and not es_cliente_pollolandia(cliente_bloqueado):
            raise FacturaError("Los productos de Bodega Seca solo pueden facturarse al cliente Pollolandia.")
        raw_precio_item = item.get("precio_unitario") if item.get("precio_unitario") not in (None, "") else item.get("precio")
        if raw_precio_item not in (None, ""):
            precio = dinero(raw_precio_item)
        else:
            precio = producto.precio_para(cliente_bloqueado)
        if precio <= 0:
            raise FacturaError("Ese producto no tiene precio para este cliente.")
        descuento_linea = dinero(item.get("descuento") or Decimal("0.00"))
        auditoria_precio = validar_y_auditar_precio_linea(
            producto=producto,
            cliente=cliente_bloqueado,
            precio_unitario=precio,
            cantidad=cantidad,
            descuento_linea=descuento_linea,
            es_venta_vendedor=True,
            usuario=usuario,
            confirmar_venta_bajo_costo=confirmar_venta_bajo_costo,
            motivo_venta_bajo_costo=motivo_venta_bajo_costo,
        )
        tasa, base, imp, importe = _calcular_impuesto_linea(producto, cantidad, precio, descuento=descuento_linea)
        snap = _snapshot_linea(producto, cantidad, item)
        snap.update(
            {
                "descuento": descuento_linea,
                "tasa_impuesto": tasa,
                "base_imponible": base,
                "impuesto_monto": imp,
                **auditoria_precio,
            }
        )
        total += importe
        preparadas.append((row, cantidad, precio, importe, snap))
    if total <= 0:
        raise FacturaError("La factura tiene que ser mayor que cero.")
    limpios = _preparar_pagos(cliente_bloqueado, total, pagos)

    punto = cliente_bloqueado.punto
    pagado_total = sum(p["monto"] for p in limpios)
    es_contado = pagado_total >= total
    cobra_efectivo = any(p["forma"] == FormaPago.EFECTIVO and p["monto"] > 0 for p in limpios)
    turno_abierto = TurnoCaja.objects.filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA).order_by("-fecha_apertura").first()
    if es_contado and turno_abierto is not None and timezone.localdate(turno_abierto.fecha_apertura) < timezone.localdate():
        raise FacturaError(
            "Hay una caja abierta de un día anterior. Debe cerrarse y arquearse antes de facturar hoy."
        )
    if cobra_efectivo and turno_abierto is None:
        raise FacturaError(
            f"No hay una caja abierta en {punto.name}. Abre un turno de caja en 'Caja y CxC' antes de facturar en efectivo."
        )
    factura = Factura.objects.create(
        client_uuid=client_uuid,
        punto=punto,
        cliente=cliente_bloqueado,
        canal=CanalFactura.RUTA,
        vehiculo=carga.vehiculo,
        fecha=fecha,
        fecha_vencimiento=fecha_vencimiento,
        no_constancia_exonerada=(no_constancia_exonerada or "").strip()[:80],
        nro_orden_exenta=(nro_orden_exenta or "").strip()[:80],
        registro_sag=(registro_sag or "").strip()[:80],
        nota="",
        lleva_cai=bool(lleva_cai),
        es_documento_fiscal=bool(lleva_cai),
        tipo_fiscal="" if lleva_cai else "COMPROBANTE_INTERNO",
        creado_por=usuario,
    )
    if lleva_cai:
        asignar_rango(factura, exigir_rango=True)
    if not confirmar_duplicado:
        _verificar_posible_duplicado(
            cliente_bloqueado,
            total,
            lleva_cai=bool(lleva_cai),
            client_uuid=client_uuid,
            exclude_factura_id=factura.pk,
        )
    doc_ref = f"{factura.serie}-{factura.numero}" if factura.numero else factura.codigo
    ub_veh = ubicacion_de_vehiculo(carga.vehiculo)
    lineas_ruta = []
    alertas_precio_ruta = []
    ventas_bajo_costo_ruta = []
    for row, cantidad, precio, importe, snap in preparadas:
        bajo_min = bool(snap.pop("bajo_minimo_ganancia", False))
        piso_gan = snap.pop("precio_minimo_ganancia", Decimal("0.00"))
        bajo_costo_auth = bool(snap.pop("venta_bajo_costo_autorizada", False))
        costo_ref_linea = snap.pop("costo_referencia", Decimal("0.00"))
        if bajo_min:
            alertas_precio_ruta.append((row.producto, snap["precio_aplicado"], piso_gan))
        if bajo_costo_auth:
            ventas_bajo_costo_ruta.append((row.producto, snap["precio_aplicado"], costo_ref_linea))
        _k, cu_out, ct_out = registrar_kardex_salida(
            producto=row.producto,
            ubicacion=ub_veh,
            cantidad=cantidad,
            tipo_movimiento=TipoKardex.VENTA,
            documento=doc_ref,
            lote=row.lote,
            nota=f"Venta en ruta {factura.codigo} · {cliente_bloqueado.nombre}",
            usuario=usuario,
        )
        lineas_ruta.append(
            FacturaLinea(
                factura=factura,
                carga_linea=row,
                cantidad=cantidad,
                precio=precio,
                importe=importe,
                costo_unitario=cu_out,
                costo_total=ct_out,
                **snap,
            )
        )
    FacturaLinea.objects.bulk_create(lineas_ruta)
    for prod_al, precio_ap, piso_gan in alertas_precio_ruta:
        registrar_auditoria(
            usuario=usuario,
            modulo="FACTURACION",
            accion="ALERTA_PRECIO_BAJO_MINIMO",
            detalle=(
                f"Facturación en ruta bajo mínimo de ganancia en {factura.codigo} ({cliente_bloqueado.nombre}): "
                f"{prod_al.nombre} a L {precio_ap:.2f} (mín. ganancia L {piso_gan:.2f})."
            ),
            referencia=doc_ref,
            monto=precio_ap,
            origen="ANDROID",
        )
    motivo_bc_ruta = (motivo_venta_bajo_costo or "").strip()
    for prod_bc, precio_ap, costo_ref_bc in ventas_bajo_costo_ruta:
        registrar_auditoria(
            usuario=usuario,
            modulo="FACTURACION",
            accion="VENTA_BAJO_COSTO_AUTORIZADA",
            detalle=(
                f"Venta en ruta bajo costo autorizada en {factura.codigo} ({cliente_bloqueado.nombre}): "
                f"{prod_bc.nombre} a L {precio_ap:.2f} (costo ref. L {costo_ref_bc:.2f}). "
                f"Motivo: {motivo_bc_ruta}"
            ),
            referencia=doc_ref,
            monto=precio_ap,
            origen="WEB",
        )
    pagos_creados = [
        Pago.objects.create(
            factura=factura,
            forma=p["forma"],
            monto=p["monto"],
            banco=p["banco"],
            cuenta_bancaria=p["cuenta_bancaria"],
            numero_cheque=p["numero_cheque"],
            banco_emisor_cheque=p["banco_emisor_cheque"],
            referencia=p["referencia"],
            creado_por=usuario,
        )
        for p in limpios
    ]
    factura = cerrar_documento(factura)
    contabilizar_factura(factura, usuario=usuario)
    _registrar_en_caja_abierta(
        factura,
        pagos_creados,
        "ingreso_venta",
        usuario,
    )
    return factura
