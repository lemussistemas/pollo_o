from django.core.management.base import BaseCommand
from django.db import transaction

from libros.models import CierreDiario
from libros.resumen_gerencia import calcular_metricas_ganancia_dia


class Command(BaseCommand):
    help = (
        "Puebla de forma idempotente ventas_totales_netas, costo_de_lo_vendido, "
        "ganancia_bruta, margen_bruto_porcentaje y total_descuentos_otorgados "
        "en los registros existentes de CierreDiario."
    )

    def handle(self, *args, **options):
        cierres = list(CierreDiario.objects.all().order_by("fecha"))
        actualizados = 0

        with transaction.atomic():
            for cierre in cierres:
                metricas = calcular_metricas_ganancia_dia(cierre.fecha)
                changed = False
                for field, value in metricas.items():
                    if getattr(cierre, field) != value:
                        setattr(cierre, field, value)
                        changed = True
                if changed:
                    cierre.save(update_fields=list(metricas.keys()))
                    actualizados += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Backfill completado: {len(cierres)} cierre(s) revisado(s), {actualizados} actualizado(s)."
            )
        )
