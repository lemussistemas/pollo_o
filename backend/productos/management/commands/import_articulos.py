from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from productos.catalog_import import importar_catalogo, seed_categorias


class Command(BaseCommand):
    help = "Importa el catálogo de productos desde Excel (.xlsx) o CSV y siembra las categorías base."

    def add_arguments(self, parser):
        parser.add_argument("archivo", nargs="?", help="Ruta al archivo articulos.xlsx o .csv")
        parser.add_argument("--solo-categorias", action="store_true", help="Solo crea las categorías base")

    def handle(self, *args, **options):
        _, cat_creadas = seed_categorias()
        self.stdout.write(self.style.SUCCESS(f"Categorías base listas (nuevas: {cat_creadas})."))
        if options["solo_categorias"] or not options["archivo"]:
            return
        path = Path(options["archivo"])
        if not path.exists():
            raise CommandError(f"No existe el archivo: {path}")
        with path.open("rb") as fh:
            res = importar_catalogo(fh, filename=path.name)
        if res.get("error"):
            raise CommandError(res["error"])
        out = res["resultado"]
        self.stdout.write(
            self.style.SUCCESS(
                f"Catálogo importado: {out['creados']} creados, {out['actualizados']} actualizados, "
                f"{out['omitidos']} omitidos, {len(out['para_revision'])} marcados para revisión."
            )
        )
