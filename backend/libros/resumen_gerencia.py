from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from bodega.models import Existencia
from facturacion.models import EstadoFactura, Factura, FacturaLinea

from .models import SnapshotInventarioDiario


def _q2(val):
    return (val or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q3(val):
    return (val or Decimal("0.000")).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def capturar_snapshot_inventario_diario(fecha=None):
    """
    Captura de forma inmutable la foto del inventario al inicio del día operativo.
    Si ya existe un snapshot para `fecha`, lo devuelve sin recalcular.
    Usa get_or_create + manejo de IntegrityError para concurrencia segura.
    """
    dia = fecha or timezone.localdate()
    existente = SnapshotInventarioDiario.objects.filter(fecha=dia).first()
    if existente is not None:
        return existente

    existencias = (
        Existencia.objects.filter(cantidad__gt=0)
        .select_related("producto")
        .only(
            "cantidad",
            "costo_unitario",
            "producto_id",
            "producto__precio_base",
            "producto__costo_promedio",
            "producto__costo_ultimo",
        )
    )

    skus = set()
    total_unidades = Decimal("0.000")
    costo_total = Decimal("0.00")
    valor_venta = Decimal("0.00")

    for ex in existencias:
        cant = ex.cantidad or Decimal("0.000")
        if cant <= 0:
            continue
        skus.add(ex.producto_id)
        total_unidades += cant
        costo_u = (
            ex.costo_unitario
            if (ex.costo_unitario is not None and ex.costo_unitario > 0)
            else (ex.producto.costo_referencia or Decimal("0.00"))
        )
        precio_u = ex.producto.precio_base or Decimal("0.00")
        costo_total += cant * costo_u
        valor_venta += cant * precio_u

    costo_total_q = _q2(costo_total)
    valor_venta_q = _q2(valor_venta)
    ganancia_esperada_q = _q2(valor_venta_q - costo_total_q)

    defaults = {
        "total_productos_skus": len(skus),
        "total_unidades_iniciales": _q3(total_unidades),
        "costo_total_inventario": costo_total_q,
        "valor_venta_esperado": valor_venta_q,
        "ganancia_esperada_sin_descuento": ganancia_esperada_q,
    }

    try:
        with transaction.atomic():
            snapshot, _ = SnapshotInventarioDiario.objects.get_or_create(
                fecha=dia,
                defaults=defaults,
            )
            return snapshot
    except IntegrityError:
        return SnapshotInventarioDiario.objects.get(fecha=dia)


def serializar_snapshot_inventario(snapshot):
    if snapshot is None:
        return None
    return {
        "fecha": snapshot.fecha.isoformat(),
        "total_productos_skus": snapshot.total_productos_skus,
        "total_unidades_iniciales": f"{_q3(snapshot.total_unidades_iniciales):.3f}",
        "costo_total_inventario": f"{_q2(snapshot.costo_total_inventario):.2f}",
        "valor_venta_esperado": f"{_q2(snapshot.valor_venta_esperado):.2f}",
        "ganancia_esperada_sin_descuento": f"{_q2(snapshot.ganancia_esperada_sin_descuento):.2f}",
    }


def calcular_metricas_ganancia_dia(dia):
    """
    Calcula con precisión Decimal y Coalesce las métricas de ganancia bruta del día:
    - ventas_totales_netas (total_documento de facturas vigentes)
    - costo_de_lo_vendido (COGS histórico congelado en FacturaLinea.costo_total)
    - ganancia_bruta (ventas_totales_netas - costo_de_lo_vendido)
    - margen_bruto_porcentaje (protegido contra división por cero)
    - total_descuentos_otorgados
    """
    ventas_agg = Factura.objects.filter(fecha=dia, estado=EstadoFactura.VIGENTE).aggregate(
        ventas_netas=Coalesce(Sum("total_documento"), Decimal("0.00")),
    )
    ventas_totales_netas = _q2(ventas_agg["ventas_netas"])

    lineas_agg = FacturaLinea.objects.filter(
        factura__fecha=dia,
        factura__estado=EstadoFactura.VIGENTE,
    ).aggregate(
        cogs=Coalesce(Sum("costo_total"), Decimal("0.00")),
        desc_total=Coalesce(Sum("descuento_total"), Decimal("0.00")),
        desc=Coalesce(Sum("descuento"), Decimal("0.00")),
    )
    costo_de_lo_vendido = _q2(lineas_agg["cogs"])
    total_descuentos_otorgados = _q2(
        lineas_agg["desc_total"] if lineas_agg["desc_total"] > 0 else lineas_agg["desc"]
    )
    ganancia_bruta = _q2(ventas_totales_netas - costo_de_lo_vendido)

    if ventas_totales_netas <= Decimal("0.00"):
        margen_bruto_porcentaje = Decimal("0.00")
    else:
        margen_bruto_porcentaje = _q2((ganancia_bruta / ventas_totales_netas) * Decimal("100.00"))

    return {
        "ventas_totales_netas": ventas_totales_netas,
        "costo_de_lo_vendido": costo_de_lo_vendido,
        "ganancia_bruta": ganancia_bruta,
        "margen_bruto_porcentaje": margen_bruto_porcentaje,
        "total_descuentos_otorgados": total_descuentos_otorgados,
    }
