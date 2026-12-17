from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.alertas_service import evaluar_alertas_sistema
from bodega.models import Existencia, StockBodega
from bodega.services import asegurar_tres_bodegas, verificar_stock_minimo
from productos.models import Producto

ALTA_ROTACION_KEYWORDS = (
    "pollo",
    "pechuga",
    "alita",
    "ala",
    "muslo",
    "pierna",
    "menudo",
    "molleja",
    "huevo",
    "salchicha",
    "mortadela",
    "jamon",
    "embutido",
)


def _es_alta_rotacion(nombre: str) -> bool:
    txt = (nombre or "").lower()
    return any(k in txt for k in ALTA_ROTACION_KEYWORDS)


class Command(BaseCommand):
    help = (
        "Puebla únicamente la base de datos local con cantidades genéricas realistas "
        "de inventario, stock mínimo/máximo y 3 productos bajo mínimo para pruebas."
    )

    def handle(self, *args, **options):
        ub_normal, _ub_frio, _ub_seca = asegurar_tres_bodegas()
        productos = list(
            Producto.objects.filter(activo=True, es_servicio=False)
            .select_related("bodega_asignada")
            .order_by("id")
        )

        if not productos:
            self.stdout.write(self.style.WARNING("No hay productos activos para poblar."))
            return

        total = 0
        alta_rotacion = 0
        resto = 0
        sin_maximo = 0
        bajo_minimo = []

        with transaction.atomic():
            for idx, producto in enumerate(productos):
                ubicacion = producto.bodega_asignada or ub_normal

                if idx < 3:
                    stock_inicial = Decimal("8.000")
                    stock_min = Decimal("15.00")
                    stock_max = Decimal("100.00")
                    bajo_minimo.append(f"{producto.nombre} (Actual: 8 / Mínimo: 15)")
                elif _es_alta_rotacion(producto.nombre):
                    stock_inicial = Decimal("150.000")
                    stock_min = Decimal("30.00")
                    stock_max = Decimal("250.00")
                    alta_rotacion += 1
                else:
                    stock_inicial = Decimal("60.000")
                    stock_min = Decimal("15.00")
                    if idx % 4 == 0:
                        stock_max = None
                        sin_maximo += 1
                    else:
                        stock_max = Decimal("100.00")
                    resto += 1

                producto.stock_minimo = stock_min
                producto.minima = stock_min
                producto.stock_maximo = stock_max
                producto.save(update_fields=["stock_minimo", "minima", "stock_maximo", "actualizado_en"])

                StockBodega.objects.update_or_create(
                    producto=producto,
                    ubicacion=ubicacion,
                    defaults={
                        "stock_minimo": stock_min,
                        "stock_maximo": stock_max,
                    },
                )

                existencias = list(
                    Existencia.objects.filter(producto=producto, ubicacion=ubicacion).order_by("id")
                )
                if existencias:
                    primero = existencias[0]
                    primero.cantidad = stock_inicial
                    if primero.costo_unitario <= 0:
                        primero.costo_unitario = producto.costo_referencia
                    primero.save(update_fields=["cantidad", "costo_unitario"])
                    for extra in existencias[1:]:
                        if extra.cantidad != 0:
                            extra.cantidad = Decimal("0.000")
                            extra.save(update_fields=["cantidad"])
                else:
                    Existencia.objects.create(
                        ubicacion=ubicacion,
                        producto=producto,
                        lote="",
                        cantidad=stock_inicial,
                        costo_unitario=producto.costo_referencia,
                    )

                verificar_stock_minimo(
                    producto,
                    ubicacion,
                    origen="poblar_bodega_local",
                    referencia="LOCAL-SEED",
                )
                total += 1

        evaluar_alertas_sistema()

        self.stdout.write(
            self.style.SUCCESS(
                f"Bodega local poblada: {total} producto(s) "
                f"({alta_rotacion} alta rotación, {resto} resto, {sin_maximo} sin stock_maximo, "
                f"{len(bajo_minimo)} bajo mínimo)."
            )
        )
        for item in bajo_minimo:
            self.stdout.write(self.style.WARNING(f"  - Alerta activa: {item}"))
