import uuid
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria, verificar_no_duplicado
from accounts.permissions import require_access
from clientes.models import Cliente, PuntoVenta
from distribucion.models import Carga, DespachoLinea, Vehiculo
from distribucion.serializers import VehiculoSerializer

from libros.models import EmpresaFiscal

from .billetes import alertas_sencillo_turno, normalizar_desglose
from .models import (
    DENOMINACIONES_BILLETES,
    CanalFactura,
    ConfiguracionFiscalEmisor,
    EstadoFactura,
    EstadoNota,
    EstadoTurnoCaja,
    Factura,
    RangoFiscal,
    TipoFiscal,
    TurnoCaja,
)
from .services import (
    FacturaError,
    PosibleDuplicadoError,
    _facturado,
    abrir_rango,
    abonar,
    alertas_rango_fiscal,
    anular,
    compensar_factura,
    emitir_nota,
    en_camion,
    facturar,
    facturar_ruta,
    saldos_de,
)


def _origen(line):
    if line.despacho_linea_id:
        return line.despacho_linea.linea
    if line.carga_linea_id:
        return line.carga_linea
    return line.existencia_pos


def _parse_pagos_payload(pagos):
    limpios = []
    for pago in pagos:
        if not isinstance(pago, dict):
            raise ValidationError({"monto": "Indica el pago."})
        limpios.append(
            {
                "forma": pago.get("forma"),
                "monto": _decimal(pago.get("monto"), "monto", "Indica el pago."),
                "referencia": pago.get("referencia") or "",
                "banco": pago.get("banco") or "",
                "cuenta_bancaria_id": pago.get("cuenta_bancaria_id") or pago.get("cuenta_bancaria"),
                "numero_cheque": pago.get("numero_cheque") or "",
                "banco_emisor_cheque": pago.get("banco_emisor_cheque") or "",
            }
        )
    return limpios


def _rango(rango):
    alert_data = alertas_rango_fiscal(rango)
    return {
        "id": rango.id,
        "punto_id": rango.punto_id,
        "punto_codigo": rango.punto.code if rango.punto_id else "",
        "punto_nombre": rango.punto.name if rango.punto_id else "",
        "tipo": rango.tipo,
        "serie": rango.serie,
        "cai": rango.cai,
        "fecha_limite": rango.fecha_limite.isoformat() if rango.fecha_limite else None,
        "fecha_limite_emision": rango.fecha_limite.isoformat() if rango.fecha_limite else None,
        "desde": rango.desde,
        "hasta": rango.hasta,
        "siguiente": rango.siguiente,
        "rango_desde": rango.rango_desde,
        "rango_hasta": rango.rango_hasta,
        "correlativo_actual": rango.correlativo_actual,
        "correlativo_actual_formateado": rango.correlativo_actual_formateado,
        "activo": rango.activo,
        **alert_data,
    }


def _emisor_dict(emisor):
    return {
        "id": emisor.id,
        "nombre_emisor": emisor.nombre_emisor,
        "nombre_comercial": emisor.nombre_comercial,
        "propietario": emisor.propietario,
        "direccion": emisor.direccion,
        "telefono": emisor.telefono,
        "rtn": emisor.rtn,
        "correo": emisor.correo,
        "actualizado_en": emisor.actualizado_en.isoformat() if emisor.actualizado_en else None,
    }


