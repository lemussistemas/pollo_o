from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import uuid

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.audit import registrar_auditoria
from accounts.permissions import validar_no_auto_aprobacion
from bodega.models import Existencia
from bodega.services import StockError, existencias_bodega_fefo
from productos.models import Producto

from .models import (
    Carga,
    EncargoGerencia,
    EncargoLinea,
    EstadoCarga,
    EstadoEncargo,
    EstadoSolicitudCarga,
    HistorialTransicion,
    LiquidacionRuta,
    ModalidadJornada,
    MovimientoVehiculo,
    Retorno,
    SolicitudCarga,
    SolicitudCargaLinea,
    TipoMovimientoVehiculo,
    Vehiculo,
)
from .services import agregar_linea


class WorkflowError(StockError):
    """Error controlado en la máquina de estados operativa de distribución."""


RUTAS_VALIDAS = {"olanchito", "valle_arriba"}

TRANSICIONES_ENCARGO = {
    EstadoEncargo.PENDIENTE: {
        EstadoEncargo.RECIBIDO,
        EstadoEncargo.EN_EJECUCION,
        EstadoEncargo.COMPLETADO,
        EstadoEncargo.NO_COMPLETADO,
        EstadoEncargo.CANCELADO,
    },
    EstadoEncargo.RECIBIDO: {
        EstadoEncargo.EN_EJECUCION,
        EstadoEncargo.COMPLETADO,
        EstadoEncargo.NO_COMPLETADO,
        EstadoEncargo.CANCELADO,
    },
    EstadoEncargo.EN_EJECUCION: {
        EstadoEncargo.COMPLETADO,
        EstadoEncargo.NO_COMPLETADO,
        EstadoEncargo.CANCELADO,
    },
    EstadoEncargo.COMPLETADO: set(),
    EstadoEncargo.NO_COMPLETADO: set(),
    EstadoEncargo.CANCELADO: set(),
}


def _to_decimal(valor, campo="cantidad"):
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        raise WorkflowError(f"Valor numérico inválido para {campo}.")
    return dec


def _parse_uuid(raw):
    if raw in (None, ""):
        return None
    if isinstance(raw, uuid.UUID):
        return raw
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError):
        raise WorkflowError("UUID de operación inválido.")


def registrar_transicion(
    entidad,
    entidad_id,
    estado_anterior,
    estado_nuevo,
    usuario=None,
    origen="web",
    operacion_uuid="",
    observaciones="",
):
    return HistorialTransicion.objects.create(
        entidad=entidad,
        entidad_id=entidad_id,
        estado_anterior=estado_anterior or "",
        estado_nuevo=estado_nuevo,
        usuario=usuario,
        origen=origen or "web",
        operacion_uuid=str(operacion_uuid or ""),
        observaciones=observaciones or "",
    )


@transaction.atomic
def crear_solicitud_carga(
    *,
    vendedor,
    vehiculo,
    ruta_solicitada=None,
    modalidad_jornada=ModalidadJornada.RUTA_COMERCIAL,
    fecha_solicitada=None,
    items=None,
    observaciones="",
    mobile_uuid=None,
    origen="web",
):
    parsed_uuid = _parse_uuid(mobile_uuid)
    if parsed_uuid:
        existente = (
            SolicitudCarga.objects.select_related("vehiculo", "vendedor")
            .prefetch_related("lineas__producto")
            .filter(mobile_uuid=parsed_uuid)
            .first()
        )
        if existente is not None:
            return existente, False

    if not vehiculo.activo:
        raise WorkflowError("El vehículo seleccionado está inactivo.")
    if vehiculo.en_mantenimiento:
        raise WorkflowError("Este vehículo está en mantenimiento y no puede recibir cargas ni rutas.")

    ruta = (ruta_solicitada or vehiculo.ruta_predeterminada or "olanchito").strip()
    if ruta not in RUTAS_VALIDAS:
        raise WorkflowError("Ruta solicitada inválida. Debe ser Olanchito o Valle Arriba.")

    if modalidad_jornada not in ModalidadJornada.values:
        raise WorkflowError("Modalidad de jornada inválida.")

    fecha = fecha_solicitada or timezone.localdate()
    items = list(items or [])
    if not items and modalidad_jornada != ModalidadJornada.ENCARGO_GERENCIA:
        raise WorkflowError("Debes solicitar al menos un producto para una ruta comercial o mixta.")

    lineas_validadas = []
    productos_vistos = set()
    for item in items:
        prod_id = item.get("producto_id") or item.get("producto")
        if not prod_id:
            raise WorkflowError("Cada línea debe indicar un producto.")
        producto = Producto.objects.filter(pk=prod_id, activo=True).first()
        if producto is None:
            raise WorkflowError(f"El producto #{prod_id} no existe o está inactivo.")
        cantidad = _to_decimal(item.get("cantidad") or item.get("cantidad_solicitada"), "cantidad")
        if cantidad <= 0:
            raise WorkflowError(f"La cantidad para {producto.nombre} debe ser mayor que cero.")
        if producto.id in productos_vistos:
            raise WorkflowError(f"El producto {producto.nombre} está repetido en la solicitud.")
        productos_vistos.add(producto.id)
        lineas_validadas.append((producto, cantidad, (item.get("observacion") or "").strip()))

    solicitud = SolicitudCarga.objects.create(
        mobile_uuid=parsed_uuid,
        vendedor=vendedor,
        vehiculo=vehiculo,
        ruta_solicitada=ruta,
        modalidad_jornada=modalidad_jornada,
        fecha_solicitada=fecha,
        observaciones=(observaciones or "").strip(),
        estado=EstadoSolicitudCarga.PENDIENTE_APROBACION,
    )
    for producto, cantidad, obs in lineas_validadas:
        SolicitudCargaLinea.objects.create(
            solicitud=solicitud,
            producto=producto,
            cantidad_solicitada=cantidad,
            observacion=obs,
        )

    registrar_transicion(
        entidad="solicitud_carga",
        entidad_id=solicitud.id,
        estado_anterior="",
        estado_nuevo=EstadoSolicitudCarga.PENDIENTE_APROBACION,
        usuario=vendedor,
        origen=origen,
        operacion_uuid=str(parsed_uuid or ""),
        observaciones=f"Solicitud creada para {vehiculo.nombre} ({ruta}, {modalidad_jornada}).",
    )
    return solicitud, True


