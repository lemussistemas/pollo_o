import random
import time
from decimal import Decimal

from django.db import OperationalError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from accounts.audit import registrar_auditoria

from .kardex import (
    _d2,
    costo_vigente_producto,
    registrar_kardex_entrada,
    registrar_kardex_salida,
    registrar_kardex_traslado,
)
from .models import (
    AlertaStockMinimo,
    EstadoJornadaBodega,
    EstadoTemperatura,
    Existencia,
    JornadaBodega,
    Movimiento,
    StockBodega,
    TipoKardex,
    TipoMovimiento,
    TipoUbicacion,
    Ubicacion,
    clave_de,
)


class StockError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)


def exigir_bodega_abierta(accion="introducir o sacar productos"):
    """Bloquea entradas/salidas físicas de bodega si la jornada de bodega no está abierta."""
    if not JornadaBodega.objects.filter(estado=EstadoJornadaBodega.ABIERTA).exists():
        raise StockError(
            f"La bodega está cerrada. Abre la jornada de Bodega antes de {accion}."
        )


def ubicacion_default():
    ub, _ = Ubicacion.objects.get_or_create(
        codigo="bodega-principal",
        defaults={"nombre": "Bodega Normal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL, "activa": True},
    )
    return ub


def ubicacion_cuarto_frio():
    ub, _ = Ubicacion.objects.get_or_create(
        codigo="cuarto-frio",
        defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO, "activa": True},
    )
    return ub


def ubicacion_bodega_seca():
    ub, _ = Ubicacion.objects.get_or_create(
        codigo="bodega-seca",
        defaults={"nombre": "Bodega Seca", "tipo": TipoUbicacion.BODEGA_SECA, "activa": True},
    )
    return ub


def asegurar_tres_bodegas():
    return [ubicacion_default(), ubicacion_cuarto_frio(), ubicacion_bodega_seca()]


def validar_regla_termica(
    producto,
    ubicacion_destino,
    estado_temperatura=None,
    ubicacion_origen=None,
):
    """Bloquea ingresar o trasladar producto CONGELADO, proveniente de Cuarto Frío o asignado a Cuarto Frío hacia Bodega Seca."""
    if ubicacion_destino is None or ubicacion_destino.tipo != TipoUbicacion.BODEGA_SECA:
        return
    es_congelado = (estado_temperatura or "").strip().upper() == EstadoTemperatura.CONGELADO
    origen_cuarto_frio = bool(
        ubicacion_origen is not None
        and getattr(ubicacion_origen, "tipo", None) == TipoUbicacion.CUARTO_FRIO
    )
    asignada_cuarto_frio = bool(
        producto is not None
        and getattr(producto, "bodega_asignada_id", None)
        and getattr(producto.bodega_asignada, "tipo", None) == TipoUbicacion.CUARTO_FRIO
    )
    if es_congelado or origen_cuarto_frio or asignada_cuarto_frio:
        nombre_prod = getattr(producto, "nombre", "el producto")
        raise StockError(
            f"Regla térmica: no se permite ingresar ni trasladar '{nombre_prod}' "
            f"(CONGELADO o de Cuarto Frío) hacia Bodega Seca."
        )


def es_cliente_pollolandia(cliente) -> bool:
    if cliente is None:
        return False
    nombre = (getattr(cliente, "nombre", "") or "").strip().lower()
    return "pollolandia" in nombre