def _es_gerencia_o_admin(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia"))


def _cliente_zona_label(codigo):
    if not codigo:
        return ""
    from clientes.models import Zona, ZonaCliente

    z = Zona.objects.filter(codigo=codigo).only("nombre").first()
    if z:
        return z.nombre
    return dict(ZonaCliente.choices).get(codigo, codigo)


def _cliente_ruta_label(codigo):
    if not codigo:
        return ""
    from clientes.models import RutaCliente
    from distribucion.models import Ruta

    r = Ruta.objects.filter(codigo=codigo).only("nombre").first()
    if r:
        return r.nombre
    return dict(RutaCliente.choices).get(codigo, codigo)


def _factura(factura):
    acreditado = {}
    for nota in factura.notas.all():
        if nota.estado != EstadoNota.VIGENTE:
            continue
        for line in nota.lineas.all():
            acreditado[line.factura_linea_id] = acreditado.get(line.factura_linea_id, Decimal("0")) + line.cantidad
    rango_desde = ""
    rango_hasta = ""
    if factura.lleva_cai and factura.serie:
        rango_obj = RangoFiscal.objects.filter(punto_id=factura.punto_id, serie=factura.serie).order_by("-id").first()
        if rango_obj:
            rango_desde = f"{rango_obj.serie}-{rango_obj.desde:08d}"
            rango_hasta = f"{rango_obj.serie}-{rango_obj.hasta:08d}"
    return {
        "id": factura.id,
        "codigo": factura.codigo,
        "canal": factura.canal,
        "origen": factura.origen,
        "estado_sincronizacion": factura.estado_sincronizacion,
        "es_documento_fiscal": factura.es_documento_fiscal,
        "lleva_cai": factura.lleva_cai,
        "mobile_uuid": str(factura.mobile_uuid) if factura.mobile_uuid else None,
        "emitida_local_en": factura.emitida_local_en.isoformat() if factura.emitida_local_en else None,
        "secuencia_local": factura.secuencia_local,
        "vehiculo_nombre": factura.vehiculo.nombre if factura.vehiculo_id else "",
        "vendedor_nombre": (
            (factura.creado_por.get_full_name().strip() or factura.creado_por.username)
            if factura.creado_por_id
            else ""
        ),
        "ruta_label": _cliente_ruta_label(factura.cliente.ruta) if factura.cliente_id else "",
        "fecha": factura.fecha,
        "fecha_vencimiento": factura.fecha_vencimiento,
        "estado": factura.estado,
        "rtn": factura.rtn,
        "tipo_fiscal": factura.tipo_fiscal,
        "serie": factura.serie,
        "numero": factura.numero,
        "cai": factura.cai,
        "fecha_limite": factura.fecha_limite,
        "no_constancia_exonerada": factura.no_constancia_exonerada,
        "nro_orden_exenta": factura.nro_orden_exenta,
        "registro_sag": factura.registro_sag,
        "rango_desde": rango_desde,
        "rango_hasta": rango_hasta,
        "condicion": factura.condicion,
        "forma_pago": factura.forma_pago,
        "exenta": factura.exenta,
        "descuento": factura.descuento,
        "gravada_15": factura.gravada_15,
        "isv_15": factura.isv_15,
        "gravada_18": factura.gravada_18,
        "isv_18": factura.isv_18,
        "total_documento": factura.total_documento,
        "motivo_anulacion": factura.motivo_anulacion,
        "anulado_en": factura.anulado_en,
        "cliente": (
            {
                "id": factura.cliente_id,
                "nombre": factura.cliente.nombre or "",
                "rtn": factura.cliente.rtn or "",
                "codigo": factura.cliente.codigo or "",
                "direccion": factura.cliente.direccion or "",
                "telefono": factura.cliente.telefono or "",
                "zona": _cliente_zona_label(factura.cliente.zona),
            }
            if factura.cliente_id
            else {
                "id": None,
                "nombre": "-",
                "rtn": "",
                "codigo": "",
                "direccion": "",
                "telefono": "",
                "zona": "",
            }
        ),
        "punto": (
            {"id": factura.punto_id, "name": factura.punto.name}
            if factura.punto_id
            else {"id": None, "name": "-"}
        ),
        "total": factura.total(),
        "pagado": factura.pagado(),
        "saldo": factura.saldo(),
        "lineas": [
            {
                "id": line.id,
                "codigo_articulo": line.codigo_articulo,
                "producto_nombre": line.descripcion or _origen(line).producto.nombre,
                "categoria_nombre": line.categoria_nombre,
                "lote": _origen(line).lote,
                "unidad": _origen(line).producto.unidad,
                "unidad_medida": line.unidad_medida or ("LB" if _origen(line).producto.unidad == "libra" else "UN"),
                "cantidad": line.cantidad,
                "unidades": line.unidades,
                "libras": line.libras,
                "acreditado": acreditado.get(line.id, Decimal("0")),
                "precio": line.precio,
                "precio_base": _origen(line).producto.precio_base,
                "precio_lista": line.precio_lista or _origen(line).producto.precio_base,
                "precio_aplicado": line.precio_aplicado or line.precio,
                "descuento_unitario": line.descuento_unitario,
                "descuento_total": line.descuento_total,
                "tipo_precio": line.tipo_precio,
                "uso_precio_especial": line.uso_precio_especial,
                "uso_descuento_manual": line.uso_descuento_manual,
                "descuento": line.descuento,
                "tasa_impuesto": line.tasa_impuesto,
                "base_imponible": line.base_imponible,
                "impuesto_monto": line.impuesto_monto,
                "importe": line.importe,
            }
            for line in factura.lineas.all()
        ],
        "pagos": [
            {
                "id": pago.id,
                "forma": pago.forma,
                "banco": pago.banco,
                "cuenta_bancaria_id": pago.cuenta_bancaria_id,
                "cuenta_bancaria_nombre": pago.cuenta_bancaria.nombre if pago.cuenta_bancaria_id else "",
                "numero_recibo": pago.numero_recibo,
                "numero_cheque": pago.numero_cheque,
                "banco_emisor_cheque": pago.banco_emisor_cheque,
                "monto": pago.monto,
                "referencia": pago.referencia,
                "creado_en": pago.creado_en,
            }
            for pago in factura.pagos.all()
        ],
        "notas": [
            {
                "id": nota.id,
                "codigo": nota.codigo,
                "fecha": nota.fecha,
                "motivo": nota.motivo,
                "total": nota.total,
                "lineas": [
                    {"factura_linea_id": line.factura_linea_id, "cantidad": line.cantidad, "importe": line.importe}
                    for line in nota.lineas.all()
                ],
            }
            for nota in factura.notas.all()
            if nota.estado == EstadoNota.VIGENTE
        ],
    }


def _facturas_de(punto):
    queryset = (
        Factura.objects.filter(punto=punto, canal="pdv")
        .select_related("cliente", "punto")
        .prefetch_related(
            "lineas__despacho_linea__linea__producto",
            "lineas__carga_linea__producto",
            "lineas__existencia_pos__producto",
            "pagos__cuenta_bancaria",
            "notas__lineas",
        )
        .order_by("-id")[:25]
    )
    return [_factura(factura) for factura in queryset]


def _codigos_barra_producto(producto):
    codigos = [cb.codigo for cb in producto.codigos_barra.all() if cb.activo]
    principal = (producto.codigo_barra or "").strip()
    if principal and principal not in codigos:
        codigos.insert(0, principal)
    return codigos


def _pendientes(punto, cliente):
    rows = (
        DespachoLinea.objects.filter(despacho__punto=punto)
        .select_related("linea__producto", "despacho__carga__vehiculo")
        .prefetch_related("linea__producto__codigos_barra")
        .order_by("despacho__carga__fecha", "id")
    )
    pendientes = []
    for row in rows:
        usado = _facturado(row)
        queda = row.cantidad - usado
        if queda <= 0:
            continue
        prod = row.linea.producto
        precio = prod.precio_para(cliente) if cliente is not None else None
        pendientes.append(
            {
                "id": row.id,
                "key": f"desp-{row.id}",
                "origen_tipo": "despacho",
                "despacho_linea_id": row.id,
                "existencia_id": None,
                "punto_id": punto.id,
                "punto_name": punto.name,
                "codigo_articulo": prod.codigo or "",
                "codigo_barra": prod.codigo_barra or "",
                "codigos_barra": _codigos_barra_producto(prod),
                "producto_nombre": prod.nombre,
                "categoria_nombre": row.linea.producto.categoria.nombre if row.linea.producto.categoria_id else "",
                "unidad": row.linea.producto.unidad,
                "unidad_medida": "LB" if row.linea.producto.unidad == "libra" else "UN",
                "lote": row.linea.lote,
                "fecha_vencimiento": row.linea.fecha_vencimiento,
                "vehiculo_nombre": row.despacho.carga.vehiculo.nombre,
                "fecha": row.despacho.carga.fecha,
                "despachado": row.cantidad,
                "facturado": usado,
                "pendiente": queda,
                "precio": precio,
                "precio_base": row.linea.producto.precio_base,
                "tipo_impuesto": row.linea.producto.tipo_impuesto,
                "tasa_impuesto": f"{row.linea.producto.tasa_impuesto:.2f}",
            }
        )

    from bodega.models import Existencia, TipoUbicacion

    pos_stock = (
        Existencia.objects.filter(
            Q(ubicacion__punto_venta=punto) | Q(ubicacion__tipo=TipoUbicacion.BODEGA_SECA),
            cantidad__gt=0,
        )
        .select_related("producto__categoria", "ubicacion")
        .prefetch_related("producto__codigos_barra")
        .order_by("producto__nombre", "fecha_vencimiento")
    )
    for ex in pos_stock:
        precio = ex.producto.precio_para(cliente) if cliente is not None else None
        es_bodega_seca = bool(ex.ubicacion_id and ex.ubicacion.tipo == TipoUbicacion.BODEGA_SECA)
        pendientes.append(
            {
                "id": ex.id,
                "key": f"pos-{ex.id}",
                "origen_tipo": "pos",
                "despacho_linea_id": None,
                "existencia_id": ex.id,
                "punto_id": punto.id,
                "punto_name": punto.name,
                "ubicacion_id": ex.ubicacion_id,
                "ubicacion_nombre": ex.ubicacion.nombre if ex.ubicacion_id else "",
                "ubicacion_tipo": ex.ubicacion.tipo if ex.ubicacion_id else "",
                "solo_pollolandia": es_bodega_seca,
                "codigo_articulo": ex.producto.codigo or "",
                "codigo_barra": ex.producto.codigo_barra or "",
                "codigos_barra": _codigos_barra_producto(ex.producto),
                "producto_nombre": ex.producto.nombre,
                "categoria_nombre": ex.producto.categoria.nombre if ex.producto.categoria_id else "",
                "unidad": ex.producto.unidad,
                "unidad_medida": "LB" if ex.producto.unidad == "libra" else "UN",
                "lote": ex.lote,
                "fecha_vencimiento": ex.fecha_vencimiento,
                "vehiculo_nombre": "Bodega Seca (Solo Pollolandia)" if es_bodega_seca else "Traslado directo desde Bodega",
                "fecha": timezone.localdate(),
                "despachado": ex.cantidad,
                "facturado": Decimal("0"),
                "pendiente": ex.cantidad,
                "precio": precio,
                "precio_base": ex.producto.precio_base,
                "precio_minimo_ganancia": ex.producto.precio_minimo_ganancia_efectivo,
                "tipo_impuesto": ex.producto.tipo_impuesto,
                "tasa_impuesto": f"{ex.producto.tasa_impuesto:.2f}",
            }
        )
    return pendientes


def _es_consumidor_final(cliente):
    return (cliente.rtn or "").strip() == "00000000000000" or (cliente.nombre or "").strip().upper() == "CONSUMIDOR FINAL"


def _caja_abierta_resumen(punto):
    turno = (
        TurnoCaja.objects.filter(punto=punto, estado=EstadoTurnoCaja.ABIERTA)
        .select_related("punto", "usuario_apertura")
        .prefetch_related("movimientos")
        .first()
    )
    if turno is None:
        return None
    alertas = alertas_sencillo_turno(turno)
    return {
        "id": turno.id,
        "punto_id": turno.punto_id,
        "punto_nombre": turno.punto.name,
        "usuario_apertura": turno.usuario_apertura.get_full_name().strip() or turno.usuario_apertura.username,
        "fecha_apertura": turno.fecha_apertura.isoformat(),
        "desglose_actual": normalizar_desglose(turno.desglose_actual),
        "alertas_sencillo": alertas,
        "tiene_alerta_sencillo": len(alertas) > 0,
    }


def _dia(punto_id, cliente_id):
    payload = {
        "puntos": [{"id": point.id, "code": point.code, "name": point.name} for point in PuntoVenta.objects.filter(activo=True)],
        "clientes": [],
        "pendientes": [],
        "facturas": [],
        "empresa": "",
        "rangos": [],
        "cuenta": None,
        "caja_abierta": None,
        "denominaciones": list(DENOMINACIONES_BILLETES),
    }
    company = EmpresaFiscal.objects.order_by("id").first()
    payload["empresa"] = company.razon_social if company and company.razon_social else "Distribuidora Pollo Rey"
    if not punto_id:
        return payload
    punto = get_object_or_404(PuntoVenta, pk=punto_id)
    clientes = Cliente.objects.filter(punto=punto, activo=True).order_by("nombre")
    payload["clientes"] = [
        {
            "id": item.id,
            "nombre": item.nombre,
            "rtn": item.rtn,
            "es_consumidor_final": _es_consumidor_final(item),
            "credito_habilitado": False if _es_consumidor_final(item) else item.credito_habilitado,
            "limite_credito": None if _es_consumidor_final(item) else item.limite_credito,
            "credito_usado": saldos_de(item),
        }
        for item in clientes
    ]
    cliente = Cliente.objects.filter(pk=cliente_id, activo=True).first() if cliente_id else None
    payload["pendientes"] = _pendientes(punto, cliente)
    payload["facturas"] = _facturas_de(punto)
    payload["rangos"] = [_rango(rango) for rango in RangoFiscal.objects.filter(punto=punto)]
    payload["caja_abierta"] = _caja_abierta_resumen(punto)
    if cliente is not None:
        vigentes = Factura.objects.filter(cliente=cliente, estado=EstadoFactura.VIGENTE)
        es_cf = _es_consumidor_final(cliente)
        payload["cuenta"] = {
            "facturas": vigentes.count(),
            "saldo": saldos_de(cliente),
            "limite": None if es_cf else cliente.limite_credito,
            "credito_habilitado": False if es_cf else cliente.credito_habilitado,
        }
    return payload


def _fecha(value):
    if not value:
        return timezone.localdate()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ValidationError({"fecha": "Indica la fecha."}) from exc


def _fecha_opcional(value, field="fecha_vencimiento"):
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ValidationError({field: f"Fecha inválida en {field} (use YYYY-MM-DD)."}) from exc


def _decimal(value, field, message):
    try:
        return Decimal(str(value))
    except Exception as exc:
        raise ValidationError({field: message}) from exc


class FacturaListCreateView(APIView):
    permission_classes = [IsAuthenticated, require_access("facturacion.pdv")]

    def get(self, request):
        from accounts.permissions import filtrar_queryset_por_punto_venta, validar_acceso_punto_venta

        punto_param = request.query_params.get("punto")
        if punto_param and str(punto_param).isdigit():
            validar_acceso_punto_venta(request.user, int(punto_param), operar=False)
        data = _dia(punto_param, request.query_params.get("cliente"))
        allowed_ids = set(
            filtrar_queryset_por_punto_venta(PuntoVenta.objects.filter(activo=True), request.user, "id")
            .values_list("id", flat=True)
        )
        data["puntos"] = [p for p in data["puntos"] if p["id"] in allowed_ids]
        return Response(data)

    def post(self, request):
        if not request.user.has_access("facturacion.pdv", "operate"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        client_uuid = _parse_client_uuid(request.data.get("client_uuid"))
        is_offline_sync = bool(request.data.get("is_offline_sync", False))
        confirmar_duplicado = bool(request.data.get("confirmar_duplicado", False))
        confirmar_venta_bajo_costo = bool(request.data.get("confirmar_venta_bajo_costo", False))
        motivo_venta_bajo_costo = (
            request.data.get("motivo_venta_bajo_costo")
            or request.data.get("motivo_bajo_costo")
            or ""
        ).strip()
        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        from accounts.permissions import validar_acceso_punto_venta

        validar_acceso_punto_venta(request.user, punto.id, operar=True)
        cliente = get_object_or_404(Cliente, pk=request.data.get("cliente_id"))
        if client_uuid is not None:
            existing = Factura.objects.filter(client_uuid=client_uuid).first()
            if existing is not None:
                return Response(
                    _dia(punto.id, cliente.id) | {"factura_id": existing.id, "idempotent": True},
                    status=status.HTTP_200_OK,
                )
        crudas = request.data.get("lineas")
        pagos = request.data.get("pagos") or []
        if not isinstance(crudas, list) or not isinstance(pagos, list):
            raise ValidationError({"lineas": "Indica los productos y los pagos."})
        lineas = []
        for item in crudas:
            if not isinstance(item, dict):
                raise ValidationError({"lineas": "Indica los productos y los pagos."})
            desp_id = item.get("despacho_linea_id")
            ex_id = item.get("existencia_id")
            if desp_id is not None:
                try:
                    desp_id = int(desp_id)
                except (TypeError, ValueError) as exc:
                    raise ValidationError({"despacho_linea_id": "Indica el producto despachado."}) from exc
            elif ex_id is not None:
                try:
                    ex_id = int(ex_id)
                except (TypeError, ValueError) as exc:
                    raise ValidationError({"existencia_id": "Indica la existencia del punto."}) from exc
            else:
                raise ValidationError({"lineas": "Cada línea debe indicar despacho_linea_id o existencia_id."})
            line_payload = {
                "despacho_linea_id": desp_id,
                "existencia_id": ex_id,
                "cantidad": _decimal(item.get("cantidad"), "cantidad", "Indica una cantidad."),
                "unidades": item.get("unidades"),
                "libras": item.get("libras"),
            }
            if item.get("precio_unitario") not in (None, ""):
                line_payload["precio_unitario"] = _decimal(item.get("precio_unitario"), "precio_unitario", "Indica un precio válido.")
            elif item.get("precio") not in (None, ""):
                line_payload["precio_unitario"] = _decimal(item.get("precio"), "precio", "Indica un precio válido.")
            if item.get("descuento") not in (None, ""):
                line_payload["descuento"] = _decimal(item.get("descuento"), "descuento", "Indica un descuento válido.")
            lineas.append(line_payload)
        limpios = _parse_pagos_payload(pagos)
        try:
            factura = facturar(
                punto,
                cliente,
                _fecha(request.data.get("fecha")),
                lineas,
                limpios,
                request.user,
                request.data.get("nota") or "",
                lleva_cai=bool(request.data.get("lleva_cai", False)),
                desglose_entrada=request.data.get("desglose_entrada"),
                desglose_salida=request.data.get("desglose_salida"),
                client_uuid=client_uuid,
                is_offline_sync=is_offline_sync,
                no_constancia_exonerada=request.data.get("no_constancia_exonerada") or "",
                nro_orden_exenta=request.data.get("nro_orden_exenta") or "",
                registro_sag=request.data.get("registro_sag") or "",
                fecha_vencimiento=_fecha_opcional(request.data.get("fecha_vencimiento"), "fecha_vencimiento"),
                confirmar_duplicado=confirmar_duplicado,
                confirmar_venta_bajo_costo=confirmar_venta_bajo_costo,
                motivo_venta_bajo_costo=motivo_venta_bajo_costo,
            )
        except IntegrityError as exc:
            if client_uuid is not None:
                existing = Factura.objects.filter(client_uuid=client_uuid).first()
                if existing is not None:
                    return Response(
                        _dia(punto.id, cliente.id) | {"factura_id": existing.id, "idempotent": True},
                        status=status.HTTP_200_OK,
                    )
            raise ValidationError({"detail": "Conflicto de integridad al registrar la factura."}) from exc
        except PosibleDuplicadoError:
            return _posible_duplicado_response()
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        return Response(_dia(punto.id, cliente.id) | {"factura_id": factura.id}, status=status.HTTP_201_CREATED)


class ConsumidorFinalView(APIView):
    permission_classes = [IsAuthenticated, require_access("facturacion.pdv", "operate")]

    def post(self, request):
        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        cliente = (
            Cliente.objects.filter(punto=punto, rtn="00000000000000").order_by("id").first()
            or Cliente.objects.filter(punto=punto, nombre__iexact="CONSUMIDOR FINAL").order_by("id").first()
        )
        if cliente is None:
            cliente = Cliente.objects.create(
                punto=punto,
                nombre="CONSUMIDOR FINAL",
                rtn="00000000000000",
                credito_habilitado=False,
                limite_credito=None,
                activo=True,
                notas="Ficha genérica del sistema para ventas de contado sin registro de comprador.",
                creado_por=request.user,
            )
        elif not cliente.activo or cliente.credito_habilitado or cliente.rtn != "00000000000000":
            cliente.activo = True
            cliente.rtn = "00000000000000"
            cliente.credito_habilitado = False
            cliente.limite_credito = None
            cliente.save(update_fields=["activo", "rtn", "credito_habilitado", "limite_credito"])
        return Response(
            _dia(punto.id, cliente.id) | {"consumidor_final_id": cliente.id},
            status=status.HTTP_200_OK,
        )


class FacturaAbonoView(APIView):
    permission_classes = [IsAuthenticated, require_access("facturacion.pdv", "operate")]

    def post(self, request, factura_id):
        factura = get_object_or_404(Factura.objects.select_related("punto", "cliente"), pk=factura_id)
        pagos_list = request.data.get("pagos")
        idem = request.headers.get("Idempotency-Key") or request.data.get("idempotency_key") or ""
        if isinstance(pagos_list, list) and len(pagos_list) > 0:
            firma = "|".join(f"{p.get('forma')}:{p.get('monto')}" for p in pagos_list)
        else:
            firma = f"{factura_id}:{request.data.get('forma')}:{request.data.get('monto')}"
        verificar_no_duplicado(
            scope="cxc_abono",
            usuario_id=request.user.id,
            firma=firma,
            idempotency_key=str(idem),
        )
        try:
            if isinstance(pagos_list, list) and len(pagos_list) > 0:
                with transaction.atomic():
                    total_abonado = Decimal("0.00")
                    for p in pagos_list:
                        monto_p = _decimal(p.get("monto"), "monto", "Indica el abono.")
                        total_abonado += monto_p
                        abonar(
                            factura,
                            p.get("forma"),
                            monto_p,
                            request.user,
                            p.get("referencia") or "",
                            banco=p.get("banco") or "",
                            desglose_entrada=request.data.get("desglose_entrada") if p.get("forma") == "efectivo" else None,
                            desglose_salida=request.data.get("desglose_salida") if p.get("forma") == "efectivo" else None,
                            cuenta_bancaria_id=p.get("cuenta_bancaria_id") or p.get("cuenta_bancaria"),
                            numero_cheque=p.get("numero_cheque") or "",
                            banco_emisor_cheque=p.get("banco_emisor_cheque") or "",
                        )
                    registrar_auditoria(
                        usuario=request.user,
                        modulo="CXC",
                        accion="ABONO_CXC",
                        detalle=f"Abono múltiple a factura {factura.codigo} ({factura.cliente.nombre}).",
                        referencia=factura.codigo,
                        monto=total_abonado,
                        origen="WEB",
                    )
            else:
                monto_u = _decimal(request.data.get("monto"), "monto", "Indica el abono.")
                abonar(
                    factura,
                    request.data.get("forma"),
                    monto_u,
                    request.user,
                    request.data.get("referencia") or "",
                    banco=request.data.get("banco") or "",
                    desglose_entrada=request.data.get("desglose_entrada"),
                    desglose_salida=request.data.get("desglose_salida"),
                    cuenta_bancaria_id=request.data.get("cuenta_bancaria_id") or request.data.get("cuenta_bancaria"),
                    numero_cheque=request.data.get("numero_cheque") or "",
                    banco_emisor_cheque=request.data.get("banco_emisor_cheque") or "",
                )
                registrar_auditoria(
                    usuario=request.user,
                    modulo="CXC",
                    accion="ABONO_CXC",
                    detalle=f"Abono {request.data.get('forma')} a factura {factura.codigo} ({factura.cliente.nombre}).",
                    referencia=factura.codigo,
                    monto=monto_u,
                    origen="WEB",
                )
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        return Response(_dia(factura.punto_id, factura.cliente_id), status=status.HTTP_201_CREATED)


def _es_gerencia_o_contabilidad(user):
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


class FacturaAnularView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, factura_id):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden anular o compensar facturas emitidas.")
        motivo = (request.data.get("motivo") or "").strip()
        if not motivo:
            raise ValidationError({"motivo": "Debes indicar un motivo obligatorio para continuar."})
        accion = (request.data.get("accion") or "anular").strip().lower()
        fecha_aplicacion = (request.data.get("fecha_aplicacion") or "actual").strip().lower()
        factura = get_object_or_404(Factura.objects.select_related("punto", "cliente"), pk=factura_id)
        punto_id = factura.punto_id
        cliente_id = factura.cliente_id
        try:
            if accion == "compensar":
                compensar_factura(factura, request.user, motivo, fecha_aplicacion=fecha_aplicacion)
            else:
                anular(factura, request.user, motivo, modo=accion)
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        return Response(_dia(punto_id, cliente_id))


def vehiculos_ruta(user):
    queryset = Vehiculo.objects.filter(activo=True).select_related("vendedor")
    level = user.access_map().get("facturacion.ruta", "none")
    if level == "own" and not user.has_access("facturacion.ruta", "operate"):
        return queryset.filter(vendedor=user)
    if user.has_access("facturacion.ruta"):
        return queryset
    return queryset.none()


def _puede_ruta(user, factura):
    if factura.canal != CanalFactura.RUTA:
        return False
    level = user.access_map().get("facturacion.ruta", "none")
    if level in ("operate", "full"):
        return True
    return level == "own" and factura.cliente.vendedor_id == user.id


def _ruta(user, vehiculo_id, fecha, cliente_id, zona=None, dias_ventana=None):
    from distribucion.ruta_analytics import (
        normalizar_dias_ventana,
        obtener_configuracion_vendedor,
        obtener_zonas_activas,
        priorizar_clientes_zona,
        zona_nombre_map,
    )

    vehicles = vehiculos_ruta(user)
    cfg_user = obtener_configuracion_vendedor(user)
    dias_default = cfg_user.dias_ventana if cfg_user else 45
    dias = normalizar_dias_ventana(dias_ventana if dias_ventana is not None else dias_default)
    zonas_activas = obtener_zonas_activas()

    payload = {
        "vehiculos": VehiculoSerializer(vehicles, many=True).data,
        "clientes": [],
        "zonas": zonas_activas,
        "zona_configurada": cfg_user.zona_codigo if cfg_user else "",
        "zona_activa": "",
        "dias_ventana": dias,
        "carga": None,
        "facturas": [],
        "facturas_recientes": [],
        "cargas_recientes": [],
        "regreso": False,
        "empresa": "",
    }
    company = EmpresaFiscal.objects.order_by("id").first()
    payload["empresa"] = company.razon_social if company and company.razon_social else "Depósito Olanchito"

    recientes_qs = (
        Factura.objects.filter(canal=CanalFactura.RUTA)
        .select_related("cliente", "punto", "vehiculo", "creado_por")
        .prefetch_related(
            "lineas__carga_linea__producto",
            "lineas__despacho_linea__linea__producto",
            "pagos__cuenta_bancaria",
            "notas__lineas",
        )
        .order_by("-fecha", "-id")
    )
    if vehiculo_id:
        recientes_qs = recientes_qs.filter(lineas__carga_linea__carga__vehiculo_id=vehiculo_id).distinct()
    if fecha:
        recientes_qs = recientes_qs.filter(fecha=fecha)
    payload["facturas_recientes"] = [_factura(f) for f in recientes_qs[:30]]

    cargas_qs = Carga.objects.filter(vehiculo__in=vehicles).select_related("vehiculo", "retorno").order_by("-fecha", "-id")[:15]
    payload["cargas_recientes"] = [
        {
            "id": c.id,
            "vehiculo_id": c.vehiculo_id,
            "vehiculo_nombre": c.vehiculo.nombre,
            "fecha": c.fecha.isoformat(),
            "estado": c.estado,
            "tiene_retorno": getattr(c, "retorno", None) is not None,
        }
        for c in cargas_qs
    ]

    if not vehiculo_id:
        return payload
    vehicle = get_object_or_404(vehicles, pk=vehiculo_id)
    cfg_vendedor = obtener_configuracion_vendedor(vehicle.vendedor) if vehicle.vendedor_id else cfg_user
    if cfg_vendedor:
        payload["zona_configurada"] = cfg_vendedor.zona_codigo
        if dias_ventana is None:
            dias = normalizar_dias_ventana(cfg_vendedor.dias_ventana)
            payload["dias_ventana"] = dias

    raw_zona = (zona or "").strip()
    if raw_zona == "all":
        zona_activa = ""
    elif raw_zona:
        zona_activa = raw_zona
    else:
        zona_activa = (cfg_vendedor.zona_codigo if cfg_vendedor else "") or ""
    payload["zona_activa"] = zona_activa

    if vehicle.vendedor_id:
        clientes = Cliente.objects.filter(vendedor=vehicle.vendedor, activo=True)
        if zona_activa:
            clientes = clientes.filter(zona=zona_activa)
    else:
        clientes = Cliente.objects.none()

    z_map = zona_nombre_map()
    priorizados = priorizar_clientes_zona(clientes, dias_ventana=dias)
    payload["clientes"] = [
        {
            "id": item.id,
            "nombre": item.nombre,
            "zona": item.zona,
            "zona_nombre": z_map.get(item.zona, item.zona) if item.zona else "",
            "credito_habilitado": item.credito_habilitado,
            "limite_credito": item.limite_credito,
            "credito_usado": saldos_de(item),
            **metrics,
        }
        for item, metrics in priorizados
    ]
    carga_query = (
        Carga.objects.filter(vehiculo=vehicle)
        .select_related("retorno")
        .prefetch_related("lineas__producto", "lineas__repartos")
    )
    if fecha:
        carga = (
            carga_query.filter(fecha=fecha, retorno__isnull=True).order_by("-id").first()
            or carga_query.filter(fecha=fecha).order_by("-id").first()
        )
    else:
        carga = (
            carga_query.filter(retorno__isnull=True).order_by("-fecha", "-id").first()
            or carga_query.order_by("-fecha", "-id").first()
        )
    if carga is None:
        return payload
    cliente = Cliente.objects.filter(pk=cliente_id, activo=True).first() if cliente_id else None
    payload["regreso"] = getattr(carga, "retorno", None) is not None
    payload["carga"] = {
        "id": carga.id,
        "vehiculo_nombre": carga.vehiculo.nombre,
        "fecha": carga.fecha,
        "lineas": [
            {
                "id": line.id,
                "producto_nombre": line.producto.nombre,
                "unidad": line.producto.unidad,
                "lote": line.lote,
                "fecha_vencimiento": line.fecha_vencimiento,
                "cantidad": line.cantidad,
                "despachado": despachado,
                "vendido": vendido,
                "pendiente": pendiente,
                "precio": line.producto.precio_para(cliente) if cliente is not None else None,
                "precio_base": line.producto.precio_base,
                "precio_minimo": line.producto.precio_piso,
            }
            for line in carga.lineas.all()
            for despachado, vendido, pendiente in [en_camion(line)]
            if pendiente > 0 or vendido > 0
        ],
    }
    facturas = (
        Factura.objects.filter(canal=CanalFactura.RUTA, lineas__carga_linea__carga=carga)
        .select_related("cliente", "punto")
        .prefetch_related(
            "lineas__carga_linea__producto",
            "lineas__despacho_linea__linea__producto",
            "pagos__cuenta_bancaria",
            "notas__lineas",
        )
        .distinct()
        .order_by("-id")
    )
    payload["facturas"] = [_factura(factura) for factura in facturas]
    return payload


def _parse_client_uuid(raw_client_uuid):
    if raw_client_uuid in (None, ""):
        return None
    try:
        return uuid.UUID(str(raw_client_uuid))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValidationError({"client_uuid": "UUID de cliente inválido."}) from exc


def _posible_duplicado_response():
    return Response(
        {
            "code": "POSIBLE_DUPLICADO",
            "detail": "Ya existe una factura reciente por el mismo monto para este cliente. ¿Deseas emitirla de todos modos?",
        },
        status=status.HTTP_409_CONFLICT,
    )


def _ruta_idempotent_response(request, existing, cliente):
    carga_ex = existing.lineas.select_related("carga_linea__carga").first()
    veh_id = carga_ex.carga_linea.carga.vehiculo_id if carga_ex and carga_ex.carga_linea else existing.vehiculo_id
    fecha_ex = (
        carga_ex.carga_linea.carga.fecha.isoformat()
        if carga_ex and carga_ex.carga_linea
        else existing.fecha.isoformat()
    )
    return Response(
        _ruta(request.user, veh_id, fecha_ex, cliente.id) | {"factura_id": existing.id, "idempotent": True},
        status=status.HTTP_200_OK,
    )


class RutaFacturaView(APIView):
    permission_classes = [IsAuthenticated, require_access("facturacion.ruta")]

    def get(self, request):
        return Response(
            _ruta(
                request.user,
                request.query_params.get("vehiculo"),
                request.query_params.get("fecha"),
                request.query_params.get("cliente"),
                zona=request.query_params.get("zona"),
                dias_ventana=request.query_params.get("dias_ventana"),
            )
        )

    def post(self, request):
        if not request.user.has_access("facturacion.ruta", "own"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        client_uuid = _parse_client_uuid(request.data.get("client_uuid"))
        confirmar_duplicado = bool(request.data.get("confirmar_duplicado", False))
        confirmar_venta_bajo_costo = bool(request.data.get("confirmar_venta_bajo_costo", False))
        motivo_venta_bajo_costo = (
            request.data.get("motivo_venta_bajo_costo")
            or request.data.get("motivo_bajo_costo")
            or ""
        ).strip()
        cliente = get_object_or_404(Cliente, pk=request.data.get("cliente_id"))
        if client_uuid is not None:
            existing = Factura.objects.select_related("vehiculo").filter(client_uuid=client_uuid).first()
            if existing is not None:
                return _ruta_idempotent_response(request, existing, cliente)
        crudas = request.data.get("lineas")
        pagos = request.data.get("pagos") or []
        if not isinstance(crudas, list) or not isinstance(pagos, list):
            raise ValidationError({"lineas": "Indica los productos y los pagos."})
        lineas = []
        for item in crudas:
            if not isinstance(item, dict):
                raise ValidationError({"lineas": "Indica los productos y los pagos."})
            try:
                linea_id = int(item.get("carga_linea_id"))
            except (TypeError, ValueError) as exc:
                raise ValidationError({"carga_linea_id": "Indica el producto del vehículo."}) from exc
            line_payload = {
                "carga_linea_id": linea_id,
                "cantidad": _decimal(item.get("cantidad"), "cantidad", "Indica una cantidad."),
                "unidades": item.get("unidades"),
                "libras": item.get("libras"),
            }
            if item.get("precio_unitario") not in (None, ""):
                line_payload["precio_unitario"] = _decimal(item.get("precio_unitario"), "precio_unitario", "Indica un precio válido.")
            elif item.get("precio") not in (None, ""):
                line_payload["precio_unitario"] = _decimal(item.get("precio"), "precio", "Indica un precio válido.")
            if item.get("descuento") not in (None, ""):
                line_payload["descuento"] = _decimal(item.get("descuento"), "descuento", "Indica un descuento válido.")
            lineas.append(line_payload)
        limpios = _parse_pagos_payload(pagos)
        try:
            factura = facturar_ruta(
                cliente,
                _fecha(request.data.get("fecha")),
                lineas,
                limpios,
                request.user,
                lleva_cai=bool(request.data.get("lleva_cai", False)),
                no_constancia_exonerada=request.data.get("no_constancia_exonerada") or "",
                nro_orden_exenta=request.data.get("nro_orden_exenta") or "",
                registro_sag=request.data.get("registro_sag") or "",
                fecha_vencimiento=_fecha_opcional(request.data.get("fecha_vencimiento"), "fecha_vencimiento"),
                client_uuid=client_uuid,
                confirmar_duplicado=confirmar_duplicado,
                confirmar_venta_bajo_costo=confirmar_venta_bajo_costo,
                motivo_venta_bajo_costo=motivo_venta_bajo_costo,
            )
        except IntegrityError as exc:
            if client_uuid is not None:
                existing = Factura.objects.select_related("vehiculo").filter(client_uuid=client_uuid).first()
                if existing is not None:
                    return _ruta_idempotent_response(request, existing, cliente)
            raise ValidationError({"detail": "Conflicto de integridad al registrar la factura."}) from exc
        except PosibleDuplicadoError:
            return _posible_duplicado_response()
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        carga = factura.lineas.select_related("carga_linea__carga").first().carga_linea.carga
        return Response(
            _ruta(request.user, carga.vehiculo_id, carga.fecha.isoformat(), cliente.id) | {"factura_id": factura.id},
            status=status.HTTP_201_CREATED,
        )


class RutaAbonoView(APIView):
    permission_classes = [IsAuthenticated, require_access("facturacion.ruta")]

    def post(self, request, factura_id):
        factura = get_object_or_404(Factura.objects.select_related("cliente"), pk=factura_id)
        if not _puede_ruta(request.user, factura):
            raise PermissionDenied("No tienes permiso para esta acción.")
        try:
            abonar(
                factura,
                request.data.get("forma"),
                _decimal(request.data.get("monto"), "monto", "Indica el abono."),
                request.user,
                request.data.get("referencia") or "",
                banco=request.data.get("banco") or "",
                desglose_entrada=request.data.get("desglose_entrada"),
                desglose_salida=request.data.get("desglose_salida"),
                cuenta_bancaria_id=request.data.get("cuenta_bancaria_id") or request.data.get("cuenta_bancaria"),
                numero_cheque=request.data.get("numero_cheque") or "",
                banco_emisor_cheque=request.data.get("banco_emisor_cheque") or "",
            )
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        carga = factura.lineas.select_related("carga_linea__carga").first().carga_linea.carga
        return Response(_ruta(request.user, carga.vehiculo_id, carga.fecha.isoformat(), factura.cliente_id), status=status.HTTP_201_CREATED)


class RutaAnularView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, factura_id):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden anular o compensar facturas emitidas.")
        motivo = (request.data.get("motivo") or "").strip()
        if not motivo:
            raise ValidationError({"motivo": "Debes indicar un motivo obligatorio para continuar."})
        accion = (request.data.get("accion") or "anular").strip().lower()
        fecha_aplicacion = (request.data.get("fecha_aplicacion") or "actual").strip().lower()
        factura = get_object_or_404(Factura.objects.select_related("cliente"), pk=factura_id)
        carga = factura.lineas.select_related("carga_linea__carga").first().carga_linea.carga
        try:
            if accion == "compensar":
                compensar_factura(factura, request.user, motivo, fecha_aplicacion=fecha_aplicacion)
            else:
                anular(factura, request.user, motivo, modo=accion)
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        return Response(_ruta(request.user, carga.vehiculo_id, carga.fecha.isoformat(), factura.cliente_id))


class NotaCreditoView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, factura_id):
        factura = get_object_or_404(Factura.objects.select_related("punto", "cliente"), pk=factura_id)
        if factura.canal == CanalFactura.PDV:
            if not request.user.has_access("facturacion.pdv", "operate"):
                raise PermissionDenied("No tienes permiso para esta acción.")
        elif not _puede_ruta(request.user, factura):
            raise PermissionDenied("No tienes permiso para esta acción.")
        crudas = request.data.get("lineas")
        if not isinstance(crudas, list):
            raise ValidationError({"lineas": "Indica los productos de la nota."})
        lineas = []
        for item in crudas:
            if not isinstance(item, dict):
                raise ValidationError({"lineas": "Indica los productos de la nota."})
            try:
                linea_id = int(item.get("factura_linea_id"))
            except (TypeError, ValueError) as exc:
                raise ValidationError({"factura_linea_id": "Indica el producto."}) from exc
            lineas.append(
                {
                    "factura_linea_id": linea_id,
                    "cantidad": _decimal(item.get("cantidad"), "cantidad", "Indica una cantidad."),
                }
            )
        try:
            nota = emitir_nota(factura, lineas, request.data.get("motivo"), request.user, _fecha(request.data.get("fecha")))
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        if factura.canal == CanalFactura.PDV:
            return Response(_dia(factura.punto_id, factura.cliente_id) | {"nota_id": nota.id}, status=status.HTTP_201_CREATED)
        carga = factura.lineas.select_related("carga_linea__carga").first().carga_linea.carga
        return Response(
            _ruta(request.user, carga.vehiculo_id, carga.fecha.isoformat(), factura.cliente_id) | {"nota_id": nota.id},
            status=status.HTTP_201_CREATED,
        )


