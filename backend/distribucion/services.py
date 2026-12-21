from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from bodega.kardex import (
    costo_vigente_producto,
    registrar_kardex_traslado,
    ubicacion_de_punto,
    ubicacion_de_vehiculo,
)
from bodega.models import Existencia, Movimiento, TipoKardex, TipoMovimiento, TipoUbicacion
from bodega.services import StockError, aplicar_movimiento, ubicacion_default

from .models import Carga, CargaLinea, Despacho, DespachoLinea, Retorno, RetornoLinea


def _exigir_abierta(carga):
    carga = Carga.objects.select_for_update().get(pk=carga.pk)
    if Retorno.objects.filter(carga=carga).exists():
        raise StockError("Esta carga ya regresó.")
    return carga


@transaction.atomic
def agregar_linea(carga, existencia_id, cantidad, usuario):
    carga = _exigir_abierta(carga)
    if cantidad <= Decimal("0"):
        raise StockError("La cantidad tiene que ser mayor que cero.")
    existencia = (
        Existencia.objects.select_for_update()
        .select_related("producto", "ubicacion")
        .filter(pk=existencia_id, cantidad__gt=0)
        .first()
    )
    if existencia is None or existencia.cantidad < cantidad:
        raise StockError("No hay suficiente existencia para esa carga.")
    if existencia.ubicacion_id and existencia.ubicacion.tipo == TipoUbicacion.BODEGA_SECA:
        raise StockError(
            "Los productos de Bodega Seca son exclusivos para el cliente Pollolandia y no pueden cargarse a rutas generales."
        )
    if existencia.ubicacion_id and existencia.ubicacion.tipo not in (
        TipoUbicacion.BODEGA_PRINCIPAL,
        TipoUbicacion.CUARTO_FRIO,
    ):
        raise StockError(
            f"La existencia seleccionada pertenece a {existencia.ubicacion.nombre} y no puede cargarse desde Bodega."
        )
    if existencia.fecha_vencimiento and existencia.fecha_vencimiento < timezone.localdate():
        raise StockError(
            f"El lote {existencia.lote or 'seleccionado'} de {existencia.producto.nombre} "
            f"está vencido ({existencia.fecha_vencimiento:%Y-%m-%d}) y no puede cargarse."
        )
    ub_origen = existencia.ubicacion or ubicacion_default()
    prev_global_qty = (
        Existencia.objects.filter(producto=existencia.producto).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )
    prev_orig_qty = (
        Existencia.objects.filter(producto=existencia.producto, ubicacion=ub_origen).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )
    cu = costo_vigente_producto(existencia.producto, fallback=existencia.costo_unitario)
    linea = CargaLinea.objects.create(
        carga=carga,
        producto=existencia.producto,
        lote=existencia.lote,
        fecha_vencimiento=existencia.fecha_vencimiento,
        cantidad=cantidad,
    )
    movimiento = Movimiento.objects.create(
        ubicacion=ub_origen,
        tipo=TipoMovimiento.CARGA,
        producto=existencia.producto,
        lote=existencia.lote,
        fecha_vencimiento=existencia.fecha_vencimiento,
        cantidad=cantidad,
        costo_unitario=cu,
        nota=carga.vehiculo.nombre,
        creado_por=usuario,
    )
    aplicar_movimiento(movimiento, registrar_kardex=False)
    registrar_kardex_traslado(
        producto=existencia.producto,
        ubicacion_origen=ub_origen,
        ubicacion_destino=ubicacion_de_vehiculo(carga.vehiculo),
        cantidad=cantidad,
        costo_unitario=cu,
        documento=f"CARGA-{carga.id:05d}",
        lote=existencia.lote,
        nota=f"Carga a {carga.vehiculo.nombre}",
        usuario=usuario,
        fallback_global_qty=prev_global_qty,
        fallback_orig_qty=prev_orig_qty,
        fallback_dest_qty=Decimal("0.000"),
    )
    return linea


@transaction.atomic
def despachar(carga, punto, linea_id, cantidad, usuario):
    carga = _exigir_abierta(carga)
    if cantidad <= Decimal("0"):
        raise StockError("La cantidad tiene que ser mayor que cero.")
    linea = CargaLinea.objects.select_for_update().select_related("producto", "carga__vehiculo").filter(pk=linea_id, carga=carga).first()
    if linea is None:
        raise StockError("Esa línea no está en esta carga.")
    if linea.fecha_vencimiento and linea.fecha_vencimiento < timezone.localdate():
        raise StockError(
            f"El lote {linea.lote or 'seleccionado'} de {linea.producto.nombre} "
            f"está vencido ({linea.fecha_vencimiento:%Y-%m-%d}) y no puede despacharse."
        )
    from facturacion.services import en_camion

    _despachado, _vendido, disponible = en_camion(linea)
    if cantidad > disponible:
        raise StockError("Esa cantidad ya no está en el vehículo.")
    despacho, _created = Despacho.objects.get_or_create(
        carga=carga,
        punto=punto,
        defaults={"creado_por": usuario},
    )
    DespachoLinea.objects.create(despacho=despacho, linea=linea, cantidad=cantidad)
    registrar_kardex_traslado(
        producto=linea.producto,
        ubicacion_origen=ubicacion_de_vehiculo(carga.vehiculo),
        ubicacion_destino=ubicacion_de_punto(punto),
        cantidad=cantidad,
        costo_unitario=costo_vigente_producto(linea.producto),
        documento=f"DESP-{despacho.id:05d}",
        lote=linea.lote,
        nota=f"Despacho de {carga.vehiculo.nombre} a {punto.name}",
        usuario=usuario,
    )
    return despacho