@transaction.atomic
def revisar_solicitud_gerencia(
    *,
    solicitud,
    decision,
    usuario,
    ruta_aprobada=None,
    modalidad_jornada=None,
    instrucciones="",
    items_modificados=None,
    origen="web",
    modo_emergencia=False,
):
    solicitud = SolicitudCarga.objects.select_for_update().get(pk=solicitud.pk)
    if solicitud.estado not in {
        EstadoSolicitudCarga.BORRADOR,
        EstadoSolicitudCarga.PENDIENTE_APROBACION,
    }:
        raise WorkflowError(
            f"La solicitud {solicitud.codigo} ya fue procesada (estado actual: {solicitud.get_estado_display()})."
        )

    decision = (decision or "").strip().lower()
    if decision not in {"aprobar", "rechazar"}:
        raise WorkflowError("La decisión debe ser 'aprobar' o 'rechazar'.")

    validar_no_auto_aprobacion(
        solicitud.vendedor_id,
        usuario,
        entidad="solicitud de carga",
        emergencia_flag=modo_emergencia,
        motivo_emergencia=instrucciones,
    )

    estado_anterior = solicitud.estado
    ahora = timezone.now()
    solicitud.aprobado_por = usuario
    solicitud.aprobado_en = ahora
    solicitud.instrucciones_gerencia = (instrucciones or "").strip()

    if decision == "rechazar":
        solicitud.estado = EstadoSolicitudCarga.RECHAZADA
        solicitud.save(
            update_fields=[
                "estado",
                "aprobado_por",
                "aprobado_en",
                "instrucciones_gerencia",
                "actualizado_en",
            ]
        )
        registrar_transicion(
            entidad="solicitud_carga",
            entidad_id=solicitud.id,
            estado_anterior=estado_anterior,
            estado_nuevo=EstadoSolicitudCarga.RECHAZADA,
            usuario=usuario,
            origen=origen,
            observaciones=solicitud.instrucciones_gerencia or "Rechazada por gerencia.",
        )
        return solicitud

    ruta_final = (ruta_aprobada or solicitud.ruta_solicitada or solicitud.vehiculo.ruta_predeterminada).strip()
    if ruta_final not in RUTAS_VALIDAS:
        raise WorkflowError("Ruta aprobada inválida.")
    solicitud.ruta_aprobada = ruta_final

    if modalidad_jornada:
        if modalidad_jornada not in ModalidadJornada.values:
            raise WorkflowError("Modalidad de jornada inválida.")
        solicitud.modalidad_jornada = modalidad_jornada

    if items_modificados is not None:
        # Gerencia puede ajustar cantidades, eliminar (cantidad 0) o agregar nuevos productos
        lineas_existentes = {l.producto_id: l for l in solicitud.lineas.all()}
        productos_nuevos_ids = set()
        for item in items_modificados:
            prod_id = int(item.get("producto_id") or item.get("producto"))
            cant = _to_decimal(item.get("cantidad_aprobada", item.get("cantidad", 0)), "cantidad_aprobada")
            if cant < 0:
                raise WorkflowError("La cantidad aprobada no puede ser negativa.")
            obs = (item.get("observacion") or "").strip()
            productos_nuevos_ids.add(prod_id)
            if prod_id in lineas_existentes:
                linea = lineas_existentes[prod_id]
                linea.cantidad_aprobada = cant
                if obs:
                    linea.observacion = obs
                linea.save(update_fields=["cantidad_aprobada", "observacion"])
            elif cant > 0:
                producto = Producto.objects.filter(pk=prod_id, activo=True).first()
                if producto is None:
                    raise WorkflowError(f"El producto #{prod_id} no existe o está inactivo.")
                SolicitudCargaLinea.objects.create(
                    solicitud=solicitud,
                    producto=producto,
                    cantidad_solicitada=Decimal("0"),
                    cantidad_aprobada=cant,
                    observacion=obs or "Agregado por gerencia",
                )
        # Cualquier línea existente omitida en items_modificados queda con 0 aprobada
        for prod_id, linea in lineas_existentes.items():
            if prod_id not in productos_nuevos_ids:
                linea.cantidad_aprobada = Decimal("0")
                linea.save(update_fields=["cantidad_aprobada"])
    else:
        for linea in solicitud.lineas.all():
            linea.cantidad_aprobada = linea.cantidad_solicitada
            linea.save(update_fields=["cantidad_aprobada"])

    tiene_productos = solicitud.lineas.filter(cantidad_aprobada__gt=0).exists()
    if not tiene_productos and solicitud.modalidad_jornada != ModalidadJornada.ENCARGO_GERENCIA:
        raise WorkflowError("Debe quedar al menos un producto aprobado con cantidad mayor que cero.")

    solicitud.estado = EstadoSolicitudCarga.APROBADA
    solicitud.save(
        update_fields=[
            "estado",
            "ruta_aprobada",
            "modalidad_jornada",
            "aprobado_por",
            "aprobado_en",
            "instrucciones_gerencia",
            "actualizado_en",
        ]
    )
    registrar_transicion(
        entidad="solicitud_carga",
        entidad_id=solicitud.id,
        estado_anterior=estado_anterior,
        estado_nuevo=EstadoSolicitudCarga.APROBADA,
        usuario=usuario,
        origen=origen,
        observaciones=solicitud.instrucciones_gerencia or f"Aprobada para ruta {ruta_final}.",
    )
    return solicitud


