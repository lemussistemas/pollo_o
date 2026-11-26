from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import load_workbook

from .models import AsignacionEquipo, TomaFisica

SALA = {"sala de ventas", "sala de venta"}


def _text(value):
    return " ".join(str(value or "").split())


def _cliente(value):
    text = _text(value)
    if text.casefold() in SALA:
        return "Sala de ventas"
    if text and text == text.lower():
        return text.title()
    return text


def _date(value):
    if isinstance(value, datetime):
        return value.date(), ""
    if isinstance(value, date):
        return value, ""
    text = _text(value)
    if not text:
        return None, ""
    for pattern in ("%d-%m-%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).date(), ""
        except ValueError:
            continue
    return None, text


def _money(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value)).quantize(Decimal("0.01"))
    text = _text(value).replace("L.", "").replace("l.", "").replace(" ", "")
    text = text.replace("L", "").replace("l", "")
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif text.count(",") > 1:
        head, tail = text.rsplit(",", 1)
        text = head.replace(",", "") + ("." + tail if len(tail) == 2 else tail)
    elif "," in text:
        head, tail = text.split(",", 1)
        text = f"{head}.{tail}" if len(tail) == 2 else head + tail
    try:
        return Decimal(text).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _coord(value, kind):
    text = _text(value).replace(" ", "").replace(",", ".").strip(".")
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    limit = Decimal("90") if kind == "lat" else Decimal("180")
    if abs(number) > limit:
        sign = Decimal("-1") if number < 0 else Decimal("1")
        digits = abs(number)
        number = None
        for _step in range(8):
            digits /= Decimal("10")
            if digits > limit:
                continue
            candidate = sign * digits
            if kind == "lat" and Decimal("12") <= abs(candidate) <= Decimal("17"):
                number = candidate
            elif kind == "lon" and Decimal("80") <= abs(candidate) <= Decimal("90"):
                number = candidate
            break
        if number is None:
            return None
    if kind == "lon" and Decimal("80") <= number <= Decimal("90"):
        number = -number
    if kind == "lat" and not Decimal("-90") <= number <= Decimal("90"):
        return None
    if kind == "lon" and not Decimal("-180") <= number <= Decimal("180"):
        return None
    return number.quantize(Decimal("0.000001"))


def _tipo_nombre(descripcion, marca, modelo):
    raw = (descripcion or "").upper()
    marca = _text(marca)
    modelo = _text(modelo)
    if "FREIDORA" in raw:
        tipo, base = "freidora", "Freidora"
    elif "VITRINA" in raw or "MANTENEDOR" in raw:
        tipo, base = "vitrina", "Vitrina mantenedora"
    elif "CAMARA" in raw:
        tipo, base = "camara", "Cámara vertical"
    elif "DUAL" in raw or "HIBRIDO" in raw or raw.startswith("EQUIPO"):
        tipo, base = "dual", "Equipo dual"
    elif any(word in raw for word in ("CONGELADOR", "FREEZER", "FREZER", "FREEZ")):
        tipo, base = "congelador", "Congelador horizontal"
    else:
        tipo, base = "otro", _text((descripcion or "").replace(":", " ").replace(";", " "))
    brand = marca.title() if marca.isupper() else marca
    pieces = [base, brand]
    visible = _modelo_visible(modelo, brand)
    codigo = _codigo(descripcion)
    if codigo and "-" in codigo and "-" not in visible:
        visible = codigo
    if visible:
        pieces.append(visible)
    return tipo, " ".join(pieces)


def _codigo(descripcion):
    raw = _text(descripcion).replace(";", " ").replace(":", " ").replace("/", " ")
    parts = [
        part
        for part in raw.split()
        if any(character.isdigit() for character in part) and any(character.isalpha() for character in part)
    ]
    return " ".join(parts[:2])


def _modelo_visible(modelo, marca):
    text = _text(modelo).replace(";", " ").replace(":", " ")
    skip = {
        "CONGELADOR",
        "HORIZONTAL",
        "VERTICAL",
        "FREEZER",
        "FREZER",
        "FREEZ",
        "FOGEL",
        "FOG",
        "GRS",
        "LED",
        "MANTENEDORAPOLLO",
    }
    parts = [part for part in text.split() if part.upper() not in skip and part.upper() != marca.upper()]
    if not any(character.isdigit() for character in "".join(parts)) or not any(character.isalpha() for character in "".join(parts)):
        return ""
    return " ".join(parts)


def import_equipo(path):
    book = load_workbook(Path(path), data_only=True)
    sheet = book.active
    headers = {str(sheet.cell(1, column).value or "").strip(): column for column in range(1, sheet.max_column + 1)}

    def cell(row, name):
        column = headers.get(name)
        return sheet.cell(row, column).value if column else None

    saved = 0
    for row in range(2, sheet.max_row + 1):
        sku = _text(cell(row, "SKU Corto"))
        descripcion = _text(cell(row, "Descripcion del equipo"))
        if not sku or not descripcion:
            continue
        instalacion, nota = _date(cell(row, "Fecha de Instalación"))
        entrega, _ignored = _date(cell(row, "Fecha de entrega"))
        venta_fecha, _venta_nota = _date(cell(row, "Fecha de la venta"))
        tipo, nombre = _tipo_nombre(descripcion, cell(row, "Marca"), cell(row, "Modelo"))
        estado = _text(cell(row, "Estatus Toma Fisica 2026")).casefold()
        if estado == "si":
            toma = TomaFisica.CONFIRMADO
        elif estado == "pendiente":
            toma = TomaFisica.PENDIENTE
        else:
            toma = TomaFisica.SIN_TOMA
        latitud = _coord(cell(row, "Latitud"), "lat")
        longitud = _coord(cell(row, "Longitud"), "lon")
        if latitud is None or longitud is None:
            latitud = None
            longitud = None
        AsignacionEquipo.objects.update_or_create(
            sku=sku,
            defaults={
                "serie": _text(cell(row, "Serie")),
                "descripcion": descripcion,
                "nombre": nombre,
                "tipo": tipo,
                "marca": _text(cell(row, "Marca")).title() if _text(cell(row, "Marca")).isupper() else _text(cell(row, "Marca")),
                "modelo": _text(cell(row, "Modelo")),
                "cliente_final": _cliente(cell(row, "Nombre del cliente final")),
                "toma": toma,
                "fecha_entrega": entrega,
                "fecha_instalacion": instalacion,
                "nota_instalacion": nota,
                "fecha_venta": venta_fecha,
                "venta": _money(cell(row, "Venta $")),
                "municipio": _text(cell(row, "Municipio")).title(),
                "supervisor": _text(cell(row, "ID Supervisor")),
                "deposito": _text(cell(row, "Nombre4")),
                "latitud": latitud,
                "longitud": longitud,
            },
        )
        saved += 1
    return saved