def _fmt_qty(val: Decimal) -> str:
    d = Decimal(val or 0).quantize(Decimal("0.001"))
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def verificar_stock_minimo(producto, ubicacion, *, origen="", referencia="", usuario=None):
    """Evalúa existencia < stock_minimo por producto y bodega; genera o resuelve alerta a Bodega y Gerencia."""
    if producto is None or ubicacion is None:
        return None
    from accounts.models import AlertaSistema, CategoriaAlerta, SeveridadAlerta

    sb = StockBodega.objects.filter(producto=producto, ubicacion=ubicacion).first()
    if sb is not None and sb.stock_minimo is not None and sb.stock_minimo > Decimal("0"):
        stock_min = sb.stock_minimo
    elif producto.stock_minimo is not None and producto.stock_minimo > Decimal("0"):
        stock_min = producto.stock_minimo
    else:
        stock_min = producto.minima or Decimal("0.000")

    abierta = AlertaStockMinimo.objects.filter(producto=producto, ubicacion=ubicacion, resuelta=False).first()
    now = timezone.now()

    if stock_min <= Decimal("0"):
        if abierta is not None:
            abierta.resuelta = True
            abierta.resuelta_en = now
            abierta.save(update_fields=["resuelta", "resuelta_en"])
            AlertaSistema.objects.filter(clave_unica=f"stock_min:{abierta.id}", resuelta=False).update(
                resuelta=True,
                resuelta_en=now,
                nota_resolucion="Resuelta automáticamente al desactivar el stock mínimo.",
            )
        return None

    existencia_actual = (
        Existencia.objects.filter(producto=producto, ubicacion=ubicacion).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )

    if existencia_actual < stock_min:
        mensaje = (
            f"Stock bajo: {producto.nombre} "
            f"(Actual: {_fmt_qty(existencia_actual)} / Mínimo: {_fmt_qty(stock_min)}) — requiere abastecimiento"
        )[:255]
        if abierta is not None:
            abierta.existencia_actual = existencia_actual
            abierta.stock_minimo = stock_min
            abierta.origen = (origen or abierta.origen)[:32]
            abierta.referencia = (referencia or abierta.referencia)[:80]
            abierta.mensaje = mensaje
            abierta.save(update_fields=["existencia_actual", "stock_minimo", "origen", "referencia", "mensaje"])
            alerta = abierta
        else:
            alerta = AlertaStockMinimo.objects.create(
                producto=producto,
                ubicacion=ubicacion,
                existencia_actual=existencia_actual,
                stock_minimo=stock_min,
                origen=(origen or "")[:32],
                referencia=(referencia or "")[:80],
                mensaje=mensaje,
            )
            registrar_auditoria(
                usuario=usuario,
                modulo="BODEGA",
                accion="ALERTA_STOCK_MINIMO",
                detalle=mensaje,
                referencia=referencia or (producto.codigo or f"PROD-{producto.id}"),
                origen="WEB",
            )

        sev = SeveridadAlerta.CRITICA if existencia_actual <= Decimal("0") else SeveridadAlerta.ADVERTENCIA
        clave_unica = f"stock_min:{alerta.id}"
        metadata = {
            "producto_id": producto.id,
            "ubicacion_id": ubicacion.id,
            "ubicacion": ubicacion.nombre,
            "existencia": str(existencia_actual),
            "stock_minimo": str(stock_min),
            "roles_destino": ["inventario", "bodega", "gerencia", "admin"],
        }
        alerta_sys = AlertaSistema.objects.filter(clave_unica=clave_unica).first()
        titulo = f"Stock bajo: {producto.nombre}"[:160]
        if alerta_sys is None:
            AlertaSistema.objects.create(
                clave_unica=clave_unica,
                categoria=CategoriaAlerta.INVENTARIO,
                severidad=sev,
                titulo=titulo,
                mensaje=mensaje,
                referencia_tipo="AlertaStockMinimo",
                referencia_id=alerta.id,
                enlace="/bodega",
                metadata=metadata,
            )
        else:
            alerta_sys.categoria = CategoriaAlerta.INVENTARIO
            alerta_sys.severidad = sev
            alerta_sys.titulo = titulo
            alerta_sys.mensaje = mensaje
            alerta_sys.referencia_tipo = "AlertaStockMinimo"
            alerta_sys.referencia_id = alerta.id
            alerta_sys.enlace = "/bodega"
            alerta_sys.metadata = metadata
            if alerta_sys.resuelta:
                alerta_sys.resuelta = False
                alerta_sys.resuelta_por = None
                alerta_sys.resuelta_en = None
                alerta_sys.nota_resolucion = ""
                alerta_sys.leida = False
                alerta_sys.leida_por = None
                alerta_sys.leida_en = None
            alerta_sys.save()
        return alerta

    if abierta is not None:
        abierta.existencia_actual = existencia_actual
        abierta.resuelta = True
        abierta.resuelta_en = now
        abierta.save(update_fields=["existencia_actual", "resuelta", "resuelta_en"])
        AlertaSistema.objects.filter(clave_unica=f"stock_min:{abierta.id}", resuelta=False).update(
            resuelta=True,
            resuelta_en=now,
            nota_resolucion="Resuelta automáticamente al reabastecer por encima del mínimo.",
        )
    return None