@transaction.atomic
def chequear_y_despachar_solicitud(
    *,
    solicitud,
    usuario,
    items_preparados=None,
    notas_bodega="",
    origen="web",
):
    solicitud = SolicitudCarga.objects.select_for_update().select_related("vehiculo", "vendedor").get(pk=solicitud.pk)
    from bodega.services import exigir_bodega_abierta

    try:
        exigir_bodega_abierta("despachar una carga desde bodega")
    except StockError as exc:
        raise WorkflowError(exc.message) from exc
    if solicitud.estado not in {
        EstadoSolicitudCarga.APROBADA,
        EstadoSolicitudCarga.EN_PREPARACION,
        EstadoSolicitudCarga.PENDIENTE_CHEQUEO_BODEGA,
        EstadoSolicitudCarga.LISTA_PARA_SALIDA,
    }:
        raise WorkflowError(
            f"La solicitud {solicitud.codigo} debe estar aprobada por Gerencia antes del chequeo de bodega "
            f"(estado actual: {solicitud.get_estado_display()})."
        )

    # Verificar que el vehículo no tenga otra carga abierta sin cerrar (sin importar la fecha)
    otra_abierta = (
        Carga.objects.filter(vehiculo=solicitud.vehiculo, retorno__isnull=True)
        .exclude(
            estado__in=[
                EstadoCarga.CERRADA,
                EstadoCarga.CANCELADA,
                EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
            ]
        )
        .order_by("-fecha", "-id")
        .first()
    )
    if otra_abierta is not None:
        raise WorkflowError(
            f"{solicitud.vehiculo.nombre} tiene una carga abierta del {otra_abierta.fecha.strftime('%d/%m/%Y')} "
            f"(#{otra_abierta.id} · {otra_abierta.get_estado_display()}). Cierra su regreso antes de despachar una nueva carga."
        )

    mapa_preparado = {}
    if items_preparados:
        for item in items_preparados:
            key = item.get("linea_id") or item.get("producto_id")
            if key is not None:
                mapa_preparado[int(key)] = _to_decimal(
                    item.get("cantidad_preparada", item.get("cantidad", 0)),
                    "cantidad_preparada",
                )

    carga = Carga.objects.create(
        vehiculo=solicitud.vehiculo,
        fecha=solicitud.fecha_solicitada,
        creado_por=usuario,
        nota=f"{solicitud.codigo} · {solicitud.observaciones[:150]}".strip(" ·"),
        estado=EstadoCarga.PENDIENTE_CHEQUEO_SALIDA,
        modalidad_jornada=solicitud.modalidad_jornada,
        ruta_autorizada=solicitud.ruta_aprobada or solicitud.ruta_solicitada,
        origen=origen,
    )

    estado_carga_anterior = carga.estado
    lineas_solicitud = list(solicitud.lineas.select_related("producto").all())
    ahora = timezone.now()

    for linea in lineas_solicitud:
        base_cant = linea.cantidad_aprobada if linea.cantidad_aprobada is not None else linea.cantidad_solicitada
        cant_prep = mapa_preparado.get(linea.id, mapa_preparado.get(linea.producto_id, base_cant))
        if cant_prep < 0:
            raise WorkflowError(f"La cantidad preparada para {linea.producto.nombre} no puede ser negativa.")
        linea.cantidad_preparada = cant_prep
        linea.save(update_fields=["cantidad_preparada"])

        if cant_prep <= 0:
            continue

        # Descontar estrictamente de Bodega Principal / Cuarto Frío en orden FEFO excluyendo vencidos
        restante = cant_prep
        existencias = existencias_bodega_fefo(linea.producto)
        disponible_total = sum((e.cantidad for e in existencias), Decimal("0"))
        if disponible_total < restante:
            raise WorkflowError(
                f"Stock vigente insuficiente en bodega para {linea.producto.nombre}: "
                f"disponible {disponible_total}, solicitado para salida {restante}."
            )
        for ex in existencias:
            if restante <= 0:
                break
            tomar = min(ex.cantidad, restante)
            agregar_linea(carga, ex.id, tomar, usuario)
            restante -= tomar

        MovimientoVehiculo.objects.create(
            vehiculo=solicitud.vehiculo,
            carga=carga,
            producto=linea.producto,
            cantidad=cant_prep,
            unidad=linea.producto.unidad,
            tipo=TipoMovimientoVehiculo.CARGA_BODEGA,
            vendedor=solicitud.vendedor,
            fecha=ahora,
        )

    # Aprobar salida y pasar a EN_RUTA
    carga.estado = EstadoCarga.EN_RUTA
    carga.modalidad_jornada = solicitud.modalidad_jornada
    carga.ruta_autorizada = solicitud.ruta_aprobada or solicitud.ruta_solicitada
    carga.chequeo_salida_aprobado = True
    carga.chequeo_salida_por = usuario
    carga.chequeo_salida_en = ahora
    if not carga.confirmada_en:
        carga.confirmada_por = usuario
        carga.confirmada_en = ahora
    carga.save(
        update_fields=[
            "estado",
            "modalidad_jornada",
            "ruta_autorizada",
            "chequeo_salida_aprobado",
            "chequeo_salida_por",
            "chequeo_salida_en",
            "confirmada_por",
            "confirmada_en",
        ]
    )

    estado_sol_anterior = solicitud.estado
    solicitud.estado = EstadoSolicitudCarga.DESPACHADA
    solicitud.chequeado_por = usuario
    solicitud.chequeado_en = ahora
    solicitud.notas_bodega = (notas_bodega or "").strip()
    solicitud.carga = carga
    solicitud.save(
        update_fields=[
            "estado",
            "chequeado_por",
            "chequeado_en",
            "notas_bodega",
            "carga",
            "actualizado_en",
        ]
    )

    registrar_transicion(
        entidad="solicitud_carga",
        entidad_id=solicitud.id,
        estado_anterior=estado_sol_anterior,
        estado_nuevo=EstadoSolicitudCarga.DESPACHADA,
        usuario=usuario,
        origen=origen,
        observaciones=solicitud.notas_bodega or f"Despachada como Carga #{carga.id}.",
    )
    registrar_transicion(
        entidad="carga",
        entidad_id=carga.id,
        estado_anterior=estado_carga_anterior,
        estado_nuevo=EstadoCarga.EN_RUTA,
        usuario=usuario,
        origen=origen,
        observaciones=f"Chequeo de salida aprobado desde {solicitud.codigo}. Ruta: {carga.ruta_autorizada}.",
    )
    return solicitud, carga


