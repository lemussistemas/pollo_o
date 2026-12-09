import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from clientes.models import Cliente, PuntoVenta, RutaCliente, ZonaCliente


def _infer_punto(nombre, puntos):
    u = nombre.upper()
    if any(k in u for k in ("BODEGA", "BODEGUITA", "SUPER MERCADO", "MINISUPER", "MINI SUPER", "M/S ", "SUPLIDORA")):
        return puntos.get("bodegas") or puntos["default"]
    if any(k in u for k in ("PUL ", "PULP", "PUL.", "PULPERIA", "PUILP", "PILP")):
        return puntos.get("pulperias") or puntos["default"]
    if any(k in u for k in ("AL CONTADO", "DEPOSITO OLANCHITO")):
        return puntos.get("sala_de_ventas") or puntos["default"]
    return puntos.get("ruta_foranea") or puntos["default"]


def _infer_zona(nombre):
    u = nombre.upper()
    if "TIERRA BLANCA" in u:
        return ZonaCliente.TIERRA_BLANCA
    if "24-MAYO" in u or "24 DE MAYO" in u or "COL. 24" in u or "---24" in u or "--24" in u:
        return ZonaCliente.VEINTICUATRO_DE_MAYO
    return ""


def _infer_ruta(nombre):
    u = nombre.upper()
    if any(k in u for k in ("VALLE ARRIBA", "V. ARRIBA", "V.A", "VALLE ARR")):
        return RutaCliente.VALLE_ARRIBA
    if "OLANCHITO" in u:
        return RutaCliente.OLANCHITO
    return ""


def _norm_code(val):
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return str(int(val)) if val.is_integer() else str(val)
    return str(val).strip()


def _read_rows(path: Path):
    suffix = path.suffix.lower()
    raw_rows = []
    if suffix == ".xls":
        import xlrd

        wb = xlrd.open_workbook(str(path))
        ws = wb.sheet_by_index(0)
        for r in range(ws.nrows):
            vals = [ws.cell_value(r, c) for c in range(ws.ncols)]
            raw_rows.append(vals)
    elif suffix in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(str(path), data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            raw_rows.append(list(row))
    else:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                raw_rows.append(list(row))

    started = False
    rows = []
    for raw in raw_rows:
        if not raw:
            continue
        c0 = _norm_code(raw[0] if len(raw) > 0 else "")
        c1 = str(raw[1] if len(raw) > 1 and raw[1] is not None else "").strip()
        if not started:
            if "CÓDIGO" in c0.upper() or "CODIGO" in c0.upper():
                started = True
            continue
        if not c0 and not c1:
            continue
        rows.append((c0, c1))
    return rows


class Command(BaseCommand):
    help = "Importa o actualiza la lista de clientes desde Excel (.xls/.xlsx) o CSV preservando códigos exactos."

    def add_arguments(self, parser):
        parser.add_argument("archivo", help="Ruta al archivo .xls, .xlsx o .csv de clientes")

    def handle(self, *args, **options):
        path = Path(options["archivo"])
        if not path.exists():
            raise CommandError(f"No existe el archivo: {path}")

        puntos = {p.code: p for p in PuntoVenta.objects.all()}
        if not puntos:
            raise CommandError("No hay puntos de venta cargados. Ejecuta seed_roles primero.")
        puntos["default"] = puntos.get("ruta_foranea") or next(iter(puntos.values()))

        rows = _read_rows(path)
        creados = 0
        actualizados = 0
        duplicados = []
        vistos = set()

        with transaction.atomic():
            existing_map = {c.codigo: c for c in Cliente.objects.exclude(codigo="")}
            for codigo, raw_nombre in rows:
                if not codigo or not raw_nombre:
                    continue
                if codigo in vistos:
                    duplicados.append((codigo, raw_nombre))
                    continue
                vistos.add(codigo)

                nombre = raw_nombre.strip().rstrip(",").strip()[:160]
                codigo_clean = codigo[:20]

                if codigo_clean in existing_map:
                    cli = existing_map[codigo_clean]
                    if cli.nombre != nombre:
                        cli.nombre = nombre
                        cli.save(update_fields=["nombre", "actualizado_en"])
                    actualizados += 1
                else:
                    Cliente.objects.create(
                        codigo=codigo_clean,
                        nombre=nombre,
                        punto=_infer_punto(nombre, puntos),
                        zona=_infer_zona(nombre),
                        ruta=_infer_ruta(nombre),
                        activo=True,
                    )
                    creados += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Clientes procesados: {creados} creados, {actualizados} actualizados, "
                f"{len(duplicados)} duplicados omitidos. Total en base: {Cliente.objects.count()}"
            )
        )
