from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum

from bodega.models import Existencia, Movimiento, TipoMovimiento
from bodega.services import StockError, aplicar_movimiento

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
    existencia = Existencia.objects.select_for_update().filter(pk=existencia_id, cantidad__gt=0).first()
    if existencia is None or existencia.cantidad < cantidad:
        raise StockError("No hay suficiente existencia para esa carga.")
    linea = CargaLinea.objects.create(
        carga=carga,
        producto=existencia.producto,
        lote=existencia.lote,
        fecha_vencimiento=existencia.fecha_vencimiento,
        cantidad=cantidad,
    )
    movimiento = Movimiento.objects.create(
        tipo=TipoMovimiento.CARGA,
        producto=existencia.producto,
        lote=existencia.lote,
        fecha_vencimiento=existencia.fecha_vencimiento,
        cantidad=cantidad,
        nota=carga.vehiculo.nombre,
        creado_por=usuario,
    )
    aplicar_movimiento(movimiento)
    return linea


@transaction.atomic
def despachar(carga, punto, linea_id, cantidad, usuario):
    carga = _exigir_abierta(carga)
    if cantidad <= Decimal("0"):
        raise StockError("La cantidad tiene que ser mayor que cero.")
    linea = CargaLinea.objects.select_for_update().filter(pk=linea_id, carga=carga).first()
    if linea is None:
        raise StockError("Esa línea no está en esta carga.")
    usado = linea.repartos.aggregate(total=Sum("cantidad"))["total"] or Decimal("0")
    if usado + cantidad > linea.cantidad:
        raise StockError("Esa cantidad ya no está en el vehículo.")
    despacho, _created = Despacho.objects.get_or_create(
        carga=carga,
        punto=punto,
        defaults={"creado_por": usuario},
    )
    DespachoLinea.objects.create(despacho=despacho, linea=linea, cantidad=cantidad)
    return despacho


def _movimiento(tipo, linea, cantidad, nota, usuario):
    movimiento = Movimiento.objects.create(
        tipo=tipo,
        producto=linea.producto,
        lote=linea.lote,
        fecha_vencimiento=linea.fecha_vencimiento,
        cantidad=cantidad,
        nota=nota,
        creado_por=usuario,
    )
    aplicar_movimiento(movimiento)


@transaction.atomic
def regresar(carga, conteo, usuario, dejar_pendiente_gerencia=False):
    carga = _exigir_abierta(carga)
    lineas = list(CargaLinea.objects.select_for_update().filter(carga=carga).order_by("id"))
    if set(conteo) != {linea.id for linea in lineas}:
        raise StockError("Hay que contar cada línea de la carga.")
    retorno = Retorno.objects.create(carga=carga, creado_por=usuario)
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
            _movimiento(TipoMovimiento.RETORNO, linea, pendiente_fisico, carga.vehiculo.nombre, usuario)
        if danado > 0:
            _movimiento(
                TipoMovimiento.SALIDA_DANADO,
                linea,
                danado,
                f"{carga.vehiculo.nombre} · dañado en ruta",
                usuario,
            )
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