def validar_declaracion_regreso(carga, declaracion):
    """Valida que inventario_restante, danados y perdidas sean >= 0 y no superen lo cargado en la ruta."""
    if not isinstance(declaracion, dict):
        return
    lineas_carga = list(carga.lineas.select_related("producto").all())
    cargado_por_producto = {}
    cargado_por_linea = {}
    total_cargado = Decimal("0.000")
    for cl in lineas_carga:
        cargado_por_linea[cl.id] = cl.cantidad
        cargado_por_producto[cl.producto_id] = cargado_por_producto.get(cl.producto_id, Decimal("0.000")) + cl.cantidad
        total_cargado += cl.cantidad

    acum_por_producto = {}
    acum_por_linea = {}
    total_declarado = Decimal("0.000")

    for campo in ("inventario_restante", "danados", "perdidas"):
        raw_items = declaracion.get(campo)
        if raw_items in (None, ""):
            continue
        if not isinstance(raw_items, list):
            raise WorkflowError(f"El campo '{campo}' debe ser una lista de productos y cantidades.")
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                raise WorkflowError(f"Elemento #{idx + 1} en '{campo}' debe ser un objeto con producto y cantidad.")
            if "cantidad" not in item or item.get("cantidad") in (None, ""):
                raise WorkflowError(f"Elemento #{idx + 1} en '{campo}' debe indicar una cantidad.")
            qty = _to_decimal(item.get("cantidad"), f"{campo}[{idx}].cantidad")
            if qty < 0:
                raise WorkflowError(f"La cantidad en '{campo}' no puede ser negativa ({qty}).")

            linea_id_raw = item.get("carga_linea_id") or item.get("linea_id")
            prod_id_raw = item.get("producto_id") or item.get("producto")

            if linea_id_raw not in (None, ""):
                try:
                    lid = int(linea_id_raw)
                except (TypeError, ValueError) as exc:
                    raise WorkflowError(f"carga_linea_id inválido en '{campo}'.") from exc
                if lid not in cargado_por_linea:
                    raise WorkflowError(f"La línea de carga #{lid} en '{campo}' no pertenece a esta ruta.")
                acum_por_linea[lid] = acum_por_linea.get(lid, Decimal("0.000")) + qty
                if acum_por_linea[lid] > cargado_por_linea[lid]:
                    raise WorkflowError(
                        f"Las cantidades declaradas en cierre de ruta ({acum_por_linea[lid]}) "
                        f"superan lo cargado en la línea #{lid} ({cargado_por_linea[lid]})."
                    )
                prod_id_for_line = next(cl.producto_id for cl in lineas_carga if cl.id == lid)
                acum_por_producto[prod_id_for_line] = acum_por_producto.get(prod_id_for_line, Decimal("0.000")) + qty
                if acum_por_producto[prod_id_for_line] > cargado_por_producto[prod_id_for_line]:
                    raise WorkflowError(
                        f"Las cantidades declaradas en cierre de ruta ({acum_por_producto[prod_id_for_line]}) "
                        f"superan lo cargado en la ruta ({cargado_por_producto[prod_id_for_line]})."
                    )
            elif prod_id_raw not in (None, ""):
                try:
                    pid = int(prod_id_raw)
                except (TypeError, ValueError) as exc:
                    raise WorkflowError(f"producto_id inválido en '{campo}'.") from exc
                if pid not in cargado_por_producto:
                    if qty > 0:
                        raise WorkflowError(
                            f"El producto #{pid} declarado en '{campo}' no fue cargado en esta ruta."
                        )
                    continue
                acum_por_producto[pid] = acum_por_producto.get(pid, Decimal("0.000")) + qty
                if acum_por_producto[pid] > cargado_por_producto[pid]:
                    raise WorkflowError(
                        f"Las cantidades declaradas en cierre de ruta para el producto #{pid} "
                        f"({acum_por_producto[pid]}) superan lo cargado en la ruta ({cargado_por_producto[pid]})."
                    )

            total_declarado += qty
            if total_declarado > total_cargado:
                raise WorkflowError(
                    f"El total declarado en cierre de ruta ({total_declarado}) "
                    f"supera el total cargado en la ruta ({total_cargado})."
                )


@transaction.atomic
def finalizar_ruta_vendedor(
    *,
    carga,
    usuario,
    finish_uuid=None,
    declaracion=None,
    origen="android",
):
    """
    Declara el fin de ruta del vendedor de forma idempotente.
    Pasa la carga a `regreso_pendiente_chequeo` para que Bodega verifique el regreso físico.
    NUNCA cierra la carga ni libera el camión a Disponible.
    """
    parsed_uuid = _parse_uuid(finish_uuid)
    if parsed_uuid:
        ya_procesada = Carga.objects.select_for_update().filter(finish_uuid=parsed_uuid).first()
        if ya_procesada is not None:
            return ya_procesada, False

    carga = Carga.objects.select_for_update().select_related("vehiculo").get(pk=carga.pk)

    if Retorno.objects.filter(carga=carga).exists() or carga.estado == EstadoCarga.CERRADA:
        raise WorkflowError("Esta carga ya fue cerrada por bodega.")
    if carga.estado == EstadoCarga.CANCELADA:
        raise WorkflowError("Esta carga está cancelada.")
    if carga.estado == EstadoCarga.REGRESO_PENDIENTE_CHEQUEO:
        return carga, False

    validar_declaracion_regreso(carga, declaracion)

    estado_anterior = carga.estado
    carga.estado = EstadoCarga.REGRESO_PENDIENTE_CHEQUEO
    if parsed_uuid:
        carga.finish_uuid = parsed_uuid
    carga.regreso_declarado_por = usuario
    carga.regreso_declarado_en = timezone.now()
    carga.declaracion_regreso = declaracion if isinstance(declaracion, dict) else {}
    carga.save(
        update_fields=[
            "estado",
            "finish_uuid",
            "regreso_declarado_por",
            "regreso_declarado_en",
            "declaracion_regreso",
        ]
    )

    obs = ""
    if isinstance(declaracion, dict):
        obs = str(declaracion.get("observaciones") or "").strip()
    registrar_transicion(
        entidad="carga",
        entidad_id=carga.id,
        estado_anterior=estado_anterior,
        estado_nuevo=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
        usuario=usuario,
        origen=origen,
        operacion_uuid=str(parsed_uuid or ""),
        observaciones=obs or "Vendedor finalizó ruta; pendiente chequeo físico de bodega.",
    )
    return carga, True