def run_with_sqlite_retry(fn, *args, max_attempts=5, **kwargs):
    """Reintenta transacciones críticas ante bloqueos transitorios de SQLite WAL."""
    for attempt in range(max_attempts):
        try:
            return fn(*args, **kwargs)
        except OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt >= max_attempts - 1:
                raise
            delay = min(0.25, 0.05 * (2 ** attempt)) + random.uniform(0.0, 0.025)
            time.sleep(delay)


def existencias_bodega_fefo(producto, hoy=None):
    """Devuelve existencias vigentes en Bodega Principal / Cuarto Frío ordenadas por FEFO."""
    fecha_ref = hoy or timezone.localdate()
    return list(
        Existencia.objects.select_for_update()
        .filter(producto=producto, cantidad__gt=0)
        .filter(
            Q(ubicacion__isnull=True)
            | Q(ubicacion__tipo__in=[TipoUbicacion.BODEGA_PRINCIPAL, TipoUbicacion.CUARTO_FRIO])
        )
        .filter(Q(fecha_vencimiento__isnull=True) | Q(fecha_vencimiento__gte=fecha_ref))
        .order_by(F("fecha_vencimiento").asc(nulls_last=True), "id")
    )


@transaction.atomic
def aplicar_movimiento(
    movimiento,
    *,
    registrar_kardex=True,
    kardex_tipo=None,
    documento="",
    recalcular_cpp=None,
):
    if movimiento.ubicacion_id is None:
        movimiento.ubicacion = ubicacion_default()
        if movimiento.pk:
            movimiento.save(update_fields=["ubicacion"])

    if movimiento.tipo in (TipoMovimiento.INGRESO, TipoMovimiento.RETORNO):
        validar_regla_termica(
            movimiento.producto,
            movimiento.ubicacion,
            estado_temperatura=movimiento.estado_temperatura,
        )

    prev_global_qty = (
        Existencia.objects.filter(producto=movimiento.producto).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )
    prev_loc_qty = (
        Existencia.objects.filter(producto=movimiento.producto, ubicacion=movimiento.ubicacion).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )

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

    costo_base = costo_vigente_producto(movimiento.producto, fallback=movimiento.costo_unitario)
    if existencia is None:
        existencia = Existencia.objects.create(
            ubicacion=movimiento.ubicacion,
            producto=movimiento.producto,
            lote=movimiento.lote,
            fecha_vencimiento=movimiento.fecha_vencimiento,
            codigo_barra=movimiento.codigo_barra or movimiento.producto.codigo_barra or "",
            clave=clave,
            cantidad=Decimal("0"),
            costo_unitario=movimiento.costo_unitario or costo_base,
        )
        existencia = Existencia.objects.select_for_update().get(pk=existencia.pk)

    if movimiento.codigo_barra:
        existencia.codigo_barra = movimiento.codigo_barra.strip()
        if not movimiento.producto.codigo_barra:
            movimiento.producto.codigo_barra = existencia.codigo_barra
            movimiento.producto.save(update_fields=["codigo_barra"])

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

    if registrar_kardex and movimiento.cantidad > 0:
        doc_ref = documento or f"MOV-{movimiento.id:05d}" if movimiento.pk else documento
        if movimiento.tipo in (TipoMovimiento.INGRESO, TipoMovimiento.RETORNO):
            should_recalc = (
                bool(recalcular_cpp)
                if recalcular_cpp is not None
                else bool(movimiento.tipo == TipoMovimiento.INGRESO and movimiento.costo_unitario and movimiento.costo_unitario > 0)
            )
            k_tipo = kardex_tipo or TipoKardex.INGRESO
            k_row = registrar_kardex_entrada(
                producto=movimiento.producto,
                ubicacion=movimiento.ubicacion,
                cantidad=movimiento.cantidad,
                costo_unitario=movimiento.costo_unitario if movimiento.costo_unitario > 0 else None,
                tipo_movimiento=k_tipo,
                documento=doc_ref,
                lote=movimiento.lote,
                nota=movimiento.nota,
                usuario=movimiento.creado_por,
                recalcular_cpp=should_recalc,
                actualizar_ultimo_costo=bool(movimiento.costo_unitario and movimiento.costo_unitario > 0 and k_tipo in (TipoKardex.COMPRA, TipoKardex.INGRESO)),
                fallback_global_qty=prev_global_qty,
                fallback_loc_qty=prev_loc_qty,
            )
            existencia.costo_unitario = k_row.saldo_costo_promedio
            existencia.save(update_fields=["costo_unitario"])
            if movimiento.pk:
                movimiento.costo_unitario = k_row.entrada_costo_unitario
                movimiento.costo_total = k_row.entrada_costo_total
                movimiento.save(update_fields=["costo_unitario", "costo_total"])
        else:
            k_tipo = kardex_tipo or (
                TipoKardex.MERMA if movimiento.tipo == TipoMovimiento.SALIDA_DANADO else TipoKardex.AJUSTE_SALIDA
            )
            _k_row, cu_out, ct_out = registrar_kardex_salida(
                producto=movimiento.producto,
                ubicacion=movimiento.ubicacion,
                cantidad=movimiento.cantidad,
                tipo_movimiento=k_tipo,
                documento=doc_ref,
                lote=movimiento.lote,
                nota=movimiento.nota,
                usuario=movimiento.creado_por,
                fallback_global_qty=prev_global_qty,
                fallback_loc_qty=prev_loc_qty,
            )
            if movimiento.pk:
                movimiento.costo_unitario = cu_out
                movimiento.costo_total = ct_out
                movimiento.save(update_fields=["costo_unitario", "costo_total"])
    elif not registrar_kardex and movimiento.costo_unitario and movimiento.costo_unitario > 0:
        existencia.costo_unitario = movimiento.costo_unitario
        existencia.save(update_fields=["costo_unitario"])
        if movimiento.pk and movimiento.costo_total == 0:
            movimiento.costo_total = _d2(movimiento.cantidad * movimiento.costo_unitario)
            movimiento.save(update_fields=["costo_total"])

    verificar_stock_minimo(
        movimiento.producto,
        movimiento.ubicacion,
        origen=movimiento.tipo,
        referencia=documento or (f"MOV-{movimiento.id:05d}" if movimiento.pk else ""),
        usuario=movimiento.creado_por,
    )
    return existencia