class RangoFiscalView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia o Contabilidad pueden configurar rangos fiscales CAI.")
        punto = get_object_or_404(PuntoVenta, pk=request.data.get("punto_id"))
        previo = RangoFiscal.objects.filter(punto=punto, activo=True).first()
        datos_ant = (
            {
                "tipo": previo.tipo,
                "serie": previo.serie,
                "cai": previo.cai,
                "rango": f"{previo.desde}-{previo.hasta}",
                "fecha_limite": previo.fecha_limite.isoformat(),
            }
            if previo is not None
            else None
        )
        fecha_lim_raw = request.data.get("fecha_limite_emision") or request.data.get("fecha_limite")
        fecha_lim = _fecha_opcional(fecha_lim_raw, "fecha_limite") if fecha_lim_raw not in (None, "") else timezone.localdate()
        try:
            nuevo = abrir_rango(
                punto,
                request.data.get("tipo") or TipoFiscal.FACTURA,
                request.data.get("serie"),
                request.data.get("cai"),
                fecha_lim,
                request.data.get("desde"),
                request.data.get("hasta"),
                rango_desde=request.data.get("rango_desde"),
                rango_hasta=request.data.get("rango_hasta"),
                correlativo_actual=request.data.get("correlativo_actual"),
            )
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc
        from libros.accounting import registrar_trazabilidad

        registrar_trazabilidad(
            usuario=request.user,
            modulo="contabilidad",
            accion="regla_fiscal_cai",
            referencia=f"CAI-{punto.code}",
            detalle=(
                f"Rango fiscal CAI actualizado en {punto.name}: {nuevo.tipo} serie {nuevo.serie} "
                f"({nuevo.desde:08d}–{nuevo.hasta:08d}), límite {nuevo.fecha_limite.isoformat()}."
            ),
            datos_anteriores=datos_ant,
            datos_nuevos={
                "tipo": nuevo.tipo,
                "serie": nuevo.serie,
                "cai": nuevo.cai,
                "rango": f"{nuevo.desde}-{nuevo.hasta}",
                "fecha_limite": nuevo.fecha_limite.isoformat(),
            },
        )
        return Response(_dia(punto.id, request.data.get("cliente_id")), status=status.HTTP_201_CREATED)