@transaction.atomic
def cerrar_ruta_gerencia(
    *,
    carga,
    usuario,
    motivo="",
    origen="web",
):
    """
    Permite a Gerencia/Admin cerrar/terminar una ruta activa y enviarla
    directamente al estado `regreso_pendiente_chequeo` para chequeo físico en recepción.
    """
    carga = Carga.objects.select_for_update().select_related("vehiculo").get(pk=carga.pk)

    if (
        Retorno.objects.filter(carga=carga).exists()
        or LiquidacionRuta.objects.filter(carga=carga).exists()
        or carga.estado in (EstadoCarga.CERRADA, EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE)
    ):
        raise WorkflowError("Esta ruta ya fue liquidada o cerrada y no puede terminarse nuevamente.")
    if carga.estado == EstadoCarga.CANCELADA:
        raise WorkflowError("Esta ruta está anulada/cancelada y no puede terminarse.")
    if carga.estado == EstadoCarga.REGRESO_PENDIENTE_CHEQUEO:
        return carga, False
    if carga.estado not in (EstadoCarga.EN_RUTA, EstadoCarga.CONFIRMADA):
        raise WorkflowError(
            f"Solo se pueden terminar rutas activas (estado actual: {carga.get_estado_display()})."
        )

    estado_anterior = carga.estado
    ahora = timezone.now()
    motivo_limpio = (motivo or "").strip()
    nombre_gerente = usuario.get_full_name().strip() or usuario.username

    carga.estado = EstadoCarga.REGRESO_PENDIENTE_CHEQUEO
    carga.regreso_declarado_por = usuario
    carga.regreso_declarado_en = ahora
    carga.declaracion_regreso = {
        "cerrado_por_gerencia": True,
        "cerrado_por_id": usuario.id,
        "cerrado_por_nombre": nombre_gerente,
        "cerrado_en": ahora.isoformat(),
        "observaciones": motivo_limpio
        or "Ruta terminada por Gerencia; pendiente chequeo de carga en recepción.",
    }
    carga.save(
        update_fields=[
            "estado",
            "regreso_declarado_por",
            "regreso_declarado_en",
            "declaracion_regreso",
        ]
    )

    registrar_transicion(
        entidad="carga",
        entidad_id=carga.id,
        estado_anterior=estado_anterior,
        estado_nuevo=EstadoCarga.REGRESO_PENDIENTE_CHEQUEO,
        usuario=usuario,
        origen=origen,
        observaciones=motivo_limpio
        or f"Ruta terminada por Gerencia ({nombre_gerente}); pendiente chequeo de carga en recepción.",
    )
    registrar_auditoria(
        usuario=usuario,
        modulo="DISTRIBUCION",
        accion="RUTA_CERRADA_GERENCIA",
        detalle=(
            f"Ruta/carga #{carga.id} ({carga.vehiculo.nombre}) terminada por Gerencia ({nombre_gerente}) el {ahora.isoformat()}."
            + (f" Motivo: {motivo_limpio}" if motivo_limpio else "")
        ),
        referencia=f"CARGA-{carga.id}",
        origen="WEB",
    )
    return carga, True


@transaction.atomic
def crear_encargo_gerencia(
    *,
    asunto,
    vendedor,
    fecha_prevista,
    usuario,
    vehiculo=None,
    ruta_destino="",
    descripcion="",
    instrucciones="",
    observaciones="",
    items=None,
    origen="web",
):
    asunto = (asunto or "").strip()
    if not asunto:
        raise WorkflowError("El asunto del encargo es obligatorio.")
    encargo = EncargoGerencia.objects.create(
        asunto=asunto,
        descripcion=(descripcion or "").strip(),
        vendedor=vendedor,
        vehiculo=vehiculo,
        ruta_destino=(ruta_destino or "").strip(),
        fecha_prevista=fecha_prevista or timezone.localdate(),
        instrucciones=(instrucciones or "").strip(),
        observaciones=(observaciones or "").strip(),
        estado=EstadoEncargo.PENDIENTE,
        asignado_por=usuario,
    )
    for item in items or []:
        prod_id = item.get("producto_id") or item.get("producto")
        if not prod_id:
            continue
        producto = Producto.objects.filter(pk=prod_id, activo=True).first()
        if producto is None:
            raise WorkflowError(f"El producto #{prod_id} no existe o está inactivo.")
        cant = _to_decimal(item.get("cantidad", 0), "cantidad")
        if cant <= 0:
            raise WorkflowError(f"La cantidad para {producto.nombre} debe ser mayor que cero.")
        EncargoLinea.objects.create(encargo=encargo, producto=producto, cantidad=cant)

    registrar_transicion(
        entidad="encargo",
        entidad_id=encargo.id,
        estado_anterior="",
        estado_nuevo=EstadoEncargo.PENDIENTE,
        usuario=usuario,
        origen=origen,
        observaciones=f"Encargo asignado a {vendedor.get_full_name() or vendedor.username}: {asunto}",
    )
    return encargo


