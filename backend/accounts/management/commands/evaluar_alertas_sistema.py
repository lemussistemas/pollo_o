from django.core.management.base import BaseCommand

from accounts.alertas_service import evaluar_alertas_sistema


class Command(BaseCommand):
    help = "Evalúa y consolida todas las alertas operativas del sistema (stock, lotes, temperatura, CxC, CxP, rutas, flota, RRHH)."

    def handle(self, *args, **options):
        res = evaluar_alertas_sistema()
        self.stdout.write(
            self.style.SUCCESS(
                f"Alertas evaluadas: creadas={res['creadas']}, "
                f"actualizadas={res['actualizadas']}, "
                f"autoresueltas={res['autoresueltas']}, "
                f"activas_total={res['activas_total']}"
            )
        )