class ConfigFiscalCaiView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        rangos = RangoFiscal.objects.select_related("punto").filter(activo=True).order_by("punto_id", "-id")
        data = []
        for r in rangos:
            alert_data = alertas_rango_fiscal(r)
            data.append(
                {
                    "id": r.id,
                    "punto_emision_id": r.punto_id,
                    "punto_codigo": r.punto.code if r.punto_id else "",
                    "punto_nombre": r.punto.name if r.punto_id else "",
                    "tipo": r.tipo,
                    "cai": r.cai,
                    "prefijo": r.serie,
                    "serie": r.serie,
                    "rango_inicial": r.desde,
                    "rango_final": r.hasta,
                    "desde": r.desde,
                    "hasta": r.hasta,
                    "rango_desde": r.rango_desde,
                    "rango_hasta": r.rango_hasta,
                    "correlativo_actual": r.siguiente,
                    "correlativo_actual_formateado": r.correlativo_actual_formateado,
                    "siguiente": r.siguiente,
                    "fecha_limite_emision": r.fecha_limite.isoformat() if r.fecha_limite else None,
                    "activo": r.activo,
                    **alert_data,
                }
            )
        return Response(data)


def _config_fiscal_sar_payload():
    emisor = ConfiguracionFiscalEmisor.obtener_activa()
    puntos_qs = PuntoVenta.objects.filter(activo=True).order_by("sort_order", "name")
    rangos_activos = {
        r.punto_id: r
        for r in RangoFiscal.objects.select_related("punto").filter(activo=True).order_by("punto_id", "-id")
    }
    puntos_data = []
    rangos_data = []
    alertas_globales = []
    for punto in puntos_qs:
        rango = rangos_activos.get(punto.id)
        rango_dict = _rango(rango) if rango else None
        puntos_data.append(
            {
                "id": punto.id,
                "code": punto.code,
                "name": punto.name,
                "rango": rango_dict,
            }
        )
        if rango_dict is not None:
            rangos_data.append(rango_dict)
            for al in rango_dict["alertas"]:
                alertas_globales.append({"punto_id": punto.id, "punto_nombre": punto.name, **al})
    return {
        "emisor": _emisor_dict(emisor),
        "puntos": puntos_data,
        "rangos": rangos_data,
        "alertas": alertas_globales,
    }