@transaction.atomic
def actualizar_estado_encargo(
    *,
    encargo,
    nuevo_estado,
    usuario,
    resultado="",
    origen="web",
):
    encargo = EncargoGerencia.objects.select_for_update().get(pk=encargo.pk)
    if nuevo_estado not in EstadoEncargo.values:
        raise WorkflowError("Estado de encargo inválido.")
    if nuevo_estado == encargo.estado:
        return encargo
    permitidos = TRANSICIONES_ENCARGO.get(encargo.estado, set())
    if nuevo_estado not in permitidos:
        raise WorkflowError(
            f"No se puede pasar un encargo de '{encargo.get_estado_display()}' a '{nuevo_estado}'."
        )

    estado_anterior = encargo.estado
    ahora = timezone.now()
    encargo.estado = nuevo_estado
    if resultado:
        encargo.resultado_vendedor = resultado.strip()
    if nuevo_estado == EstadoEncargo.RECIBIDO and not encargo.recibido_en:
        encargo.recibido_en = ahora
    if nuevo_estado in {EstadoEncargo.COMPLETADO, EstadoEncargo.NO_COMPLETADO}:
        if not encargo.recibido_en:
            encargo.recibido_en = ahora
        encargo.completado_en = ahora
    encargo.save(
        update_fields=[
            "estado",
            "resultado_vendedor",
            "recibido_en",
            "completado_en",
            "actualizado_en",
        ]
    )
    registrar_transicion(
        entidad="encargo",
        entidad_id=encargo.id,
        estado_anterior=estado_anterior,
        estado_nuevo=nuevo_estado,
        usuario=usuario,
        origen=origen,
        observaciones=resultado.strip() or f"Cambio de estado a {nuevo_estado}.",
    )
    return encargo


def _meta_tiempo_estado(desde_dt, *, es_detenible=True):
    if desde_dt is None:
        return {"estado_desde": None, "horas_en_estado": 0.0, "alerta_24h": False}
    delta_horas = max(0.0, (timezone.now() - desde_dt).total_seconds() / 3600.0)
    horas = round(delta_horas, 1)
    return {
        "estado_desde": desde_dt.isoformat(),
        "horas_en_estado": horas,
        "alerta_24h": bool(es_detenible and delta_horas >= 24.0),
    }


