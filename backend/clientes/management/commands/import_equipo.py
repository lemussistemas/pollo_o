from django.core.management.base import BaseCommand

from clientes.equipo_import import import_equipo


class Command(BaseCommand):
    help = "Carga el inventario de equipo asignado a clientes."

    def add_arguments(self, parser):
        parser.add_argument("archivo")

    def handle(self, *args, **options):
        saved = import_equipo(options["archivo"])
        self.stdout.write(f"equipos {saved}")