class ConfiguracionFiscalSARView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(_config_fiscal_sar_payload())

    def put(self, request):
        return self._actualizar_emisor(request)

    def patch(self, request):
        return self._actualizar_emisor(request)

    def _actualizar_emisor(self, request):
        if not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Solo Gerencia o Administración pueden editar la configuración fiscal del emisor.")
        emisor = ConfiguracionFiscalEmisor.obtener_activa()
        datos_ant = _emisor_dict(emisor)
        campos = ("nombre_emisor", "nombre_comercial", "propietario", "direccion", "telefono", "rtn", "correo")
        for campo in campos:
            if campo in request.data and request.data.get(campo) is not None:
                valor = str(request.data.get(campo)).strip()
                if not valor and campo in ("nombre_emisor", "rtn"):
                    raise ValidationError({campo: f"El campo {campo} no puede quedar vacío."})
                setattr(emisor, campo, valor)
        emisor.actualizado_por = request.user
        emisor.save()

        from libros.accounting import registrar_trazabilidad

        registrar_trazabilidad(
            usuario=request.user,
            modulo="contabilidad",
            accion="config_fiscal_emisor",
            referencia="EMISOR-SAR",
            detalle=f"Configuración fiscal del emisor actualizada ({emisor.nombre_emisor} · RTN {emisor.rtn}).",
            datos_anteriores=datos_ant,
            datos_nuevos=_emisor_dict(emisor),
        )
        return Response(_config_fiscal_sar_payload(), status=status.HTTP_200_OK)