def trasladar_ubicacion(*, existencia_id, cantidad, ubicacion_destino, usuario, nota="", documento=""):
    return run_with_sqlite_retry(
        _trasladar_ubicacion_atomic,
        existencia_id=existencia_id,
        cantidad=cantidad,
        ubicacion_destino=ubicacion_destino,
        usuario=usuario,
        nota=nota,
        documento=documento,
    )


@transaction.atomic
def _trasladar_ubicacion_atomic(*, existencia_id, cantidad, ubicacion_destino, usuario, nota="", documento=""):
    if cantidad <= Decimal("0"):
        raise StockError("La cantidad a trasladar debe ser mayor que cero.")
    origen = (
        Existencia.objects.select_for_update()
        .select_related("producto__bodega_asignada", "ubicacion")
        .filter(pk=existencia_id)
        .first()
    )
    if origen is None:
        raise StockError("Existencia de origen no encontrada.")
    if origen.fecha_vencimiento and origen.fecha_vencimiento < timezone.localdate():
        raise StockError(
            f"El lote {origen.lote or 'seleccionado'} de {origen.producto.nombre} "
            f"está vencido ({origen.fecha_vencimiento:%Y-%m-%d}) y no puede despacharse."
        )
    ub_origen = origen.ubicacion or ubicacion_default()
    if ub_origen.id == ubicacion_destino.id:
        raise StockError("La ubicación destino debe ser distinta a la de origen.")
    ultimo_mov_temp = (
        Movimiento.objects.filter(
            producto=origen.producto,
            ubicacion=ub_origen,
            lote=origen.lote,
            estado_temperatura__isnull=False,
        )
        .order_by("-creado_en", "-id")
        .values_list("estado_temperatura", flat=True)
        .first()
    )
    validar_regla_termica(
        origen.producto,
        ubicacion_destino,
        estado_temperatura=ultimo_mov_temp,
        ubicacion_origen=ub_origen,
    )
    if origen.cantidad < cantidad:
        raise StockError(
            f"No hay suficiente existencia en {ub_origen.nombre} "
            f"(disponible: {origen.cantidad})."
        )

    prev_global_qty = (
        Existencia.objects.filter(producto=origen.producto).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )
    prev_orig_qty = (
        Existencia.objects.filter(producto=origen.producto, ubicacion=ub_origen).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )
    prev_dest_qty = (
        Existencia.objects.filter(producto=origen.producto, ubicacion=ubicacion_destino).aggregate(t=Sum("cantidad"))["t"]
        or Decimal("0.000")
    )

    cu = costo_vigente_producto(origen.producto, fallback=origen.costo_unitario)
    ct = _d2(cantidad * cu)

    origen.cantidad -= cantidad
    origen.costo_unitario = cu
    origen.save(update_fields=["cantidad", "costo_unitario"])

    mov_salida = Movimiento.objects.create(
        ubicacion=ub_origen,
        tipo=TipoMovimiento.TRASLADO,
        producto=origen.producto,
        lote=origen.lote,
        fecha_vencimiento=origen.fecha_vencimiento,
        codigo_barra=origen.codigo_barra,
        cantidad=cantidad,
        costo_unitario=cu,
        costo_total=ct,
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
        costo_unitario=cu,
        costo_total=ct,
        nota=f"Traslado desde {ub_origen.nombre}. {nota}".strip()[:200],
        creado_por=usuario,
    )
    destino = aplicar_movimiento(mov_entrada, registrar_kardex=False)

    doc_ref = documento or f"TRS-{mov_salida.id:05d}"
    registrar_kardex_traslado(
        producto=origen.producto,
        ubicacion_origen=ub_origen,
        ubicacion_destino=ubicacion_destino,
        cantidad=cantidad,
        costo_unitario=cu,
        documento=doc_ref,
        lote=origen.lote,
        nota=nota,
        usuario=usuario,
        fallback_global_qty=prev_global_qty,
        fallback_orig_qty=prev_orig_qty,
        fallback_dest_qty=prev_dest_qty,
    )
    verificar_stock_minimo(
        origen.producto,
        ub_origen,
        origen="traslado",
        referencia=doc_ref,
        usuario=usuario,
    )
    verificar_stock_minimo(
        origen.producto,
        ubicacion_destino,
        origen="traslado",
        referencia=doc_ref,
        usuario=usuario,
    )
    return origen, destino, mov_salida, mov_entrada
