import csv
import io
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import Categoria, Producto, UnidadMedida

CATEGORIAS_BASE = [
    ("AVICOLA", False, "Productos avícolas: pollo entero, mitades, partes, gallina, menudos, patas."),
    ("CHULETA", False, "Chuletas y cortes de cerdo."),
    ("CHULETA CMI", False, "Chuletas línea CMI."),
    ("COCINADOS", False, "Productos precocinados, alitas condimentadas, nuggets, medallones, tortitas."),
    ("EMBUTIDOS", False, "Hot dog, mortadela, jamón, salchichas, chorizos, salami, tocino."),
    ("GABY", False, "Productos marca Gaby (carne molida, chorizos, frijoles)."),
    ("PAPAS", False, "Papas congeladas."),
    ("PREPARADO", False, "Pollos preparados/condimentados (teriyaki, agridulce, canadiense, mexicano, oriental)."),
    ("PROG CARNE", False, "Categoría PROG CARNE (sin fusionar con PROGCARNE hasta confirmación)."),
    ("PROGCARNE", False, "Categoría PROGCARNE (sin fusionar con PROG CARNE hasta confirmación)."),
    ("9", True, "Valor detectado en CATEGORIAS.xlsx pendiente de confirmación por gerencia."),
    ("unico", True, "Valor detectado en CATEGORIAS.xlsx pendiente de confirmación por gerencia."),
]

CODIGOS_REVISION_OBLIGATORIA = {
    "1551": "Registro administrativo/genérico ('Distribucion de Productos en Olanchito Yoro') marcado para revisión antes de usarse como producto comercial.",
}


def seed_categorias():
    creadas = 0
    mapa = {}
    for nombre, pendiente, notas in CATEGORIAS_BASE:
        cat, created = Categoria.objects.get_or_create(
            nombre=nombre,
            defaults={"activa": True, "pendiente_revision": pendiente, "notas": notas},
        )
        if created:
            creadas += 1
        mapa[nombre] = cat
    return mapa, creadas


def normalizar_codigo(valor, number_format=None):
    if valor is None:
        return ""
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, bool):
        return ""
    if isinstance(valor, int):
        text = str(valor)
    elif isinstance(valor, float):
        if valor.is_integer():
            text = str(int(valor))
        else:
            text = str(valor)
    else:
        text = str(valor).strip()

    if number_format and isinstance(number_format, str):
        fmt = number_format.strip()
        if fmt and set(fmt) == {"0"} and text.isdigit() and len(text) < len(fmt):
            text = text.zfill(len(fmt))
    return text.strip()


def _parse_decimal(valor, default=None):
    if valor is None or str(valor).strip() == "":
        return default
    raw = str(valor).strip().replace(",", "")
    try:
        dec = Decimal(raw)
        if dec.is_nan() or dec.is_infinite():
            return None
        return dec
    except InvalidOperation:
        return None


def inferir_unidad(descripcion):
    desc = (descripcion or "").upper()
    if any(
        token in desc
        for token in (
            "2PK",
            "3PK",
            "PAQ",
            "PAQUETE",
            "UNI",
            "UNIDADES",
            "10U",
            "20 U",
            "200 G",
            "200G",
            "200 GR",
            "204 G",
            "220 G",
            "230G",
            "360G",
            "400 G",
            "400G",
            "400 GR",
            "450 G",
            "454GR",
            "540G",
            "172G",
            "CARTON",
            "BOLSAS",
            "SACOS",
            "CESTAS",
            "PZA",
            "BANDEJA",
            "TORTITA",
            "ANIMALITOS",
            "PAN DE MANTEQUILLA",
            "ROLLITO",
        )
    ):
        return UnidadMedida.UNIDAD
    if any(
        token in desc
        for token in (
            "LIBRA",
            "LB",
            "LBS",
            "POLLO",
            "GALLINA",
            "CHULETA",
            "CERDO",
            "COSTILLA",
            "ESTOFADO",
            "LONJA",
            "MENUDOS",
            "CARCASA",
            "PECHUGA",
            "PIERNAS",
            "ALAS",
            "PATA",
            "PESCUESOS",
            "GIGA PARTES",
            "REY  IQF",
            "REY IQF",
            "PAPA CONGELADA",
            "GRANEL",
            "SEPARADITO",
        )
    ):
        return UnidadMedida.LIBRA
    return UnidadMedida.UNIDAD


