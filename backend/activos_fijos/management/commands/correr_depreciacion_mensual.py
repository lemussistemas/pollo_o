from django.core.management.base import BaseCommand
from django.utils import timezone

from activos_fijos.services import ejecutar_depreciacion_mensual


class Command(BaseCommand):
    help = "Ejecuta de forma idempotente la depreciación mensual en línea recta de los activos fijos."

    def add_arguments(self, parser):
        parser.add_argument("--anio", type=int, default=None, help="Año del período (ej. 2026)")
        parser.add_argument("--mes", type=int, default=None, help="Mes del período (1-12)")

    def handle(self, *args, **options):
        hoy = timezone.localdate()
        anio = options["anio"] or hoy.year
        mes = options["mes"] or hoy.month

        resumen = ejecutar_depreciacion_mensual(anio=anio, mes=mes, usuario=None)
        self.stdout.write(
            self.style.SUCCESS(
                f"Depreciación {mes:02d}/{anio}: procesados={resumen['procesados']}, "
                f"omitidos_ya_depreciados={resumen['omitidos_ya_depreciados']}, "
                f"total={resumen['total_depreciado']}, partida={resumen['partida_numero'] or 'N/A'}"
            )
        )
