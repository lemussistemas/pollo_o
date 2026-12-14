from django.core.management.base import BaseCommand

from libros.cierre_automatico import ejecutar_cierre_automatico_jornada


class Command(BaseCommand):
    help = (
        "Ejecuta el cierre automático de jornada para operaciones de días anteriores "
        "(camiones sin regreso, cajas abiertas y cierre diario faltante)."
    )

    def handle(self, *args, **options):
        resultado = ejecutar_cierre_automatico_jornada(origen="CRON_MEDIANOCHE")
        self.stdout.write(
            self.style.SUCCESS(
                f"Cierre automático ({resultado['fecha_ejecucion']}): "
                f"{len(resultado['cargas_cerradas'])} carga(s), "
                f"{len(resultado['cajas_cerradas'])} caja(s), "
                f"{len(resultado['cierres_diarios_generados'])} cierre(s) diario(s)."
            )
        )