class PuntoVentaRangoSARView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, punto_id):
        punto = get_object_or_404(PuntoVenta, pk=punto_id)
        rango = RangoFiscal.objects.select_related("punto").filter(punto=punto, activo=True).order_by("-id").first()
        return Response(
            {
                "punto_id": punto.id,
                "punto_codigo": punto.code,
                "punto_nombre": punto.name,
                "rango": _rango(rango) if rango else None,
            }
        )

    def put(self, request, punto_id):
        return self._guardar(request, punto_id)

    def patch(self, request, punto_id):
        return self._guardar(request, punto_id)

    def post(self, request, punto_id):
        return self._guardar(request, punto_id)

    def _guardar(self, request, punto_id):
        if not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Solo Gerencia o Administración pueden configurar rangos fiscales SAR.")
        punto = get_object_or_404(PuntoVenta, pk=punto_id)
        previo = RangoFiscal.objects.filter(punto=punto, activo=True).order_by("-id").first()
        datos_ant = _rango(previo) if previo is not None else None

        fecha_raw = request.data.get("fecha_limite_emision") or request.data.get("fecha_limite")
        if fecha_raw in (None, ""):
            raise ValidationError({"fecha_limite_emision": "La fecha límite de emisión es obligatoria."})
        fecha_limite = _fecha_opcional(fecha_raw, "fecha_limite_emision")

        try:
            nuevo = abrir_rango(
                punto,
                request.data.get("tipo") or TipoFiscal.FACTURA,
                request.data.get("serie"),
                request.data.get("cai"),
                fecha_limite,
                request.data.get("desde"),
                request.data.get("hasta"),
                rango_desde=request.data.get("rango_desde"),
                rango_hasta=request.data.get("rango_hasta"),
                correlativo_actual=request.data.get("correlativo_actual"),
            )
        except FacturaError as exc:
            raise ValidationError({"detail": exc.message}) from exc

        from libros.accounting import registrar_trazabilidad

        registrar_trazabilidad(
            usuario=request.user,
            modulo="contabilidad",
            accion="regla_fiscal_cai",
            referencia=f"SAR-{punto.code}",
            detalle=(
                f"Rango SAR actualizado en {punto.name}: {nuevo.rango_desde} a {nuevo.rango_hasta} "
                f"(actual {nuevo.correlativo_actual_formateado}), CAI {nuevo.cai}, límite {nuevo.fecha_limite.isoformat()}."
            ),
            datos_anteriores=datos_ant,
            datos_nuevos=_rango(nuevo),
        )
        return Response(
            {
                "punto_id": punto.id,
                "punto_codigo": punto.code,
                "punto_nombre": punto.name,
                "rango": _rango(nuevo),
            },
            status=status.HTTP_200_OK,
        )


class FacturaHistoricoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.db.models import Q

        user = request.user
        if not (user.has_access("facturacion.pdv") or user.has_access("facturacion.ruta") or user.has_access("contabilidad.libros")):
            raise PermissionDenied("No tienes permiso para ver el histórico de facturas.")

        qs = (
            Factura.objects.select_related("cliente", "punto", "vehiculo", "creado_por")
            .prefetch_related(
                "lineas__despacho_linea__linea__producto",
                "lineas__carga_linea__producto",
                "lineas__existencia_pos__producto",
                "pagos__cuenta_bancaria",
                "notas__lineas",
            )
            .order_by("-id")
        )
        if user.access_map().get("facturacion.ruta") == "own" and not user.has_access("facturacion.pdv"):
            qs = qs.filter(Q(creado_por=user) | Q(cliente__vendedor=user))

        params = request.query_params
        punto_param = (params.get("punto") or "").strip()
        if punto_param.isdigit():
            qs = qs.filter(punto_id=int(punto_param))
        if params.get("canal"):
            qs = qs.filter(canal=params["canal"])
        if params.get("estado"):
            qs = qs.filter(estado=params["estado"])
        if params.get("desde"):
            qs = qs.filter(fecha__gte=params["desde"])
        if params.get("hasta"):
            qs = qs.filter(fecha__lte=params["hasta"])
        q = (params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(codigo__icontains=q)
                | Q(numero__icontains=q)
                | Q(cliente__nombre__icontains=q)
                | Q(punto__name__icontains=q)
            )

        orden = (params.get("orden") or "fecha_desc").strip()
        if orden == "fecha_asc":
            qs = qs.order_by("fecha", "id")
        else:
            qs = qs.order_by("-fecha", "-id")

        company = EmpresaFiscal.objects.order_by("id").first()
        empresa = company.razon_social if company and company.razon_social else "Depósito Olanchito"
        return Response(
            {
                "empresa": empresa,
                "puntos": [{"id": p.id, "code": p.code, "name": p.name} for p in PuntoVenta.objects.filter(activo=True)],
                "total_count": qs.count(),
                "facturas": [_factura(f) for f in qs[:50]],
            }
        )