def estado_unico_vehiculo(vehiculo):
    """
    Devuelve un único estado operativo no contradictorio para el vehículo,
    priorizando: mantenimiento > carga abierta > solicitud activa > encargo en ejecución > disponible.
    """
    if vehiculo.en_mantenimiento:
        desde = vehiculo.mantenimiento_desde
        return {
            "codigo": "en_mantenimiento",
            "etiqueta": "En mantenimiento",
            "color": "gray",
            "carga_id": None,
            "solicitud_id": None,
            "ruta_autorizada": vehiculo.ruta_predeterminada,
            "modalidad_jornada": ModalidadJornada.RUTA_COMERCIAL,
            "hora_salida": None,
            "hora_regreso": None,
            "motivo_mantenimiento": vehiculo.motivo_mantenimiento or "",
            **_meta_tiempo_estado(desde, es_detenible=False),
        }

    carga_abierta = (
        Carga.objects.filter(vehiculo=vehiculo)
        .exclude(
            estado__in=[
                EstadoCarga.CERRADA,
                EstadoCarga.CANCELADA,
                EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
            ]
        )
        .order_by("-fecha", "-id")
        .first()
    )
    if carga_abierta is not None:
        ruta = carga_abierta.ruta_autorizada or vehiculo.ruta_predeterminada
        hora_salida = (
            (carga_abierta.chequeo_salida_en or carga_abierta.confirmada_en).isoformat()
            if (carga_abierta.chequeo_salida_en or carga_abierta.confirmada_en)
            else None
        )
        hora_regreso = (
            carga_abierta.regreso_declarado_en.isoformat()
            if carga_abierta.regreso_declarado_en
            else None
        )
        if carga_abierta.estado == EstadoCarga.PENDIENTE_APROBACION:
            return {
                "codigo": "pendiente_aprobacion",
                "etiqueta": "Pendiente aprobación Gerencia",
                "color": "purple",
                "carga_id": carga_abierta.id,
                "solicitud_id": None,
                "ruta_autorizada": ruta,
                "modalidad_jornada": carga_abierta.modalidad_jornada,
                "hora_salida": hora_salida,
                "hora_regreso": None,
                "motivo_mantenimiento": "",
                **_meta_tiempo_estado(carga_abierta.creado_en),
            }
        if carga_abierta.estado == EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE:
            return {
                "codigo": "pendiente_autorizacion_cierre",
                "etiqueta": "Pendiente autorización Gerencia",
                "color": "purple",
                "carga_id": carga_abierta.id,
                "solicitud_id": None,
                "ruta_autorizada": ruta,
                "modalidad_jornada": carga_abierta.modalidad_jornada,
                "hora_salida": hora_salida,
                "hora_regreso": hora_regreso,
                "motivo_mantenimiento": "",
                **_meta_tiempo_estado(carga_abierta.regreso_declarado_en or carga_abierta.creado_en),
            }
        if carga_abierta.estado == EstadoCarga.REGRESO_PENDIENTE_CHEQUEO:
            return {
                "codigo": "regreso_pendiente_chequeo",
                "etiqueta": "Pendiente chequeo regreso",
                "color": "amber",
                "carga_id": carga_abierta.id,
                "solicitud_id": None,
                "ruta_autorizada": ruta,
                "modalidad_jornada": carga_abierta.modalidad_jornada,
                "hora_salida": hora_salida,
                "hora_regreso": hora_regreso,
                "motivo_mantenimiento": "",
                **_meta_tiempo_estado(carga_abierta.regreso_declarado_en or carga_abierta.creado_en),
            }
        if not carga_abierta.chequeo_salida_aprobado and carga_abierta.estado in {
            EstadoCarga.CONFIRMADA,
            EstadoCarga.PENDIENTE_CHEQUEO_SALIDA,
            EstadoCarga.APROBADA,
        }:
            return {
                "codigo": "pendiente_chequeo_salida",
                "etiqueta": "Pendiente chequeo salida",
                "color": "yellow",
                "carga_id": carga_abierta.id,
                "solicitud_id": None,
                "ruta_autorizada": ruta,
                "modalidad_jornada": carga_abierta.modalidad_jornada,
                "hora_salida": hora_salida,
                "hora_regreso": None,
                "motivo_mantenimiento": "",
                **_meta_tiempo_estado(carga_abierta.confirmada_en or carga_abierta.creado_en),
            }
        return {
            "codigo": "en_ruta",
            "etiqueta": "En ruta",
            "color": "blue",
            "carga_id": carga_abierta.id,
            "solicitud_id": None,
            "ruta_autorizada": ruta,
            "modalidad_jornada": carga_abierta.modalidad_jornada,
            "hora_salida": hora_salida,
            "hora_regreso": hora_regreso,
            "motivo_mantenimiento": "",
            **_meta_tiempo_estado(carga_abierta.chequeo_salida_en or carga_abierta.confirmada_en or carga_abierta.creado_en),
        }

    solicitud_activa = (
        SolicitudCarga.objects.filter(
            vehiculo=vehiculo,
            estado__in=[
                EstadoSolicitudCarga.PENDIENTE_APROBACION,
                EstadoSolicitudCarga.APROBADA,
                EstadoSolicitudCarga.EN_PREPARACION,
                EstadoSolicitudCarga.PENDIENTE_CHEQUEO_BODEGA,
                EstadoSolicitudCarga.LISTA_PARA_SALIDA,
            ],
        )
        .order_by("-fecha_solicitada", "-id")
        .first()
    )
    if solicitud_activa is not None:
        if solicitud_activa.estado == EstadoSolicitudCarga.PENDIENTE_APROBACION:
            return {
                "codigo": "pendiente_aprobacion",
                "etiqueta": "Solicitud pendiente Gerencia",
                "color": "purple",
                "carga_id": None,
                "solicitud_id": solicitud_activa.id,
                "ruta_autorizada": solicitud_activa.ruta_solicitada,
                "modalidad_jornada": solicitud_activa.modalidad_jornada,
                "hora_salida": None,
                "hora_regreso": None,
                "motivo_mantenimiento": "",
                **_meta_tiempo_estado(solicitud_activa.creado_en),
            }
        return {
            "codigo": "aprobada_pendiente_bodega",
            "etiqueta": "Aprobada · Pendiente bodega",
            "color": "yellow",
            "carga_id": None,
            "solicitud_id": solicitud_activa.id,
            "ruta_autorizada": solicitud_activa.ruta_aprobada or solicitud_activa.ruta_solicitada,
            "modalidad_jornada": solicitud_activa.modalidad_jornada,
            "hora_salida": None,
            "hora_regreso": None,
            "motivo_mantenimiento": "",
            **_meta_tiempo_estado(solicitud_activa.aprobado_en or solicitud_activa.creado_en),
        }

    encargo_activo = (
        EncargoGerencia.objects.filter(
            vehiculo=vehiculo,
            estado__in=[EstadoEncargo.RECIBIDO, EstadoEncargo.EN_EJECUCION],
        )
        .order_by("-fecha_prevista", "-id")
        .first()
    )
    if encargo_activo is not None:
        return {
            "codigo": "en_encargo_gerencia",
            "etiqueta": "En encargo de gerencia",
            "color": "indigo",
            "carga_id": None,
            "solicitud_id": None,
            "ruta_autorizada": encargo_activo.ruta_destino or vehiculo.ruta_predeterminada,
            "modalidad_jornada": ModalidadJornada.ENCARGO_GERENCIA,
            "hora_salida": encargo_activo.recibido_en.isoformat() if encargo_activo.recibido_en else None,
            "hora_regreso": None,
            "motivo_mantenimiento": "",
            **_meta_tiempo_estado(encargo_activo.recibido_en or encargo_activo.creado_en),
        }

    return {
        "codigo": "disponible",
        "etiqueta": "Disponible",
        "color": "green",
        "carga_id": None,
        "solicitud_id": None,
        "ruta_autorizada": vehiculo.ruta_predeterminada,
        "modalidad_jornada": ModalidadJornada.RUTA_COMERCIAL,
        "hora_salida": None,
        "hora_regreso": None,
        "motivo_mantenimiento": "",
        **_meta_tiempo_estado(None, es_detenible=False),
    }


def _devolver_inventario_carga(carga, usuario, nota_motivo):
    from bodega.models import Movimiento, TipoMovimiento
    from bodega.services import aplicar_movimiento
    from facturacion.services import en_camion

    vehiculo_nombre = (carga.vehiculo.nombre or f"Vehículo #{carga.vehiculo_id}").strip()
    for linea in carga.lineas.select_related("producto").all():
        _despachado, _vendido, restante = en_camion(linea)
        if restante > Decimal("0"):
            mov = Movimiento.objects.create(
                tipo=TipoMovimiento.RETORNO,
                producto=linea.producto,
                lote=linea.lote or "",
                fecha_vencimiento=linea.fecha_vencimiento,
                cantidad=restante,
                nota=f"{vehiculo_nombre} · {nota_motivo}"[:200],
                creado_por=usuario,
            )
            aplicar_movimiento(mov)


