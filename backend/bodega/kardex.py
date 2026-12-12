from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from productos.models import Producto

from .models import Existencia, KardexMovimiento, TipoKardex, TipoUbicacion, Ubicacion

ZERO_QTY = Decimal("0.000")
ZERO_COST = Decimal("0.0000")
ZERO_MONEY = Decimal("0.00")


def _d2(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _d3(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _d4(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def ubicacion_principal() -> Ubicacion:
    ub, _ = Ubicacion.objects.get_or_create(
        codigo="bodega-principal",
        defaults={"nombre": "Bodega Principal", "tipo": TipoUbicacion.BODEGA_PRINCIPAL, "activa": True},
    )
    return ub


def ubicacion_de_punto(punto) -> Ubicacion:
    ub, _ = Ubicacion.objects.get_or_create(
        codigo=f"pos-{punto.code}",
        defaults={
            "nombre": f"POS · {punto.name}",
            "tipo": TipoUbicacion.PUNTO_VENTA,
            "punto_venta": punto,
            "activa": True,
        },
    )
    if ub.punto_venta_id != punto.id:
        ub.punto_venta = punto
        ub.save(update_fields=["punto_venta"])
    return ub


def ubicacion_de_vehiculo(vehiculo) -> Ubicacion:
    ub, _ = Ubicacion.objects.get_or_create(
        codigo=f"veh-{vehiculo.codigo}",
        defaults={
            "nombre": f"Camión · {vehiculo.nombre}",
            "tipo": TipoUbicacion.VEHICULO,
            "vehiculo": vehiculo,
            "activa": True,
        },
    )
    if ub.vehiculo_id != vehiculo.id:
        ub.vehiculo = vehiculo
        ub.save(update_fields=["vehiculo"])
    return ub


def costo_vigente_producto(producto: Producto, fallback=None) -> Decimal:
    if producto.costo_promedio and producto.costo_promedio > 0:
        return _d4(producto.costo_promedio)
    if fallback is not None and Decimal(str(fallback or 0)) > 0:
        return _d4(fallback)
    if producto.costo_ultimo and producto.costo_ultimo > 0:
        return _d4(producto.costo_ultimo)
    return ZERO_COST


def _saldos_actuales(producto: Producto, ubicacion: Ubicacion, *, fallback_global_qty=None, fallback_loc_qty=None):
    ultimo_global = (
        KardexMovimiento.objects.filter(producto=producto).order_by("-id").first()
    )
    if ultimo_global is not None:
        prev_qty = ultimo_global.saldo_cantidad
        prev_cpp = ultimo_global.saldo_costo_promedio
        prev_val = ultimo_global.saldo_valor_total
        if prev_cpp <= 0 and producto.costo_promedio > 0:
            prev_cpp = _d4(producto.costo_promedio)
    else:
        if fallback_global_qty is not None:
            prev_qty = max(ZERO_QTY, _d3(fallback_global_qty))
        else:
            prev_qty = (
                Existencia.objects.filter(producto=producto).aggregate(t=Sum("cantidad"))["t"]
                or ZERO_QTY
            )
            prev_qty = max(ZERO_QTY, _d3(prev_qty))
        prev_cpp = costo_vigente_producto(producto)
        prev_val = _d2(prev_qty * prev_cpp)

    ultimo_loc = (
        KardexMovimiento.objects.filter(producto=producto, ubicacion=ubicacion).order_by("-id").first()
    )
    if ultimo_loc is not None:
        prev_loc_qty = ultimo_loc.saldo_ubicacion_cantidad
        prev_loc_val = ultimo_loc.saldo_ubicacion_valor
    else:
        if fallback_loc_qty is not None:
            prev_loc_qty = max(ZERO_QTY, _d3(fallback_loc_qty))
        else:
            prev_loc_qty = (
                Existencia.objects.filter(producto=producto, ubicacion=ubicacion).aggregate(t=Sum("cantidad"))["t"]
                or ZERO_QTY
            )
            prev_loc_qty = max(ZERO_QTY, _d3(prev_loc_qty))
        prev_loc_val = _d2(prev_loc_qty * prev_cpp)

    return prev_qty, prev_cpp, prev_val, prev_loc_qty, prev_loc_val


@transaction.atomic
def registrar_kardex_entrada(
    *,
    producto: Producto,
    ubicacion: Ubicacion | None,
    cantidad,
    costo_unitario=None,
    tipo_movimiento: str = TipoKardex.COMPRA,
    documento: str = "",
    lote: str = "",
    nota: str = "",
    usuario=None,
    recalcular_cpp: bool = True,
    actualizar_ultimo_costo: bool = False,
    fecha=None,
    fallback_global_qty=None,
    fallback_loc_qty=None,
) -> KardexMovimiento:
    qty = _d3(cantidad)
    if qty <= ZERO_QTY:
        raise ValueError("La cantidad de entrada en Kárdex debe ser mayor que cero.")

    ub = ubicacion or ubicacion_principal()
    prod = Producto.objects.select_for_update().get(pk=producto.pk)
    prev_qty, prev_cpp, prev_val, prev_loc_qty, _prev_loc_val = _saldos_actuales(
        prod,
        ub,
        fallback_global_qty=fallback_global_qty,
        fallback_loc_qty=fallback_loc_qty,
    )

    cu_in = _d4(costo_unitario) if costo_unitario not in (None, "") else ZERO_COST
    if cu_in <= ZERO_COST:
        cu_in = prev_cpp

    ct_in = _d2(qty * cu_in)
    new_qty = _d3(prev_qty + qty)
    new_val = _d2(prev_val + ct_in)

    if recalcular_cpp and new_qty > ZERO_QTY and (cu_in > ZERO_COST or prev_val > ZERO_MONEY):
        new_cpp = (new_val / new_qty).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    else:
        new_cpp = prev_cpp if prev_cpp > ZERO_COST else cu_in

    update_fields = []
    if new_cpp != prod.costo_promedio:
        prod.costo_promedio = new_cpp
        update_fields.append("costo_promedio")
    if actualizar_ultimo_costo and cu_in > ZERO_COST and cu_in != prod.costo_ultimo:
        prod.costo_ultimo = cu_in
        update_fields.append("costo_ultimo")
    if update_fields:
        prod.save(update_fields=update_fields)
    if new_cpp > ZERO_COST:
        Existencia.objects.filter(producto=prod).update(costo_unitario=new_cpp)

    new_loc_qty = _d3(prev_loc_qty + qty)
    new_loc_val = _d2(new_loc_qty * new_cpp)

    user_obj = usuario if getattr(usuario, "is_authenticated", False) else None
    return KardexMovimiento.objects.create(
        fecha=fecha or timezone.now(),
        producto=prod,
        ubicacion=ub,
        documento=(documento or "")[:100],
        tipo_movimiento=tipo_movimiento,
        entrada_cantidad=qty,
        entrada_costo_unitario=cu_in,
        entrada_costo_total=ct_in,
        salida_cantidad=ZERO_QTY,
        salida_costo_unitario=ZERO_COST,
        salida_costo_total=ZERO_MONEY,
        saldo_cantidad=new_qty,
        saldo_costo_promedio=new_cpp,
        saldo_valor_total=new_val,
        saldo_ubicacion_cantidad=new_loc_qty,
        saldo_ubicacion_valor=new_loc_val,
        lote=(lote or "")[:40],
        nota=(nota or "")[:255],
        creado_por=user_obj,
    )


@transaction.atomic
def registrar_kardex_salida(
    *,
    producto: Producto,
    ubicacion: Ubicacion | None,
    cantidad,
    tipo_movimiento: str = TipoKardex.VENTA,
    documento: str = "",
    lote: str = "",
    nota: str = "",
    usuario=None,
    costo_unitario_override=None,
    fecha=None,
    fallback_global_qty=None,
    fallback_loc_qty=None,
):
    qty = _d3(cantidad)
    if qty <= ZERO_QTY:
        raise ValueError("La cantidad de salida en Kárdex debe ser mayor que cero.")

    ub = ubicacion or ubicacion_principal()
    prod = Producto.objects.select_for_update().get(pk=producto.pk)
    prev_qty, prev_cpp, prev_val, prev_loc_qty, prev_loc_val = _saldos_actuales(
        prod,
        ub,
        fallback_global_qty=fallback_global_qty,
        fallback_loc_qty=fallback_loc_qty,
    )

    if costo_unitario_override is not None and Decimal(str(costo_unitario_override)) > 0:
        cu_out = _d4(costo_unitario_override)
    else:
        cu_out = prev_cpp if prev_cpp > ZERO_COST else costo_vigente_producto(prod)

    ct_out = _d2(qty * cu_out)

    new_qty = max(ZERO_QTY, _d3(prev_qty - qty))
    if new_qty == ZERO_QTY:
        new_val = ZERO_MONEY
        new_cpp = cu_out
    else:
        new_val = max(ZERO_MONEY, _d2(prev_val - ct_out))
        new_cpp = prev_cpp if prev_cpp > ZERO_COST else cu_out

    new_loc_qty = max(ZERO_QTY, _d3(prev_loc_qty - qty))
    if new_loc_qty == ZERO_QTY:
        new_loc_val = ZERO_MONEY
    else:
        new_loc_val = max(ZERO_MONEY, _d2(prev_loc_val - ct_out))

    user_obj = usuario if getattr(usuario, "is_authenticated", False) else None
    row = KardexMovimiento.objects.create(
        fecha=fecha or timezone.now(),
        producto=prod,
        ubicacion=ub,
        documento=(documento or "")[:100],
        tipo_movimiento=tipo_movimiento,
        entrada_cantidad=ZERO_QTY,
        entrada_costo_unitario=ZERO_COST,
        entrada_costo_total=ZERO_MONEY,
        salida_cantidad=qty,
        salida_costo_unitario=cu_out,
        salida_costo_total=ct_out,
        saldo_cantidad=new_qty,
        saldo_costo_promedio=new_cpp,
        saldo_valor_total=new_val,
        saldo_ubicacion_cantidad=new_loc_qty,
        saldo_ubicacion_valor=new_loc_val,
        lote=(lote or "")[:40],
        nota=(nota or "")[:255],
        creado_por=user_obj,
    )
    return row, cu_out, ct_out


@transaction.atomic
def registrar_kardex_traslado(
    *,
    producto: Producto,
    ubicacion_origen: Ubicacion | None,
    ubicacion_destino: Ubicacion,
    cantidad,
    costo_unitario=None,
    documento: str = "",
    lote: str = "",
    nota: str = "",
    usuario=None,
    fecha=None,
    fallback_global_qty=None,
    fallback_orig_qty=None,
    fallback_dest_qty=None,
):
    """
    Traslado interno entre ubicaciones (Bodega Principal <-> Cuarto Frío <-> POS <-> Camiones).
    Mueve cantidades y valor monetario manteniendo intacto el costo promedio ponderado,
    sin generar utilidad ni pérdida.
    """
    qty = _d3(cantidad)
    if qty <= ZERO_QTY:
        raise ValueError("La cantidad a trasladar en Kárdex debe ser mayor que cero.")

    ub_orig = ubicacion_origen or ubicacion_principal()
    ub_dest = ubicacion_destino
    prod = Producto.objects.select_for_update().get(pk=producto.pk)

    prev_qty, prev_cpp, prev_val, prev_orig_qty, prev_orig_val = _saldos_actuales(
        prod,
        ub_orig,
        fallback_global_qty=fallback_global_qty,
        fallback_loc_qty=fallback_orig_qty,
    )
    _, _, _, prev_dest_qty, prev_dest_val = _saldos_actuales(
        prod,
        ub_dest,
        fallback_global_qty=fallback_global_qty,
        fallback_loc_qty=fallback_dest_qty,
    )

    cu = prev_cpp if prev_cpp > ZERO_COST else costo_vigente_producto(prod, fallback=costo_unitario)
    ct = _d2(qty * cu)
    ts = fecha or timezone.now()
    user_obj = usuario if getattr(usuario, "is_authenticated", False) else None

    mid_global_qty = max(ZERO_QTY, _d3(prev_qty - qty))
    mid_global_val = ZERO_MONEY if mid_global_qty == ZERO_QTY else max(ZERO_MONEY, _d2(prev_val - ct))

    new_orig_qty = max(ZERO_QTY, _d3(prev_orig_qty - qty))
    new_orig_val = ZERO_MONEY if new_orig_qty == ZERO_QTY else max(ZERO_MONEY, _d2(prev_orig_val - ct))

    nota_salida = f"Hacia {ub_dest.nombre}" + (f" · {nota}" if nota else "")
    k_salida = KardexMovimiento.objects.create(
        fecha=ts,
        producto=prod,
        ubicacion=ub_orig,
        documento=(documento or "")[:100],
        tipo_movimiento=TipoKardex.TRASLADO_SALIDA,
        entrada_cantidad=ZERO_QTY,
        entrada_costo_unitario=ZERO_COST,
        entrada_costo_total=ZERO_MONEY,
        salida_cantidad=qty,
        salida_costo_unitario=cu,
        salida_costo_total=ct,
        saldo_cantidad=mid_global_qty,
        saldo_costo_promedio=cu,
        saldo_valor_total=mid_global_val,
        saldo_ubicacion_cantidad=new_orig_qty,
        saldo_ubicacion_valor=new_orig_val,
        lote=(lote or "")[:40],
        nota=nota_salida[:255],
        creado_por=user_obj,
    )

    # Saldo global regresa exactamente al saldo anterior (sin utilidad ni pérdida)
    final_global_qty = _d3(mid_global_qty + qty)
    final_global_val = _d2(mid_global_val + ct)
    new_dest_qty = _d3(prev_dest_qty + qty)
    new_dest_val = _d2(prev_dest_val + ct)

    nota_entrada = f"Desde {ub_orig.nombre}" + (f" · {nota}" if nota else "")
    k_entrada = KardexMovimiento.objects.create(
        fecha=ts,
        producto=prod,
        ubicacion=ub_dest,
        documento=(documento or "")[:100],
        tipo_movimiento=TipoKardex.TRASLADO_ENTRADA,
        entrada_cantidad=qty,
        entrada_costo_unitario=cu,
        entrada_costo_total=ct,
        salida_cantidad=ZERO_QTY,
        salida_costo_unitario=ZERO_COST,
        salida_costo_total=ZERO_MONEY,
        saldo_cantidad=final_global_qty,
        saldo_costo_promedio=cu,
        saldo_valor_total=final_global_val,
        saldo_ubicacion_cantidad=new_dest_qty,
        saldo_ubicacion_valor=new_dest_val,
        lote=(lote or "")[:40],
        nota=nota_entrada[:255],
        creado_por=user_obj,
    )
    return k_salida, k_entrada, cu, ct