def sugerir_categoria(codigo, descripcion):
    desc = (descripcion or "").upper()
    if codigo in CODIGOS_REVISION_OBLIGATORIA:
        return None, "Requiere revisión manual (no comercial)"

    if "GABY" in desc:
        return "GABY", "Coincidencia por marca GABY"
    if "PROGCARNE" in desc:
        return "PROGCARNE", "Coincidencia exacta por PROGCARNE"
    if " PROG" in desc or desc.endswith("PROG"):
        if "CHULETA" in desc:
            return "CHULETA", "Chuleta línea Prog"
        return "PROG CARNE", "Coincidencia por sufijo PROG"
    if "CHULETA" in desc:
        if "CMI" in desc or "AHUMADA" in desc:
            return "CHULETA CMI", "Chuleta especial/CMI"
        return "CHULETA", "Corte de chuleta"
    if "PAPA " in desc or desc.startswith("PAPA"):
        return "PAPAS", "Producto de papa congelada"
    if any(k in desc for k in ("TERIYAKI", "AGRIDULCE", "CANADIENSE", "MEXICANO", "PICANTE ORIENTAL", "POLLO AHUMADO")):
        return "PREPARADO", "Pollo preparado / condimentado"
    if any(
        k in desc
        for k in (
            "ALITAS BBQ",
            "ALITAS CRISPY",
            "ALITAS PICANTE",
            "ALITAS RANCHERA",
            "ANIMALITOS",
            "AROS DE POLLO",
            "NUGGETS",
            "MEDALLONES",
            "PECHUGUITAS CRISPY",
            "TROCITOS DE PECHUGA CRISPY",
            "TORTITA",
            "MILANESA",
            "CHICHARRON",
        )
    ):
        return "COCINADOS", "Producto cocinado / empanizado"
    if any(
        k in desc
        for k in (
            "HOT DOG",
            "MORTADELA",
            "JAMON",
            "SALCHICHA",
            "SALCHICHON",
            "CHORIZO",
            "CHORIPOLLO",
            "LONGANIZA",
            "COPETIN",
            "EXTREMEÑO",
            "EXTREMENO",
            "SALAMI",
            "TOCINO",
            "2PK",
            "3PK",
            "3.7 TOLEDO",
            "LOMO TRES PIMIENTOS",
        )
    ):
        return "EMBUTIDOS", "Embutidos y carnes frías"
    if any(
        k in desc
        for k in (
            "POLLO",
            "GALLINA",
            "PECHUGA",
            "PIERNAS",
            "MUSLO",
            "ALAS",
            "ALITAS",
            "MENUDO",
            "MOLLEJA",
            "PATA ",
            "PESCUESO",
            "CARCASA",
            "GIGA PARTES",
            "CUARTO DELANTERO",
            "REY  IQF",
            "REY IQF",
            "SELLADITO",
            "SEPARADITO",
            "POLLON",
            "PAVI",
            "HUEVO",
        )
    ):
        return "AVICOLA", "Producto avícola"
    if any(k in desc for k in ("CERDO", "COSTILLA", "ESTOFADO", "LONJA")):
        return "CHULETA", "Corte de cerdo (revisar categoría)"
    return None, "Sin categoría sugerida clara (revisar manualmente)"


