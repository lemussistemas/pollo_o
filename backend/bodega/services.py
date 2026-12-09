from decimal import Decimal

from django.db import transaction

from .models import Existencia, Movimiento, TipoMovimiento, TipoUbicacion, Ubicacion, clave_de


class StockError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)


def ubicacion_default():
    ub, _ = Ubicacion.objects.get_or_create(
        codigo="bodega-principal",
        defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL},
    )
    return ub


@transaction.atomic
def aplicar_movimiento(movimiento):
    if movimiento.ubicacion_id is None:
        movimiento.ubicacion = ubicacion_default()
        if movimiento.pk:
            movimiento.save(update_fields=["ubicacion"])

    clave = clave_de(movimiento.lote, movimiento.fecha_vencimiento, movimiento.ubicacion_id)
    # Compatibilidad con existencias legacy que no tenían prefijo U<id>
    existencia = (
        Existencia.objects.select_for_update()
        .filter(producto=movimiento.producto, clave=clave)
        .first()
    )
    if existencia is None:
        legacy_clave = clave_de(movimiento.lote, movimiento.fecha_vencimiento, None)
        existencia = (
            Existencia.objects.select_for_update()
            .filter(producto=movimiento.producto, clave=legacy_clave)
            .first()
        )
        if existencia is not None:
            existencia.ubicacion = movimiento.ubicacion
            existencia.clave = clave

    if existencia is None:
        existencia = Existencia.objects.create(
            ubicacion=movimiento.ubicacion,
            producto=movimiento.producto,
            lote=movimiento.lote,
            fecha_vencimiento=movimiento.fecha_vencimiento,
            codigo_barra=movimiento.codigo_barra or movimiento.producto.codigo_barra or "",
            clave=clave,
            cantidad=Decimal("0"),
            costo_unitario=movimiento.costo_unitario or movimiento.producto.costo_ultimo or Decimal("0"),
        )
        existencia = Existencia.objects.select_for_update().get(pk=existencia.pk)

    if movimiento.codigo_barra:
        existencia.codigo_barra = movimiento.codigo_barra.strip()
        if not movimiento.producto.codigo_barra:
            movimiento.producto.codigo_barra = existencia.codigo_barra
            movimiento.producto.save(update_fields=["codigo_barra"])

    if movimiento.costo_unitario and movimiento.costo_unitario > 0:
        existencia.costo_unitario = movimiento.costo_unitario
        movimiento.producto.costo_ultimo = movimiento.costo_unitario
        movimiento.producto.save(update_fields=["costo_ultimo"])

    if movimiento.tipo in (TipoMovimiento.INGRESO, TipoMovimiento.RETORNO):
        existencia.cantidad += movimiento.cantidad
    elif existencia.cantidad < movimiento.cantidad:
        raise StockError(
            f"Stock insuficiente en {movimiento.ubicacion.nombre} para {movimiento.producto.nombre}: "
            f"disponible {existencia.cantidad}, requerido {movimiento.cantidad}."
        )
    else:
        existencia.cantidad -= movimiento.cantidad

    if existencia.cantidad < 0:
        raise StockError("La operación dejaría inventario negativo y fue bloqueada.")

    existencia.save(
        update_fields=["ubicacion", "cantidad", "lote", "fecha_vencimiento", "codigo_barra", "clave", "costo_unitario"]
    )
    return existencia


@transaction.atomic
def trasladar_ubicacion(*, existencia_id, cantidad, ubicacion_destino, usuario, nota=""):
    if cantidad <= Decimal("0"):
        raise StockError("La cantidad a trasladar debe ser mayor que cero.")
    origen = Existencia.objects.select_for_update().select_related("producto", "ubicacion").filter(pk=existencia_id).first()
    if origen is None:
        raise StockError("Existencia de origen no encontrada.")
    if origen.ubicacion_id == ubicacion_destino.id:
        raise StockError("La ubicación destino debe ser distinta a la de origen.")
    if origen.cantidad < cantidad:
        raise StockError(
            f"No hay suficiente existencia en {origen.ubicacion.nombre if origen.ubicacion_id else 'Bodega'} "
            f"(disponible: {origen.cantidad})."
        )
    origen.cantidad -= cantidad
    origen.save(update_fields=["cantidad"])

    mov_salida = Movimiento.objects.create(
        ubicacion=origen.ubicacion or ubicacion_default(),
        tipo=TipoMovimiento.TRASLADO,
        producto=origen.producto,
        lote=origen.lote,
        fecha_vencimiento=origen.fecha_vencimiento,
        codigo_barra=origen.codigo_barra,
        cantidad=cantidad,
        costo_unitario=origen.costo_unitario,
        nota=f"Traslado hacia {ubicacion_destino.nombre}. {nota}".strip()[:200],
        creado_por=usuario,
    )
    mov_entrada = Movimiento.objects.create(
        ubicacion=ubicacion_destino,
        tipo=TipoMovimiento.INGRESO,
        producto=origen.producto,
        lote=origen.lote,
        fecha_vencimiento=origen.fecha_vencimiento,
        codigo_barra=origen.codigo_barra,
        cantidad=cantidad,
        costo_unitario=origen.costo_unitario,
        nota=f"Traslado desde {origen.ubicacion.nombre if origen.ubicacion_id else 'Bodega'}. {nota}".strip()[:200],
        creado_por=usuario,
    )
    destino = aplicar_movimiento(mov_entrada)
    return origen, destino, mov_salida, mov_entrada
