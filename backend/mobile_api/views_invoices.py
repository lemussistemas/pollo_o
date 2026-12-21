import uuid
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from bodega.kardex import registrar_kardex_salida, ubicacion_de_vehiculo
from bodega.models import TipoKardex
from bodega.services import run_with_sqlite_retry
from clientes.models import Cliente, PuntoVenta
from distribucion.models import (
    Carga,
    CargaLinea,
    EstadoCarga,
    MovimientoVehiculo,
    Retorno,
    TipoMovimientoVehiculo,
)
from facturacion.models import (
    CanalFactura,
    CondicionDocumento,
    ConfiguracionFiscalEmisor,
    EstadoFactura,
    EstadoSincronizacion,
    Factura,
    FacturaLinea,
    FormaDocumento,
    FormaPago,
    IncidenteSincronizacion,
    OrigenFactura,
    Pago,
    RangoFiscal,
)
from facturacion.services import (
    FacturaError,
    asignar_rango,
    cerrar_documento,
    en_camion,
    validar_y_auditar_precio_linea,
)
from libros.motor_contable import contabilizar_factura

from .views_auth import _assigned_vehicle, _require_mobile_access


def _d2(val):
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _d3(val):
    return Decimal(str(val)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


_UNIDADES = (
    "",
    "UN",
    "DOS",
    "TRES",
    "CUATRO",
    "CINCO",
    "SEIS",
    "SIETE",
    "OCHO",
    "NUEVE",
    "DIEZ",
    "ONCE",
    "DOCE",
    "TRECE",
    "CATORCE",
    "QUINCE",
    "DIECISEIS",
    "DIECISIETE",
    "DIECIOCHO",
    "DIECINUEVE",
    "VEINTE",
    "VEINTIUN",
    "VEINTIDOS",
    "VEINTITRES",
    "VEINTICUATRO",
    "VEINTICINCO",
    "VEINTISEIS",
    "VEINTISIETE",
    "VEINTIOCHO",
    "VEINTINUEVE",
)
_DECENAS = ("", "", "", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA")
_CENTENAS = (
    "",
    "CIENTO",
    "DOSCIENTOS",
    "TRESCIENTOS",
    "CUATROCIENTOS",
    "QUINIENTOS",
    "SEISCIENTOS",
    "SETECIENTOS",
    "OCHOCIENTOS",
    "NOVECIENTOS",
)


def _entero_a_letras(n):
    if n == 0:
        return "CERO"
    if n == 100:
        return "CIEN"
    if n < 30:
        return _UNIDADES[n]
    if n < 100:
        dec, uni = divmod(n, 10)
        return _DECENAS[dec] if uni == 0 else f"{_DECENAS[dec]} Y {_UNIDADES[uni]}"
    if n < 1000:
        cen, resto = divmod(n, 100)
        return _CENTENAS[cen] if resto == 0 else f"{_CENTENAS[cen]} {_entero_a_letras(resto)}"
    if n < 1_000_000:
        miles, resto = divmod(n, 1000)
        prefijo = "MIL" if miles == 1 else f"{_entero_a_letras(miles)} MIL"
        return prefijo if resto == 0 else f"{prefijo} {_entero_a_letras(resto)}"
    millones, resto = divmod(n, 1_000_000)
    prefijo = "UN MILLON" if millones == 1 else f"{_entero_a_letras(millones)} MILLONES"
    return prefijo if resto == 0 else f"{prefijo} {_entero_a_letras(resto)}"


def _monto_en_letras(monto):
    valor = _d2(monto or 0)
    entero = int(valor)
    centavos = int((valor - Decimal(entero)) * 100)
    moneda = "LEMPIRA" if entero == 1 else "LEMPIRAS"
    if entero >= 1_000_000 and entero % 1_000_000 == 0:
        moneda = f"DE {moneda}"
    return f"{_entero_a_letras(entero)} {moneda} CON {centavos:02d}/100"


def _build_fiscal_sar_block(factura):
    emisor = ConfiguracionFiscalEmisor.obtener_activa()
    rango_desde = ""
    rango_hasta = ""
    if factura.lleva_cai and factura.serie:
        rango_obj = (
            RangoFiscal.objects.filter(punto_id=factura.punto_id, serie=factura.serie)
            .order_by("-id")
            .first()
        )
        if rango_obj:
            rango_desde = f"{rango_obj.serie}-{rango_obj.desde:08d}"
            rango_hasta = f"{rango_obj.serie}-{rango_obj.hasta:08d}"

    numero_sar = f"{factura.serie}-{factura.numero}" if (factura.serie and factura.numero) else (factura.numero or "")
    exenta = _d2(factura.exenta or 0)
    gravada_15 = _d2(factura.gravada_15 or 0)
    gravada_18 = _d2(factura.gravada_18 or 0)
    isv_15 = _d2(factura.isv_15 or 0)
    isv_18 = _d2(factura.isv_18 or 0)
    descuento = _d2(factura.descuento or 0)
    total_a_pagar = _d2(factura.total_documento or 0)
    subtotal = exenta + gravada_15 + gravada_18

    tiene_exoneracion = bool(
        (factura.no_constancia_exonerada or "").strip() or (factura.nro_orden_exenta or "").strip()
    )
    importe_exonerado = exenta if tiene_exoneracion else Decimal("0.00")
    importe_exento = Decimal("0.00") if tiene_exoneracion else exenta

    lineas_sar = []
    for line in factura.lineas.all().order_by("id"):
        tasa = Decimal(line.tasa_impuesto or 0)
        lineas_sar.append(
            {
                "id": line.id,
                "codigo_articulo": line.codigo_articulo,
                "descripcion": line.descripcion,
                "cantidad": f"{_d3(line.cantidad):.3f}",
                "unidad_medida": line.unidad_medida,
                "precio": f"{_d2(line.precio):.2f}",
                "descuento": f"{_d2(line.descuento):.2f}",
                "tasa_impuesto": f"{_d2(tasa):.2f}",
                "importe": f"{_d2(line.importe):.2f}",
                "gravado": "G" if tasa > 0 else "E",
            }
        )

    return {
        "nombre_comercial": emisor.nombre_comercial,
        "subtitulo": emisor.nombre_emisor,
        "propietario": emisor.propietario,
        "direccion": emisor.direccion,
        "telefono": emisor.telefono,
        "rtn_emisor": emisor.rtn,
        "correo": emisor.correo,
        "numero_sar": numero_sar,
        "cai": factura.cai or "",
        "rango_desde": rango_desde,
        "rango_hasta": rango_hasta,
        "fecha_limite_emision": factura.fecha_limite.isoformat() if factura.fecha_limite else None,
        "subtotal": f"{subtotal:.2f}",
        "importe_exento": f"{importe_exento:.2f}",
        "importe_exonerado": f"{importe_exonerado:.2f}",
        "descuentos_rebajas": f"{descuento:.2f}",
        "importe_gravado_15": f"{gravada_15:.2f}",
        "importe_gravado_18": f"{gravada_18:.2f}",
        "isv_15": f"{isv_15:.2f}",
        "isv_18": f"{isv_18:.2f}",
        "total_a_pagar": f"{total_a_pagar:.2f}",
        "monto_en_letras": _monto_en_letras(total_a_pagar),
        "forma_pago": factura.forma_pago,
        "fecha_vencimiento": factura.fecha_vencimiento.isoformat() if factura.fecha_vencimiento else None,
        "no_constancia_exonerada": factura.no_constancia_exonerada or "",
        "nro_orden_exenta": factura.nro_orden_exenta or "",
        "registro_sag": factura.registro_sag or "",
        "lineas": lineas_sar,
    }


def _registrar_incidente(uid, user, vehicle, dispositivo_id, secuencia_local, tipo, mensaje, payload):
    inc = IncidenteSincronizacion.objects.create(
        mobile_uuid=uid,
        vendedor=user,
        vehiculo=vehicle,
        dispositivo_id=(dispositivo_id or "")[:80],
        secuencia_local=secuencia_local,
        tipo_conflicto=tipo,
        mensaje=mensaje,
        payload_json=payload if isinstance(payload, dict) else {},
    )
    return inc.id


def procesar_factura_movil(payload, user):
    if not isinstance(payload, dict):
        return {
            "uuid": None,
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "Estructura de factura inválida.",
            "reason": "payload_invalido",
        }

    raw_uuid = payload.get("uuid") or payload.get("mobile_uuid")
    try:
        uid = uuid.UUID(str(raw_uuid))
    except (ValueError, TypeError):
        return {
            "uuid": str(raw_uuid or ""),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "El campo uuid es obligatorio y debe ser un UUID válido.",
            "reason": "uuid_invalido",
        }

    # 1. Strict Idempotency Check FIRST
    existing = Factura.objects.filter(mobile_uuid=uid).first()
    if existing is not None:
        if user.access_map().get("facturacion.ruta") == "own" and existing.creado_por_id != user.id:
            return {
                "uuid": str(uid),
                "status": "rejected",
                "factura_id": None,
                "codigo": None,
                "recibido_en": timezone.now().isoformat(),
                "message": "Este UUID pertenece a otro vendedor.",
                "reason": "permiso_denegado",
            }
        return {
            "uuid": str(uid),
            "status": "already_synced",
            "factura_id": existing.id,
            "codigo": existing.codigo,
            "estado_sincronizacion": existing.estado_sincronizacion,
            "recibido_en": existing.creado_en.isoformat(),
            "message": "Factura ya sincronizada previamente (idempotencia garantizada).",
            "reason": None,
            "fiscal_sar": _build_fiscal_sar_block(existing),
        }

    # 2. Validate assigned vehicle
    vehicle = _assigned_vehicle(user)
    if vehicle is None:
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "No tienes un vehículo activo asignado.",
            "reason": "sin_vehiculo",
        }
    req_veh_id = payload.get("vehiculo_id")
    if req_veh_id is not None and int(req_veh_id) != vehicle.id:
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "No puedes emitir facturas para un vehículo que no es el tuyo.",
            "reason": "vehiculo_no_autorizado",
        }

    # 3. Validate payment method (NO credit allowed for vendedores foráneos)
    forma_pago = (payload.get("forma_pago") or "").strip().lower()
    if forma_pago not in (FormaPago.EFECTIVO, FormaPago.TRANSFERENCIA):
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "Para vendedores foráneos solo se permite pago en 'efectivo' o 'transferencia'. No se permiten ventas al crédito.",
            "reason": "credito_no_permitido",
        }

    # 4. Parse local timestamp, date, sequence, device
    raw_dt = payload.get("emitida_local_en")
    emitida_local_en = parse_datetime(str(raw_dt)) if raw_dt else timezone.now()
    if emitida_local_en is None:
        emitida_local_en = timezone.now()
    if timezone.is_naive(emitida_local_en):
        emitida_local_en = timezone.make_aware(emitida_local_en, timezone.get_current_timezone())

    raw_fecha = payload.get("fecha")
    if raw_fecha:
        try:
            fecha_doc = date.fromisoformat(str(raw_fecha)[:10])
        except ValueError:
            fecha_doc = timezone.localdate(emitida_local_en)
    else:
        fecha_doc = timezone.localdate(emitida_local_en)

    secuencia_local = payload.get("secuencia_local")
    if secuencia_local is not None:
        try:
            secuencia_local = int(secuencia_local)
        except (TypeError, ValueError):
            secuencia_local = None
    dispositivo_id = (payload.get("dispositivo_id") or "").strip()[:80]
    lleva_cai = bool(payload.get("lleva_cai", False))
    tipo_documento = (payload.get("tipo_documento") or ("FACTURA" if lleva_cai else "COMPROBANTE_INTERNO")).strip()[:20]
    confirmar_venta_bajo_costo = bool(payload.get("confirmar_venta_bajo_costo", False))
    motivo_venta_bajo_costo = (
        payload.get("motivo_venta_bajo_costo")
        or payload.get("motivo_bajo_costo")
        or ""
    ).strip()

    # 5. Resolve customer (optional: fallback to walk-in contado client on ruta_foranea if omitted)
    punto = PuntoVenta.objects.filter(code="ruta_foranea").first() or PuntoVenta.objects.first()
    cliente = None
    cliente_id = payload.get("cliente_id")
    cliente_uuid = payload.get("cliente_mobile_uuid")
    if cliente_id:
        cliente = Cliente.objects.filter(pk=cliente_id).first()
    elif cliente_uuid:
        try:
            cliente = Cliente.objects.filter(mobile_uuid=uuid.UUID(str(cliente_uuid))).first()
        except ValueError:
            cliente = None

    if cliente is None:
        cliente, _ = Cliente.objects.get_or_create(
            nombre="CONSUMIDOR FINAL RUTA",
            punto=punto,
            vendedor=user,
            defaults={
                "telefono": "00000000",
                "zona": "24_de_mayo",
                "ruta": "olanchito",
                "creado_por": user,
                "actualizado_por": user,
            },
        )
    elif user.access_map().get("clientes.ver") == "own" and cliente.vendedor_id not in (None, user.id):
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "Ese cliente pertenece a otro vendedor.",
            "reason": "cliente_no_autorizado",
        }

    condicion_req = str(payload.get("condicion") or "").strip().upper()
    if condicion_req == "CREDITO" and not getattr(cliente, "credito_autorizado", cliente.credito_habilitado):
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "El cliente no tiene crédito autorizado.",
            "reason": "credito_no_autorizado",
        }

    # 6. Validate lines payload
    raw_lineas = payload.get("lineas")
    if not isinstance(raw_lineas, list) or not raw_lineas:
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": "La factura debe contener al menos una línea de producto.",
            "reason": "sin_lineas",
        }

    # 7. Find active confirmed load for this vehicle
    carga_id = payload.get("transfer_id") or payload.get("carga_id")
    if carga_id:
        carga = Carga.objects.filter(pk=carga_id, vehiculo=vehicle).first()
    else:
        carga = (
            Carga.objects.filter(
                vehiculo=vehicle,
                fecha=fecha_doc,
                retorno__isnull=True,
                estado__in=[EstadoCarga.CONFIRMADA, EstadoCarga.EN_RUTA],
            )
            .order_by("-id")
            .first()
        )
        if carga is None:
            carga = (
                Carga.objects.filter(vehiculo=vehicle, retorno__isnull=True)
                .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
                .order_by("-fecha", "-id")
                .first()
            )
        if carga is None:
            carga = Carga.objects.filter(vehiculo=vehicle).order_by("-fecha", "-id").first()

    if carga is None or Retorno.objects.filter(carga=carga).exists():
        inc_id = _registrar_incidente(
            uid,
            user,
            vehicle,
            dispositivo_id,
            secuencia_local,
            "sin_carga_activa",
            "No existe una carga activa sin retorno para este vehículo.",
            payload,
        )
        return {
            "uuid": str(uid),
            "status": "conflict",
            "factura_id": None,
            "codigo": None,
            "incident_id": inc_id,
            "recibido_en": timezone.now().isoformat(),
            "message": "No existe una carga activa en el vehículo para descontar esta venta. Marcada para revisión.",
            "reason": "sin_carga_activa",
        }

    if carga.estado not in (EstadoCarga.CONFIRMADA, EstadoCarga.EN_RUTA):
        inc_id = _registrar_incidente(
            uid,
            user,
            vehicle,
            dispositivo_id,
            secuencia_local,
            "carga_no_confirmada",
            f"La carga #{carga.id} está en estado '{carga.estado}' y no ha sido confirmada.",
            payload,
        )
        return {
            "uuid": str(uid),
            "status": "conflict",
            "factura_id": None,
            "codigo": None,
            "incident_id": inc_id,
            "recibido_en": timezone.now().isoformat(),
            "message": "La carga del vehículo no está confirmada para ruta.",
            "reason": "carga_no_confirmada",
        }

    # 8. Check sequence ordering (detect out-of-order or gaps without losing sale)
    estado_sync = EstadoSincronizacion.SINCRONIZADA
    sync_note = ""
    if secuencia_local is not None:
        max_seq = (
            Factura.objects.filter(vehiculo=vehicle, fecha=fecha_doc, origen=OrigenFactura.ANDROID)
            .exclude(secuencia_local__isnull=True)
            .aggregate(m=Max("secuencia_local"))["m"]
        )
        if max_seq is not None and (secuencia_local <= max_seq or secuencia_local > max_seq + 1):
            estado_sync = EstadoSincronizacion.FUERA_DE_ORDEN
            sync_note = f"Secuencia recibida ({secuencia_local}) fuera de orden respecto a la última ({max_seq})."

    # 9. Atomic transaction: validate vehicle inventory, create Factura, FacturaLinea, Pago, MovimientoVehiculo, PartidaContable
    def _ejecutar_tx():
        with transaction.atomic():
            carga_lineas = list(
                CargaLinea.objects.select_for_update()
                .select_related("producto__categoria")
                .filter(carga=carga)
                .order_by("id")
            )
            by_cl_id = {cl.id: cl for cl in carga_lineas}
            by_prod_id = {}
            by_code = {}
            for cl in carga_lineas:
                by_prod_id.setdefault(cl.producto_id, []).append(cl)
                if cl.producto.codigo:
                    by_code.setdefault(cl.producto.codigo, []).append(cl)

            # Track remaining available qty across lines within this single invoice
            remaining = {cl.id: en_camion(cl)[2] for cl in carga_lineas}

            prepared_lines = []
            ventas_bajo_costo = []
            total_bruto = Decimal("0.00")
            total_descuento = Decimal("0.00")

            for idx, item in enumerate(raw_lineas):
                if not isinstance(item, dict):
                    raise ValueError(f"Línea {idx + 1} inválida.")

                unidad_medida = (item.get("unidad_medida") or "").strip().upper()
                try:
                    unidades = _d3(item.get("unidades") or 0)
                    libras = _d3(item.get("libras") or 0)
                    precio = _d2(item.get("precio_unitario"))
                    descuento = _d2(item.get("descuento") or 0)
                except (InvalidOperation, TypeError) as exc:
                    raise ValueError(f"Valores numéricos inválidos en línea {idx + 1}.") from exc

                if precio <= 0 or descuento < 0 or unidades < 0 or libras < 0:
                    raise ValueError(f"Precio, descuento o cantidades inválidas en línea {idx + 1}.")

                # Determine primary stock quantity to deduct from vehicle
                if item.get("cantidad") not in (None, ""):
                    qty_deduct = _d3(item["cantidad"])
                elif unidad_medida == "LB":
                    qty_deduct = libras
                else:
                    qty_deduct = unidades if unidades > 0 else libras

                if qty_deduct <= 0:
                    raise ValueError(f"Cantidad debe ser mayor que cero en línea {idx + 1}.")

                subtotal_bruto_linea = _d2(qty_deduct * precio)
                if descuento < 0:
                    raise ValueError(f"El descuento no puede ser negativo en línea {idx + 1}.")
                if descuento > subtotal_bruto_linea:
                    raise ValueError(
                        f"El descuento (L {descuento:.2f}) no puede superar el subtotal de la línea "
                        f"(L {subtotal_bruto_linea:.2f}) en línea {idx + 1}."
                    )

                # Locate matching CargaLinea(s) in vehicle
                candidates = []
                if item.get("carga_linea_id") and int(item["carga_linea_id"]) in by_cl_id:
                    candidates = [by_cl_id[int(item["carga_linea_id"])]]
                elif item.get("producto_id") and int(item["producto_id"]) in by_prod_id:
                    candidates = by_prod_id[int(item["producto_id"])]
                elif item.get("codigo_producto") and str(item["codigo_producto"]).strip() in by_code:
                    candidates = by_code[str(item["codigo_producto"]).strip()]

                avail_total = sum((remaining[cl.id] for cl in candidates), Decimal("0"))
                if not candidates or avail_total < qty_deduct:
                    desc_label = item.get("descripcion") or item.get("codigo_producto") or f"línea {idx + 1}"
                    raise LookupError(
                        f"Inventario insuficiente en vehículo ({vehicle.nombre}) para '{desc_label}': "
                        f"vendido {qty_deduct}, disponible en vehículo {avail_total}."
                    )

                producto = candidates[0].producto
                auditoria_precio = validar_y_auditar_precio_linea(
                    producto=producto,
                    cliente=cliente,
                    precio_unitario=precio,
                    cantidad=qty_deduct,
                    descuento_linea=descuento,
                    es_venta_vendedor=True,
                    usuario=user,
                    confirmar_venta_bajo_costo=confirmar_venta_bajo_costo,
                    motivo_venta_bajo_costo=motivo_venta_bajo_costo,
                )
                if auditoria_precio.get("venta_bajo_costo_autorizada"):
                    ventas_bajo_costo.append(
                        (producto, auditoria_precio["precio_aplicado"], auditoria_precio["costo_referencia"])
                    )
                tasa = Decimal(producto.tasa_impuesto or 0).quantize(Decimal("0.01"))
                importe_raw = item.get("importe")
                if importe_raw not in (None, ""):
                    importe = _d2(importe_raw)
                    if importe < 0:
                        raise ValueError(f"Importe negativo en línea {idx + 1}.")
                    if tasa > 0:
                        base_linea = _d2(importe / (Decimal("1") + tasa / Decimal("100")))
                        imp_linea = importe - base_linea
                    else:
                        base_linea = importe
                        imp_linea = Decimal("0.00")
                else:
                    base_linea = subtotal_bruto_linea - descuento
                    imp_linea = _d2(base_linea * tasa / Decimal("100"))
                    importe = base_linea + imp_linea

                # Allocate across candidate CargaLineas (usually 1)
                restante = qty_deduct
                rem_importe = importe
                rem_base = base_linea
                rem_imp = imp_linea
                first_chunk = True
                for cl in candidates:
                    if restante <= 0:
                        break
                    take = min(remaining[cl.id], restante)
                    if take <= 0:
                        continue
                    remaining[cl.id] -= take
                    is_last = (restante - take) <= 0
                    if take == qty_deduct or is_last:
                        chunk_importe = rem_importe
                        chunk_base = rem_base
                        chunk_imp = rem_imp
                    else:
                        ratio = take / qty_deduct
                        chunk_base = _d2(base_linea * ratio)
                        chunk_imp = _d2(imp_linea * ratio)
                        chunk_importe = chunk_base + chunk_imp
                        rem_base -= chunk_base
                        rem_imp -= chunk_imp
                        rem_importe -= chunk_importe
                    ratio = take / qty_deduct
                    chunk_desc = descuento if first_chunk else Decimal("0.00")
                    chunk_un = unidades if take == qty_deduct else _d3(unidades * ratio)
                    chunk_lb = libras if take == qty_deduct else _d3(libras * ratio)
                    first_chunk = False
                    if cl.fecha_vencimiento and cl.fecha_vencimiento < timezone.localdate():
                        raise FacturaError(
                            f"El lote {cl.lote or 'seleccionado'} de {cl.producto.nombre} "
                            f"está vencido ({cl.fecha_vencimiento:%Y-%m-%d}) y no puede facturarse."
                        )

                    chunk_desc_total = (
                        auditoria_precio["descuento_total"]
                        if take == qty_deduct
                        else _d2(auditoria_precio["descuento_total"] * ratio)
                    )
                    prepared_lines.append(
                        {
                            "carga_linea": cl,
                            "cantidad": take,
                            "codigo_articulo": str(item.get("codigo_producto") if item.get("codigo_producto") is not None else cl.producto.codigo).strip(),
                            "descripcion": (item.get("descripcion") or cl.producto.nombre).strip()[:160],
                            "categoria_nombre": (
                                item.get("categoria")
                                or (cl.producto.categoria.nombre if cl.producto.categoria_id else "")
                            ).strip()[:100],
                            "unidad_medida": unidad_medida or cl.producto.unidad_codigo,
                            "unidades": chunk_un,
                            "libras": chunk_lb,
                            "precio": precio,
                            "precio_lista": auditoria_precio["precio_lista"],
                            "precio_aplicado": auditoria_precio["precio_aplicado"],
                            "descuento_unitario": auditoria_precio["descuento_unitario"],
                            "descuento_total": chunk_desc_total,
                            "tipo_precio": auditoria_precio["tipo_precio"],
                            "uso_precio_especial": auditoria_precio["uso_precio_especial"],
                            "uso_descuento_manual": auditoria_precio["uso_descuento_manual"],
                            "descuento": chunk_desc,
                            "tasa_impuesto": tasa,
                            "base_imponible": chunk_base,
                            "impuesto_monto": chunk_imp,
                            "importe": chunk_importe,
                        }
                    )
                    restante -= take

                total_bruto += importe
                total_descuento += descuento

            if total_bruto <= 0:
                raise ValueError("El total de la factura debe ser mayor que cero.")

            factura = Factura.objects.create(
                mobile_uuid=uid,
                origen=OrigenFactura.ANDROID,
                estado_sincronizacion=estado_sync,
                lleva_cai=lleva_cai,
                es_documento_fiscal=lleva_cai,
                tipo_fiscal="" if lleva_cai else tipo_documento,
                emitida_local_en=emitida_local_en,
                secuencia_local=secuencia_local,
                dispositivo_id=dispositivo_id,
                vehiculo=vehicle,
                punto=punto,
                cliente=cliente,
                canal=CanalFactura.RUTA,
                fecha=fecha_doc,
                estado=EstadoFactura.VIGENTE,
                condicion=CondicionDocumento.CONTADO,
                forma_pago=FormaDocumento.EFECTIVO if forma_pago == FormaPago.EFECTIVO else FormaDocumento.TRANSFERENCIA,
                rtn=cliente.rtn or "",
                no_constancia_exonerada=(payload.get("no_constancia_exonerada") or "").strip()[:80],
                nro_orden_exenta=(payload.get("nro_orden_exenta") or "").strip()[:80],
                registro_sag=(payload.get("registro_sag") or "").strip()[:80],
                exenta=Decimal("0.00"),
                descuento=total_descuento,
                total_documento=total_bruto,
                nota=(payload.get("nota") or sync_note)[:200],
                creado_por=user,
            )
            if lleva_cai:
                asignar_rango(factura, exigir_rango=True)

            doc_ref = f"{factura.serie}-{factura.numero}" if factura.numero else factura.codigo
            ub_veh = ubicacion_de_vehiculo(vehicle)
            lineas_movil = []
            for pl in prepared_lines:
                _k, cu_out, ct_out = registrar_kardex_salida(
                    producto=pl["carga_linea"].producto,
                    ubicacion=ub_veh,
                    cantidad=pl["cantidad"],
                    tipo_movimiento=TipoKardex.VENTA,
                    documento=doc_ref,
                    lote=pl["carga_linea"].lote,
                    nota=f"Venta móvil {factura.codigo} · {cliente.nombre}",
                    usuario=user,
                    fecha=emitida_local_en,
                )
                lineas_movil.append(
                    FacturaLinea(
                        factura=factura,
                        carga_linea=pl["carga_linea"],
                        cantidad=pl["cantidad"],
                        codigo_articulo=pl["codigo_articulo"],
                        descripcion=pl["descripcion"],
                        categoria_nombre=pl["categoria_nombre"],
                        unidad_medida=pl["unidad_medida"],
                        unidades=pl["unidades"],
                        libras=pl["libras"],
                        precio=pl["precio"],
                        precio_lista=pl["precio_lista"],
                        precio_aplicado=pl["precio_aplicado"],
                        descuento_unitario=pl["descuento_unitario"],
                        descuento_total=pl["descuento_total"],
                        tipo_precio=pl["tipo_precio"],
                        uso_precio_especial=pl["uso_precio_especial"],
                        uso_descuento_manual=pl["uso_descuento_manual"],
                        descuento=pl["descuento"],
                        tasa_impuesto=pl["tasa_impuesto"],
                        base_imponible=pl["base_imponible"],
                        impuesto_monto=pl["impuesto_monto"],
                        importe=pl["importe"],
                        costo_unitario=cu_out,
                        costo_total=ct_out,
                    )
                )
            FacturaLinea.objects.bulk_create(lineas_movil)

            Pago.objects.create(
                factura=factura,
                forma=forma_pago,
                monto=total_bruto,
                referencia=(payload.get("referencia_pago") or "")[:80],
                creado_por=user,
            )

            factura = cerrar_documento(factura)
            contabilizar_factura(factura, usuario=user)

            MovimientoVehiculo.objects.bulk_create(
                [
                    MovimientoVehiculo(
                        vehiculo=vehicle,
                        carga=carga,
                        producto=pl["carga_linea"].producto,
                        cantidad=pl["cantidad"],
                        unidad=pl["unidad_medida"],
                        tipo=TipoMovimientoVehiculo.VENTA_RUTA,
                        factura=factura,
                        vendedor=user,
                        secuencia_local=secuencia_local,
                        fecha=emitida_local_en,
                    )
                    for pl in prepared_lines
                ]
            )
            for prod_bc, precio_ap, costo_ref_bc in ventas_bajo_costo:
                registrar_auditoria(
                    usuario=user,
                    modulo="FACTURACION",
                    accion="VENTA_BAJO_COSTO_AUTORIZADA",
                    detalle=(
                        f"Venta móvil bajo costo autorizada en {factura.codigo} ({cliente.nombre}): "
                        f"{prod_bc.nombre} a L {precio_ap:.2f} (costo ref. L {costo_ref_bc:.2f}). "
                        f"Motivo: {motivo_venta_bajo_costo}"
                    ),
                    referencia=doc_ref,
                    monto=precio_ap,
                    origen="ANDROID",
                )
            registrar_auditoria(
                usuario=user,
                modulo="FACTURACION",
                accion="FACTURA_EMITIDA",
                detalle=f"Factura móvil {factura.codigo} para {cliente.nombre}.",
                referencia=factura.codigo,
                monto=factura.total_documento,
                origen="ANDROID",
            )
            return factura

    try:
        factura = run_with_sqlite_retry(_ejecutar_tx)

    except IntegrityError:
        existing = Factura.objects.filter(mobile_uuid=uid).first()
        if existing is not None:
            return {
                "uuid": str(uid),
                "status": "already_synced",
                "factura_id": existing.id,
                "codigo": existing.codigo,
                "estado_sincronizacion": existing.estado_sincronizacion,
                "recibido_en": existing.creado_en.isoformat(),
                "message": "Factura ya sincronizada previamente.",
                "reason": None,
                "fiscal_sar": _build_fiscal_sar_block(existing),
            }
        raise
    except LookupError as exc:
        inc_id = _registrar_incidente(
            uid,
            user,
            vehicle,
            dispositivo_id,
            secuencia_local,
            "conflicto_inventario",
            str(exc),
            payload,
        )
        return {
            "uuid": str(uid),
            "status": "conflict",
            "factura_id": None,
            "codigo": None,
            "incident_id": inc_id,
            "recibido_en": timezone.now().isoformat(),
            "message": str(exc),
            "reason": "conflicto_inventario",
        }
    except FacturaError as exc:
        msg_lower = exc.message.lower()
        if "costo" in msg_lower:
            reason = "venta_bajo_costo"
        elif "descuento" in msg_lower:
            reason = "descuento_invalido"
        elif "precio mínimo" in msg_lower:
            reason = "precio_bajo_minimo"
        else:
            reason = "cai_no_disponible"
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": exc.message,
            "reason": reason,
        }
    except ValueError as exc:
        return {
            "uuid": str(uid),
            "status": "rejected",
            "factura_id": None,
            "codigo": None,
            "recibido_en": timezone.now().isoformat(),
            "message": str(exc),
            "reason": "validacion_fallida",
        }

    return {
        "uuid": str(uid),
        "status": "synced",
        "factura_id": factura.id,
        "codigo": factura.codigo,
        "estado_sincronizacion": factura.estado_sincronizacion,
        "es_documento_fiscal": factura.es_documento_fiscal,
        "recibido_en": factura.creado_en.isoformat(),
        "message": sync_note or "Factura sincronizada correctamente.",
        "reason": None,
        "fiscal_sar": _build_fiscal_sar_block(factura),
    }


class MobileInvoiceCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        _require_mobile_access(request.user)
        result = procesar_factura_movil(request.data, request.user)
        code_map = {
            "synced": status.HTTP_201_CREATED,
            "already_synced": status.HTTP_200_OK,
            "conflict": status.HTTP_409_CONFLICT,
            "rejected": status.HTTP_400_BAD_REQUEST,
        }
        return Response(result, status=code_map.get(result["status"], status.HTTP_400_BAD_REQUEST))


class MobileInvoiceBatchSyncView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        _require_mobile_access(request.user)
        raw_list = request.data.get("invoices")
        if not isinstance(raw_list, list) or not raw_list:
            return Response(
                {"detail": "Envía una lista en el campo 'invoices' con al menos una factura."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Process in sequence order if secuencia_local is supplied
        indexed = list(enumerate(raw_list))
        indexed.sort(
            key=lambda pair: (
                pair[1].get("secuencia_local") is None if isinstance(pair[1], dict) else True,
                pair[1].get("secuencia_local") if isinstance(pair[1], dict) and isinstance(pair[1].get("secuencia_local"), int) else 0,
                pair[0],
            )
        )

        results = []
        summary = {"synced": 0, "already_synced": 0, "conflict": 0, "rejected": 0}
        for _orig_idx, item in indexed:
            res = procesar_factura_movil(item, request.user)
            results.append(res)
            summary[res["status"]] = summary.get(res["status"], 0) + 1

        return Response(
            {
                "server_time": timezone.now().isoformat(),
                "summary": summary,
                "results": results,
            },
            status=status.HTTP_200_OK,
        )


class MobileSyncStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        _require_mobile_access(request.user)
        vehicle = _assigned_vehicle(request.user)
        today = timezone.localdate()
        carga = (
            (
                Carga.objects.filter(vehiculo=vehicle, fecha=today, retorno__isnull=True)
                .exclude(estado__in=[EstadoCarga.CERRADA, EstadoCarga.CANCELADA])
                .order_by("-id")
                .first()
                or Carga.objects.filter(vehiculo=vehicle, fecha=today).order_by("-id").first()
            )
            if vehicle
            else None
        )

        facturas_qs = Factura.objects.filter(origen=OrigenFactura.ANDROID, creado_por=request.user)
        if vehicle:
            facturas_qs = facturas_qs.filter(vehiculo=vehicle)

        last_seq = facturas_qs.filter(fecha=today).aggregate(m=Max("secuencia_local"))["m"]
        conflictos = IncidenteSincronizacion.objects.filter(vendedor=request.user, resuelto=False)

        return Response(
            {
                "server_time": timezone.now().isoformat(),
                "vehiculo_id": vehicle.id if vehicle else None,
                "carga_hoy": (
                    {"transfer_id": carga.id, "estado": carga.estado, "fecha": carga.fecha.isoformat()}
                    if carga
                    else None
                ),
                "facturas_sincronizadas_hoy": facturas_qs.filter(fecha=today).count(),
                "facturas_sincronizadas_total": facturas_qs.count(),
                "ultima_secuencia_hoy": last_seq,
                "conflictos_pendientes": [
                    {
                        "incident_id": inc.id,
                        "uuid": str(inc.mobile_uuid),
                        "tipo_conflicto": inc.tipo_conflicto,
                        "mensaje": inc.mensaje,
                        "creado_en": inc.creado_en.isoformat(),
                    }
                    for inc in conflictos[:20]
                ],
            }
        )