def _extraer_filas_brutas(file_obj, filename=""):
    name = (filename or getattr(file_obj, "name", "") or "").lower()
    content = file_obj.read()
    if isinstance(content, str):
        content_bytes = content.encode("utf-8")
    else:
        content_bytes = content

    rows = []
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(content_bytes), data_only=True)
        ws = wb.active
        for excel_row in ws.iter_rows(values_only=False):
            row_vals = []
            for idx, cell in enumerate(excel_row):
                if idx == 0:
                    row_vals.append(normalizar_codigo(cell.value, cell.number_format))
                else:
                    row_vals.append(cell.value)
            rows.append(row_vals)
    else:
        text = content_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        for raw in reader:
            rows.append(list(raw))
    return rows


def analizar_catalogo(file_obj, filename=""):
    raw_rows = _extraer_filas_brutas(file_obj, filename=filename)
    header_idx = None
    for idx, row in enumerate(raw_rows):
        cells = [str(c or "").strip().upper() for c in row]
        if any("CODIGO" in c or "CÓDIGO" in c for c in cells) and any("DESCRIPCION" in c or "DESCRIPCIÓN" in c for c in cells):
            header_idx = idx
            break

    if header_idx is None:
        return {
            "error": "No se encontró la fila de encabezados (CODIGO, DESCRIPCION, MINIMA, VENTA).",
            "resumen": {
                "total_filas": 0,
                "a_crear": 0,
                "a_actualizar": 0,
                "duplicados": 0,
                "invalidos": 0,
                "existencias_negativas": 0,
                "sospechosos": 0,
            },
            "filas": [],
        }

    existing_by_code = {
        p.codigo: p for p in Producto.objects.exclude(codigo="").select_related("categoria", "categoria_sugerida")
    }

    seen_codes = set()
    filas = []
    resumen = {
        "total_filas": 0,
        "a_crear": 0,
        "a_actualizar": 0,
        "duplicados": 0,
        "invalidos": 0,
        "existencias_negativas": 0,
        "sospechosos": 0,
    }

    for row_num, row in enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2):
        padded = list(row) + [None] * max(0, 6 - len(row))
        col0 = str(padded[0] or "").strip()
        col1 = str(padded[1] or "").strip()

        # Skip sub-header ("ACTUAL", "FISICA"), blank lines, and print footer ("Impresión: ...")
        if not col0 and not col1:
            continue
        if col0.upper().startswith("IMPRESIÓN") or col0.upper().startswith("IMPRESION"):
            continue
        if not col0 and str(padded[4] or "").strip().upper() == "ACTUAL":
            continue

        codigo = normalizar_codigo(padded[0])
        descripcion = col1
        minima = _parse_decimal(padded[2], default=Decimal("0"))
        venta = _parse_decimal(padded[3], default=None)
        existencia_actual = _parse_decimal(padded[4], default=None)

        errores = []
        advertencias = []
        requiere_revision = False
        motivo_revision = ""

        if not codigo:
            errores.append("Código vacío.")
        if not descripcion:
            errores.append("Descripción vacía.")
        if venta is None or venta < 0:
            errores.append("Precio de venta inválido o negativo.")
        if minima is None or minima < 0:
            errores.append("Cantidad mínima inválida.")

        es_duplicado = False
        if codigo:
            if codigo in seen_codes:
                es_duplicado = True
                errores.append(f"Código duplicado en el archivo: {codigo}.")
            else:
                seen_codes.add(codigo)

        if existencia_actual is not None and existencia_actual < 0:
            resumen["existencias_negativas"] += 1
            advertencias.append(f"Existencia negativa en Excel ({existencia_actual}). No modifica el inventario real.")

        if codigo in CODIGOS_REVISION_OBLIGATORIA:
            requiere_revision = True
            motivo_revision = CODIGOS_REVISION_OBLIGATORIA[codigo]
            advertencias.append(motivo_revision)
        elif venta is not None and (venta == 0 or (venta > 0 and venta != venta.quantize(Decimal("0.01")))):
            requiere_revision = True
            motivo_revision = f"Precio inusual ({venta}) requiere revisión."
            advertencias.append(motivo_revision)
        elif any(tok in descripcion.upper() for tok in ("BOLSAS PLASTICAS", "SACOS LIMPIOS", "CESTAS CADECA")):
            requiere_revision = True
            motivo_revision = "Artículo auxiliar/empaque: confirmar si es producto comercial."
            advertencias.append(motivo_revision)

        if requiere_revision:
            resumen["sospechosos"] += 1

        cat_sugerida, cat_razon = sugerir_categoria(codigo, descripcion)
        unidad_sugerida = inferir_unidad(descripcion)

        if es_duplicado:
            accion = "duplicado"
            resumen["duplicados"] += 1
        elif errores:
            accion = "invalido"
            resumen["invalidos"] += 1
        elif codigo in existing_by_code:
            accion = "actualizar"
            resumen["a_actualizar"] += 1
        else:
            accion = "crear"
            resumen["a_crear"] += 1

        resumen["total_filas"] += 1
        filas.append(
            {
                "fila": row_num,
                "codigo": codigo,
                "descripcion": descripcion,
                "minima": f"{minima:.2f}" if minima is not None else "",
                "venta": f"{venta:.2f}" if venta is not None else "",
                "venta_raw": str(padded[3]) if padded[3] is not None else "",
                "existencia_actual": str(existencia_actual) if existencia_actual is not None else "",
                "unidad_sugerida": unidad_sugerida,
                "categoria_sugerida": cat_sugerida or "",
                "categoria_razon": cat_razon,
                "accion": accion,
                "requiere_revision": requiere_revision,
                "motivo_revision": motivo_revision,
                "advertencias": advertencias,
                "errores": errores,
            }
        )

    return {"resumen": resumen, "filas": filas}


