from django.core.management.base import BaseCommand

from clientes.inactividad import evaluar_inactividad_clientes


class Command(BaseCommand):
    help = (
        "Evalúa clientes con más de 30 días (1 mes) sin compras: desactiva precios especiales/"
        "descuentos, regresa el cliente a Cat 1 y registra en historial para notificar a Gerencia."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=30, help="Días de inactividad (default: 30)")
        parser.add_argument("--dry-run", action="store_true", help="Simular sin guardar cambios")

    def handle(self, *args, **options):
        dias = options["dias"]
        dry_run = options["dry_run"]
        res = evaluar_inactividad_clientes(dias=dias, dry_run=dry_run)
        mode = "[DRY-RUN] " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(
                f"{mode}Evaluación completada ({res['fecha_referencia']}, corte < {res['cutoff_date']}): "
                f"{res['evaluados']} cliente(s) evaluado(s), {res['afectados_count']} afectado(s)."
            )
        )
        for item in res["afectados"]:
            self.stdout.write(
                f"  - {item['codigo']} {item['nombre']}: Cat {item['categoria_anterior']} -> Cat 1"
            )