@transaction.atomic
def decidir_salida_carga(*, carga, decision, usuario, motivo="", modo_emergencia=False):
    carga = Carga.objects.select_for_update().select_related("vehiculo").get(pk=carga.pk)
    decision = (decision or "").strip().lower()
    if decision not in {"aprobar", "rechazar"}:
        raise WorkflowError("La decisión debe ser 'aprobar' o 'rechazar'.")
    if carga.estado in {EstadoCarga.CERRADA, EstadoCarga.CANCELADA}:
        raise WorkflowError("Esta carga ya fue cerrada o cancelada.")
    validar_no_auto_aprobacion(
        carga.creado_por_id,
        usuario,
        entidad="salida de carga",
        emergencia_flag=modo_emergencia,
        motivo_emergencia=motivo,
    )
    if carga.vehiculo.vendedor_id and carga.vehiculo.vendedor_id != carga.creado_por_id:
        validar_no_auto_aprobacion(
            carga.vehiculo.vendedor_id,
            usuario,
            entidad="salida de carga",
            emergencia_flag=modo_emergencia,
            motivo_emergencia=motivo,
        )

    estado_anterior = carga.estado
    if decision == "aprobar":
        carga.estado = EstadoCarga.PENDIENTE_CHEQUEO_SALIDA
        carga.confirmada_por = usuario
        carga.confirmada_en = timezone.now()
        carga.save(update_fields=["estado", "confirmada_por", "confirmada_en"])
        registrar_transicion(
            entidad="carga",
            entidad_id=carga.id,
            estado_anterior=estado_anterior,
            estado_nuevo=EstadoCarga.PENDIENTE_CHEQUEO_SALIDA,
            usuario=usuario,
            origen="web",
            observaciones=f"Salida aprobada por Gerencia. {motivo}".strip(),
        )
        return carga

    motivo_limpio = (motivo or "").strip()
    if len(motivo_limpio) < 3:
        raise WorkflowError("Indica el motivo del rechazo de la carga.")

    _devolver_inventario_carga(carga, usuario, f"Rechazo Gerencia: {motivo_limpio}")
    carga.estado = EstadoCarga.CANCELADA
    carga.nota = f"{carga.nota} | Rechazada por Gerencia: {motivo_limpio}".strip(" |")[:200]
    carga.save(update_fields=["estado", "nota"])
    SolicitudCarga.objects.filter(carga=carga).update(
        estado=EstadoSolicitudCarga.RECHAZADA,
        instrucciones_gerencia=motivo_limpio[:240],
        aprobado_por=usuario,
        aprobado_en=timezone.now(),
    )
    registrar_transicion(
        entidad="carga",
        entidad_id=carga.id,
        estado_anterior=estado_anterior,
        estado_nuevo=EstadoCarga.CANCELADA,
        usuario=usuario,
        origen="web",
        observaciones=f"Carga rechazada por Gerencia (inventario devuelto a Bodega Principal): {motivo_limpio}",
    )
    return carga


@transaction.atomic
def restablecer_vehiculo_disponible(*, vehiculo, usuario, motivo="Cancelación operativa por Gerencia"):
    from .models import LiquidacionRuta, Retorno

    vehiculo = Vehiculo.objects.select_for_update().get(pk=vehiculo.pk)
    motivo_limpio = (motivo or "Cancelación operativa por Gerencia").strip()[:200]

    cargas_abiertas = list(
        Carga.objects.select_for_update()
        .filter(vehiculo=vehiculo)
        .exclude(
            estado__in=[
                EstadoCarga.CERRADA,
                EstadoCarga.CANCELADA,
                EstadoCarga.PENDIENTE_CONFIRMACION_REGRESO,
            ]
        )
    )
    for carga in cargas_abiertas:
        estado_ant = carga.estado or ""
        ya_descargada = Retorno.objects.filter(carga=carga).exists()
        if ya_descargada:
            carga.estado = EstadoCarga.CERRADA
            carga.nota = f"{carga.nota or ''} | Liberada: {motivo_limpio}".strip(" |")[:200]
            carga.save(update_fields=["estado", "nota"])
            LiquidacionRuta.objects.filter(carga=carga, estado="pendiente_aprobacion").update(
                estado="aprobada",
                autorizado_por=usuario,
                autorizado_en=timezone.now(),
                motivo_gerencia=motivo_limpio[:240],
            )
            registrar_transicion(
                entidad="carga",
                entidad_id=carga.id,
                estado_anterior=estado_ant,
                estado_nuevo=EstadoCarga.CERRADA,
                usuario=usuario,
                origen="web",
                observaciones=f"Vehículo descargado y chequeado liberado a Disponible por Gerencia: {motivo_limpio}",
            )
        else:
            _devolver_inventario_carga(carga, usuario, f"Restablecimiento Gerencia: {motivo_limpio}")
            carga.estado = EstadoCarga.CANCELADA
            carga.nota = f"{carga.nota or ''} | Restablecida: {motivo_limpio}".strip(" |")[:200]
            carga.save(update_fields=["estado", "nota"])
            LiquidacionRuta.objects.filter(carga=carga, estado="pendiente_aprobacion").update(
                estado="rechazada",
                autorizado_por=usuario,
                autorizado_en=timezone.now(),
                motivo_gerencia=motivo_limpio[:240],
            )
            registrar_transicion(
                entidad="carga",
                entidad_id=carga.id,
                estado_anterior=estado_ant,
                estado_nuevo=EstadoCarga.CANCELADA,
                usuario=usuario,
                origen="web",
                observaciones=f"Vehículo restablecido a Disponible por Gerencia: {motivo_limpio}",
            )

    SolicitudCarga.objects.select_for_update().filter(
        vehiculo=vehiculo,
        estado__in=[
            EstadoSolicitudCarga.PENDIENTE_APROBACION,
            EstadoSolicitudCarga.APROBADA,
            EstadoSolicitudCarga.EN_PREPARACION,
            EstadoSolicitudCarga.PENDIENTE_CHEQUEO_BODEGA,
            EstadoSolicitudCarga.LISTA_PARA_SALIDA,
        ],
    ).update(
        estado=EstadoSolicitudCarga.CANCELADA,
        instrucciones_gerencia=f"Restablecido a Disponible: {motivo_limpio}"[:240],
        aprobado_por=usuario,
        aprobado_en=timezone.now(),
    )

    EncargoGerencia.objects.select_for_update().filter(
        vehiculo=vehiculo,
        estado__in=[EstadoEncargo.RECIBIDO, EstadoEncargo.EN_EJECUCION],
    ).update(estado=EstadoEncargo.CANCELADO)

    if vehiculo.en_mantenimiento or vehiculo.motivo_mantenimiento or vehiculo.mantenimiento_desde is not None:
        vehiculo.en_mantenimiento = False
        vehiculo.motivo_mantenimiento = ""
        vehiculo.mantenimiento_desde = None
        vehiculo.save(update_fields=["en_mantenimiento", "motivo_mantenimiento", "mantenimiento_desde"])

    return vehiculo