def _movimiento(tipo, linea, cantidad, nota, usuario, *, registrar_kardex=True, kardex_tipo=None, documento=""):
    movimiento = Movimiento.objects.create(
        ubicacion=ubicacion_default(),
        tipo=tipo,
        producto=linea.producto,
        lote=linea.lote,
        fecha_vencimiento=linea.fecha_vencimiento,
        cantidad=cantidad,
        costo_unitario=costo_vigente_producto(linea.producto),
        nota=nota,
        creado_por=usuario,
    )
    aplicar_movimiento(
        movimiento,
        registrar_kardex=registrar_kardex,
        kardex_tipo=kardex_tipo,
        documento=documento,
    )
    return movimiento


@transaction.atomic
def regresar(carga, conteo, usuario, dejar_pendiente_gerencia=False):
    carga = _exigir_abierta(carga)
    lineas = list(CargaLinea.objects.select_for_update().select_related("producto").filter(carga=carga).order_by("id"))
    if set(conteo) != {linea.id for linea in lineas}:
        raise StockError("Hay que contar cada línea de la carga.")
    retorno = Retorno.objects.create(carga=carga, creado_por=usuario)
    ub_veh = ubicacion_de_vehiculo(carga.vehiculo)
    ub_bp = ubicacion_default()
    for linea in lineas:
        regresado = conteo[linea.id].quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        if regresado < 0:
            raise StockError("La cantidad tiene que ser cero o mayor.")
        from facturacion.services import en_camion

        _despachado, _vendido, pendiente = en_camion(linea)
        pendiente_fisico = max(pendiente, Decimal("0"))
        if regresado > pendiente_fisico:
            raise StockError("No puede regresar más de lo que sigue en el vehículo.")
        danado = max(pendiente_fisico - regresado, Decimal("0"))
        RetornoLinea.objects.create(retorno=retorno, linea=linea, regresado=regresado, danado=danado)
        if pendiente_fisico > 0:
            _movimiento(
                TipoMovimiento.RETORNO,
                linea,
                pendiente_fisico,
                carga.vehiculo.nombre,
                usuario,
                registrar_kardex=False,
            )
            registrar_kardex_traslado(
                producto=linea.producto,
                ubicacion_origen=ub_veh,
                ubicacion_destino=ub_bp,
                cantidad=pendiente_fisico,
                costo_unitario=costo_vigente_producto(linea.producto),
                documento=f"RET-{retorno.id:05d}",
                lote=linea.lote,
                nota=f"Retorno desde {carga.vehiculo.nombre}",
                usuario=usuario,
            )
        if danado > 0:
            mov_danado = _movimiento(
                TipoMovimiento.SALIDA_DANADO,
                linea,
                danado,
                f"{carga.vehiculo.nombre} · dañado en ruta",
                usuario,
                registrar_kardex=True,
                kardex_tipo=TipoKardex.MERMA,
                documento=f"MERMA-RET-{retorno.id:05d}",
            )
            from libros.motor_contable import contabilizar_merma

            contabilizar_merma(mov_danado, usuario=usuario)
    from .models import EstadoCarga, HistorialTransicion

    estado_anterior = carga.estado
    nuevo_estado = EstadoCarga.PENDIENTE_AUTORIZACION_CIERRE if dejar_pendiente_gerencia else EstadoCarga.CERRADA
    carga.estado = nuevo_estado
    carga.save(update_fields=["estado"])
    HistorialTransicion.objects.create(
        entidad="carga",
        entidad_id=carga.id,
        estado_anterior=estado_anterior or "",
        estado_nuevo=nuevo_estado,
        usuario=usuario,
        origen="web",
        observaciones=(
            f"Retorno físico registrado (Retorno #{retorno.id}); pendiente autorización de Gerencia."
            if dejar_pendiente_gerencia
            else f"Regreso físico aprobado por bodega (Retorno #{retorno.id}). Vehículo liberado."
        ),
    )
    return retorno