@transaction.atomic
def importar_catalogo(file_obj, filename=""):
    analisis = analizar_catalogo(file_obj, filename=filename)
    if analisis.get("error"):
        return analisis

    cat_map, categorias_creadas = seed_categorias()
    creados = 0
    actualizados = 0
    omitidos = 0
    revision = []

    for fila in analisis["filas"]:
        if fila["accion"] not in ("crear", "actualizar"):
            omitidos += 1
            continue

        codigo = fila["codigo"]
        descripcion = fila["descripcion"]
        precio = Decimal(fila["venta"])
        minima = Decimal(fila["minima"] or "0.00")
        cat_sug_obj = cat_map.get(fila["categoria_sugerida"]) if fila["categoria_sugerida"] else None
        unidad = fila["unidad_sugerida"]

        existente = Producto.objects.filter(codigo=codigo).first()
        if existente is None:
            Producto.objects.create(
                codigo=codigo,
                nombre=descripcion,
                unidad=unidad,
                precio_base=precio,
                minima=minima,
                categoria=None,
                categoria_sugerida=cat_sug_obj,
                categoria_confirmada=False,
                requiere_revision=fila["requiere_revision"],
                motivo_revision=fila["motivo_revision"],
                activo=not (codigo in CODIGOS_REVISION_OBLIGATORIA),
            )
            creados += 1
        else:
            existente.nombre = descripcion
            existente.precio_base = precio
            existente.minima = minima
            if not existente.categoria_confirmada and cat_sug_obj is not None:
                existente.categoria_sugerida = cat_sug_obj
            if fila["requiere_revision"]:
                existente.requiere_revision = True
                existente.motivo_revision = fila["motivo_revision"]
            existente.save()
            actualizados += 1

        if fila["requiere_revision"]:
            revision.append({"codigo": codigo, "descripcion": descripcion, "motivo": fila["motivo_revision"]})

    analisis["resultado"] = {
        "creados": creados,
        "actualizados": actualizados,
        "omitidos": omitidos,
        "categorias_creadas": categorias_creadas,
        "para_revision": revision,
    }
    return analisis
