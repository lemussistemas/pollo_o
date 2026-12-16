import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from bodega.kardex import registrar_kardex_entrada, ubicacion_principal
from bodega.models import Existencia, Movimiento, TipoKardex, TipoMovimiento, Ubicacion, clave_de
from clientes.models import Cliente, DiaRuta, PuntoVenta
from productos.models import Categoria, Producto, TipoImpuesto, UnidadMedida

from .models import (
    CondicionProveedor,
    HistorialImportacion,
    ModoDuplicadosImportacion,
    Proveedor,
    TipoImportacionMasiva,
)

TIPOS_IMPORTACION = {
    TipoImportacionMasiva.PRODUCTOS: {
        "label": "Productos",
        "columnas": [
            "codigo",
            "nombre",
            "categoria",
            "unidad",
            "tipo_impuesto",
            "precio_base",
            "costo_ultimo",
            "minima",
            "codigo_barra",
            "marca",
        ],
        "obligatorias": ["codigo", "nombre"],
        "ejemplo": [
            "P-0010",
            "Pechuga de Pollo Sin Hueso (LB)",
            "AVICOLA",
            "libra",
            "exento",
            "78.50",
            "62.00",
            "25",
            "7501234567890",
            "Pollo Rey",
        ],
    },
    TipoImportacionMasiva.CLIENTES: {
        "label": "Clientes",
        "columnas": [
            "codigo",
            "nombre",
            "rtn",
            "telefono",
            "punto_venta",
            "zona",
            "ruta",
            "direccion",
            "dia_ruta",
            "categoria_precio",
            "credito_habilitado",
            "limite_credito",
            "dias_credito",
        ],
        "obligatorias": ["nombre"],
        "ejemplo": [
            "CL-0100",
            "Supermercado El Centro",
            "08011990123456",
            "9988-7766",
            "",
            "24_de_mayo",
            "olanchito",
            "Barrio El Centro, 2 cuadras al sur",
            "lunes",
            "1",
            "si",
            "15000.00",
            "15",
        ],
    },
    TipoImportacionMasiva.PROVEEDORES: {
        "label": "Proveedores",
        "columnas": [
            "nombre",
            "rtn",
            "contacto",
            "telefono",
            "email",
            "direccion",
            "condicion_pago",
            "dias_credito",
            "notas",
        ],
        "obligatorias": ["nombre"],
        "ejemplo": [
            "Avícola Industrial S.A.",
            "08019001234567",
            "Carlos Mejía",
            "2233-4455",
            "ventas@avicola.hn",
            "Zona Industrial, San Pedro Sula",
            "credito",
            "30",
            "Proveedor principal de pollo fresco",
        ],
    },
    TipoImportacionMasiva.EXISTENCIAS: {
        "label": "Saldos / Existencias Iniciales",
        "columnas": [
            "codigo_producto",
            "ubicacion",
            "cantidad",
            "costo_unitario",
            "lote",
            "fecha_vencimiento",
            "nota",
        ],
        "obligatorias": ["codigo_producto", "cantidad"],
        "ejemplo": [
            "P-0010",
            "bodega-principal",
            "150.000",
            "62.00",
            "LOTE-INI-01",
            "2026-12-31",
            "Carga inicial de inventario",
        ],
    },
}


def _clean_str(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "si" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _parse_decimal(value):
    raw = _clean_str(value).replace(",", "")
    if raw == "":
        return None, False
    try:
        dec = Decimal(raw)
        if dec.is_nan() or dec.is_infinite():
            return None, True
        return dec, False
    except InvalidOperation:
        return None, True


def _parse_int(value):
    raw = _clean_str(value)
    if raw == "":
        return None, False
    try:
        dec = Decimal(raw.replace(",", ""))
        if dec != dec.to_integral_value():
            return None, True
        return int(dec), False
    except (InvalidOperation, ValueError):
        return None, True


def _parse_bool(value, default=False):
    raw = _clean_str(value).lower()
    if raw == "":
        return default, False
    if raw in ("1", "si", "sí", "true", "verdadero", "s", "y", "yes"):
        return True, False
    if raw in ("0", "no", "false", "falso", "n"):
        return False, False
    return default, True


def _parse_date(value):
    if value is None or str(value).strip() == "":
        return None, False
    if isinstance(value, datetime):
        return value.date(), False
    if isinstance(value, date):
        return value, False
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw[:19] if " " in raw else raw, fmt).date(), False
        except ValueError:
            continue
    return None, True


def generar_plantilla_xlsx(tipo: str) -> bytes:
    """Genera una plantilla .xlsx limpia con encabezados exactos y fila de ejemplo."""
    if tipo not in TIPOS_IMPORTACION:
        raise ValueError(f"Tipo de importación no soportado: {tipo}")

    spec = TIPOS_IMPORTACION[tipo]
    wb = Workbook()
    ws = wb.active
    ws.title = spec["label"].replace("/", "-")[:31]

    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    example_fill = PatternFill(start_color="F3F6FA", end_color="F3F6FA", fill_type="solid")

    ws.append(spec["columnas"])
    for col_idx, col_name in enumerate(spec["columnas"], start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        width = max(len(col_name) + 6, len(str(spec["ejemplo"][col_idx - 1])) + 4, 16)
        ws.column_dimensions[cell.column_letter].width = min(width, 38)

    ws.append(spec["ejemplo"])
    for col_idx in range(1, len(spec["columnas"]) + 1):
        cell = ws.cell(row=2, column=col_idx)
        cell.fill = example_fill

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _read_excel_rows(archivo_file):
    if hasattr(archivo_file, "seek"):
        archivo_file.seek(0)
    wb = load_workbook(archivo_file, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    return rows


def _resolve_punto_venta(raw_pv: str, pv_by_code: dict, pv_by_name: dict, default_pv):
    if not raw_pv:
        return default_pv
    key = raw_pv.strip().lower()
    return pv_by_code.get(key) or pv_by_name.get(key)


def _resolve_ubicacion(raw_ub: str, ub_by_code: dict, ub_by_name: dict, default_ub):
    if not raw_ub:
        return default_ub
    key = raw_ub.strip().lower()
    return ub_by_code.get(key) or ub_by_name.get(key)


def validar_archivo_excel(tipo: str, archivo_file, *, modo_duplicados: str = "omitir") -> dict:
    """Valida fila por fila un archivo .xlsx sin escribir en la base de datos."""
    if tipo not in TIPOS_IMPORTACION:
        raise ValueError(f"Tipo de importación no soportado: {tipo}")
    if modo_duplicados not in (ModoDuplicadosImportacion.OMITIR, ModoDuplicadosImportacion.ACTUALIZAR):
        modo_duplicados = ModoDuplicadosImportacion.OMITIR

    spec = TIPOS_IMPORTACION[tipo]
    nombre_archivo = getattr(archivo_file, "name", "") or f"{tipo}.xlsx"

    try:
        raw_rows = _read_excel_rows(archivo_file)
    except Exception as exc:
        raise ValueError(f"No se pudo leer el archivo Excel (.xlsx): {exc}") from exc

    if not raw_rows:
        raise ValueError("El archivo Excel está vacío.")

    header_row = [_clean_str(cell).lower() for cell in raw_rows[0]]
    header_index = {name: idx for idx, name in enumerate(header_row) if name}

    missing_required_cols = [col for col in spec["obligatorias"] if col not in header_index]
    if missing_required_cols:
        raise ValueError(
            "Faltan columnas obligatorias en el encabezado: " + ", ".join(missing_required_cols)
        )

    # Pre-cargar catálogos para validación rápida sin consultas N+1
    existing_prod_codes = {
        c.strip().lower(): p
        for p in Producto.objects.exclude(codigo="").only("id", "codigo", "costo_ultimo", "costo_promedio")
        if (c := (p.codigo or "").strip())
    }
    existing_cli_codes = {
        c.strip().lower(): cl.id
        for cl in Cliente.objects.exclude(codigo="").only("id", "codigo")
        if (c := (cl.codigo or "").strip())
    }
    existing_cli_rtns = {
        r.strip().lower(): cl.id
        for cl in Cliente.objects.exclude(rtn="").only("id", "rtn")
        if (r := (cl.rtn or "").strip())
    }
    pvs = list(PuntoVenta.objects.filter(activo=True).order_by("sort_order", "id"))
    if not pvs:
        pvs = list(PuntoVenta.objects.all().order_by("sort_order", "id"))
    pv_by_code = {pv.code.strip().lower(): pv for pv in pvs}
    pv_by_name = {pv.name.strip().lower(): pv for pv in pvs}
    default_pv = pvs[0] if pvs else None

    existing_prov_names = {
        p.nombre.strip().lower(): p.id
        for p in Proveedor.objects.only("id", "nombre")
        if (p.nombre or "").strip()
    }
    existing_prov_rtns = {
        p.rtn.strip().lower(): p.id
        for p in Proveedor.objects.exclude(rtn="").only("id", "rtn")
        if (p.rtn or "").strip()
    }

    ubicaciones = list(Ubicacion.objects.filter(activa=True))
    ub_by_code = {ub.codigo.strip().lower(): ub for ub in ubicaciones}
    ub_by_name = {ub.nombre.strip().lower(): ub for ub in ubicaciones}
    default_ub = ubicacion_principal() if tipo == TipoImportacionMasiva.EXISTENCIAS else None
    if default_ub:
        ub_by_code.setdefault(default_ub.codigo.strip().lower(), default_ub)
        ub_by_name.setdefault(default_ub.nombre.strip().lower(), default_ub)

    existing_existencias = set()
    if tipo == TipoImportacionMasiva.EXISTENCIAS:
        for ex in Existencia.objects.filter(cantidad__gt=0).select_related("producto"):
            existing_existencias.add((ex.producto_id, ex.clave))

    seen_codes = set()
    seen_rtns = set()
    seen_names = set()
    seen_existencias = set()

    filas_resultado = []
    validas = 0
    con_errores = 0
    duplicados = 0

    for row_num, raw_row in enumerate(raw_rows[1:], start=2):
        # Ignorar filas completamente vacías
        if not raw_row or all(_clean_str(cell) == "" for cell in raw_row):
            continue

        datos = {}
        for col in spec["columnas"]:
            idx = header_index.get(col)
            val = raw_row[idx] if idx is not None and idx < len(raw_row) else None
            datos[col] = _clean_str(val)

        errores = []
        es_duplicado_archivo = False
        es_duplicado_bd = False

        for req in spec["obligatorias"]:
            if not datos.get(req):
                errores.append(f"El campo obligatorio '{req}' está vacío.")

        if tipo == TipoImportacionMasiva.PRODUCTOS:
            codigo = datos["codigo"]
            if codigo:
                key = codigo.lower()
                if key in seen_codes:
                    es_duplicado_archivo = True
                    errores.append(f"Código '{codigo}' duplicado dentro del archivo.")
                else:
                    seen_codes.add(key)
                    if key in existing_prod_codes:
                        es_duplicado_bd = True

            unidad = (datos.get("unidad") or UnidadMedida.UNIDAD).lower()
            if unidad not in (UnidadMedida.UNIDAD, UnidadMedida.LIBRA):
                errores.append(f"Unidad inválida '{datos.get('unidad')}'. Use 'unidad' o 'libra'.")

            impuesto = (datos.get("tipo_impuesto") or TipoImpuesto.ISV_15).lower()
            if impuesto not in (TipoImpuesto.EXENTO, TipoImpuesto.ISV_15, TipoImpuesto.ISV_18):
                errores.append(
                    f"Tipo de impuesto inválido '{datos.get('tipo_impuesto')}'. Use 'exento', 'isv_15' o 'isv_18'."
                )

            for num_field in ("precio_base", "costo_ultimo", "minima"):
                val_dec, bad = _parse_decimal(datos.get(num_field))
                if bad:
                    errores.append(f"'{num_field}' debe ser un número válido.")
                elif val_dec is not None and val_dec < 0:
                    errores.append(f"'{num_field}' no puede ser negativo.")

        elif tipo == TipoImportacionMasiva.CLIENTES:
            codigo = datos.get("codigo", "")
            rtn = datos.get("rtn", "")
            if codigo:
                ckey = codigo.lower()
                if ckey in seen_codes:
                    es_duplicado_archivo = True
                    errores.append(f"Código de cliente '{codigo}' duplicado dentro del archivo.")
                else:
                    seen_codes.add(ckey)
                    if ckey in existing_cli_codes:
                        es_duplicado_bd = True

            if rtn:
                rkey = rtn.lower()
                if rkey in seen_rtns:
                    es_duplicado_archivo = True
                    errores.append(f"RTN '{rtn}' duplicado dentro del archivo.")
                else:
                    seen_rtns.add(rkey)
                    if rkey in existing_cli_rtns:
                        es_duplicado_bd = True

            pv = _resolve_punto_venta(datos.get("punto_venta", ""), pv_by_code, pv_by_name, default_pv)
            if pv is None:
                errores.append(
                    f"Punto de venta '{datos.get('punto_venta')}' no encontrado y no hay punto por defecto."
                )

            dia_ruta = (datos.get("dia_ruta") or "").lower()
            if dia_ruta and dia_ruta not in {c.value for c in DiaRuta}:
                errores.append(f"Día de ruta inválido '{datos.get('dia_ruta')}'.")

            cat_precio, bad_cat = _parse_int(datos.get("categoria_precio"))
            if bad_cat or (cat_precio is not None and not (1 <= cat_precio <= 5)):
                errores.append("'categoria_precio' debe ser un entero entre 1 y 5.")

            _, bad_cred = _parse_bool(datos.get("credito_habilitado"), default=False)
            if bad_cred:
                errores.append("'credito_habilitado' debe ser si/no o true/false.")

            lim_dec, bad_lim = _parse_decimal(datos.get("limite_credito"))
            if bad_lim or (lim_dec is not None and lim_dec < 0):
                errores.append("'limite_credito' debe ser un número mayor o igual a 0.")

            dias_int, bad_dias = _parse_int(datos.get("dias_credito"))
            if bad_dias or (dias_int is not None and dias_int < 0):
                errores.append("'dias_credito' debe ser un entero mayor o igual a 0.")

        elif tipo == TipoImportacionMasiva.PROVEEDORES:
            nombre = datos.get("nombre", "")
            rtn = datos.get("rtn", "")
            if nombre:
                nkey = nombre.lower()
                if nkey in seen_names:
                    es_duplicado_archivo = True
                    errores.append(f"Proveedor '{nombre}' duplicado dentro del archivo.")
                else:
                    seen_names.add(nkey)
                    if nkey in existing_prov_names:
                        es_duplicado_bd = True

            if rtn:
                rkey = rtn.lower()
                if rkey in seen_rtns:
                    es_duplicado_archivo = True
                    errores.append(f"RTN '{rtn}' duplicado dentro del archivo.")
                else:
                    seen_rtns.add(rkey)
                    if rkey in existing_prov_rtns:
                        es_duplicado_bd = True

            cond = (datos.get("condicion_pago") or CondicionProveedor.CREDITO).lower()
            if cond not in (CondicionProveedor.CONTADO, CondicionProveedor.CREDITO):
                errores.append(f"Condición de pago inválida '{datos.get('condicion_pago')}'. Use 'contado' o 'credito'.")

            dias_int, bad_dias = _parse_int(datos.get("dias_credito"))
            if bad_dias or (dias_int is not None and dias_int < 0):
                errores.append("'dias_credito' debe ser un entero mayor o igual a 0.")

        elif tipo == TipoImportacionMasiva.EXISTENCIAS:
            cod_prod = datos.get("codigo_producto", "")
            prod = existing_prod_codes.get(cod_prod.lower()) if cod_prod else None
            if cod_prod and prod is None:
                errores.append(f"Producto con código '{cod_prod}' no existe en el catálogo.")

            ub = _resolve_ubicacion(datos.get("ubicacion", ""), ub_by_code, ub_by_name, default_ub)
            if ub is None:
                errores.append(f"Ubicación '{datos.get('ubicacion')}' no encontrada.")

            cant_dec, bad_cant = _parse_decimal(datos.get("cantidad"))
            if bad_cant:
                errores.append("'cantidad' debe ser un número válido.")
            elif cant_dec is not None and cant_dec <= 0:
                errores.append("'cantidad' debe ser mayor que 0.")

            costo_dec, bad_costo = _parse_decimal(datos.get("costo_unitario"))
            if bad_costo or (costo_dec is not None and costo_dec < 0):
                errores.append("'costo_unitario' debe ser un número mayor o igual a 0.")

            idx_raw_fv = header_index.get("fecha_vencimiento")
            raw_fv = raw_row[idx_raw_fv] if idx_raw_fv is not None and idx_raw_fv < len(raw_row) else None
            fecha_v, bad_fv = _parse_date(raw_fv)
            if bad_fv:
                errores.append("'fecha_vencimiento' debe tener formato YYYY-MM-DD o DD/MM/YYYY.")

            if prod is not None and ub is not None and not bad_fv:
                clave = clave_de(datos.get("lote", ""), fecha_v, ub.id)
                dup_key = (prod.id, clave)
                if dup_key in seen_existencias:
                    es_duplicado_archivo = True
                    errores.append(
                        f"Saldo duplicado dentro del archivo para producto '{cod_prod}', ubicación '{ub.codigo}' y lote '{datos.get('lote', '')}'."
                    )
                else:
                    seen_existencias.add(dup_key)
                    if dup_key in existing_existencias:
                        es_duplicado_bd = True

        if errores:
            estado = "error"
            con_errores += 1
            if es_duplicado_archivo:
                duplicados += 1
        elif es_duplicado_bd:
            estado = "duplicado"
            duplicados += 1
            if modo_duplicados == ModoDuplicadosImportacion.ACTUALIZAR:
                validas += 1
        else:
            estado = "valida"
            validas += 1

        filas_resultado.append(
            {
                "fila": row_num,
                "estado": estado,
                "duplicado_bd": es_duplicado_bd,
                "duplicado_archivo": es_duplicado_archivo,
                "datos": datos,
                "errores": errores,
            }
        )

    return {
        "tipo": tipo,
        "tipo_label": spec["label"],
        "archivo": nombre_archivo,
        "modo_duplicados": modo_duplicados,
        "columnas": spec["columnas"],
        "resumen": {
            "total_filas": len(filas_resultado),
            "validas": validas,
            "con_errores": con_errores,
            "duplicados": duplicados,
        },
        "filas": filas_resultado,
    }


def ejecutar_importacion_excel(
    tipo: str,
    archivo_file,
    *,
    usuario=None,
    modo_duplicados: str = "omitir",
) -> dict:
    """Ejecuta de forma atómica e idempotente la importación de filas válidas."""
    if modo_duplicados not in (ModoDuplicadosImportacion.OMITIR, ModoDuplicadosImportacion.ACTUALIZAR):
        modo_duplicados = ModoDuplicadosImportacion.OMITIR

    validacion = validar_archivo_excel(tipo, archivo_file, modo_duplicados=modo_duplicados)
    filas = validacion["filas"]

    pvs = list(PuntoVenta.objects.filter(activo=True).order_by("sort_order", "id"))
    if not pvs:
        pvs = list(PuntoVenta.objects.all().order_by("sort_order", "id"))
    pv_by_code = {pv.code.strip().lower(): pv for pv in pvs}
    pv_by_name = {pv.name.strip().lower(): pv for pv in pvs}
    default_pv = pvs[0] if pvs else None

    ubicaciones = list(Ubicacion.objects.filter(activa=True))
    ub_by_code = {ub.codigo.strip().lower(): ub for ub in ubicaciones}
    ub_by_name = {ub.nombre.strip().lower(): ub for ub in ubicaciones}
    default_ub = ubicacion_principal() if tipo == TipoImportacionMasiva.EXISTENCIAS else None
    if default_ub:
        ub_by_code.setdefault(default_ub.codigo.strip().lower(), default_ub)
        ub_by_name.setdefault(default_ub.nombre.strip().lower(), default_ub)

    insertados = 0
    actualizados = 0
    omitidos = 0
    errores_count = 0

    user_obj = usuario if getattr(usuario, "is_authenticated", False) else None

    with transaction.atomic():
        for item in filas:
            estado = item["estado"]
            datos = item["datos"]

            if estado == "error":
                errores_count += 1
                continue

            if estado == "duplicado" and modo_duplicados == ModoDuplicadosImportacion.OMITIR:
                omitidos += 1
                continue

            if tipo == TipoImportacionMasiva.PRODUCTOS:
                cat_obj = None
                cat_nombre = datos.get("categoria", "").strip()
                if cat_nombre:
                    cat_obj, _ = Categoria.objects.get_or_create(
                        nombre=cat_nombre,
                        defaults={"activa": True, "pendiente_revision": False},
                    )
                precio_base, _ = _parse_decimal(datos.get("precio_base"))
                costo_ultimo, _ = _parse_decimal(datos.get("costo_ultimo"))
                minima, _ = _parse_decimal(datos.get("minima"))

                defaults = {
                    "nombre": datos["nombre"],
                    "unidad": (datos.get("unidad") or UnidadMedida.UNIDAD).lower(),
                    "tipo_impuesto": (datos.get("tipo_impuesto") or TipoImpuesto.ISV_15).lower(),
                    "precio_base": (precio_base or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                    "costo_ultimo": (costo_ultimo or Decimal("0.0000")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    "minima": (minima or Decimal("0.00")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                    "codigo_barra": datos.get("codigo_barra", ""),
                    "marca": datos.get("marca", ""),
                    "activo": True,
                }
                if cat_obj is not None:
                    defaults["categoria"] = cat_obj
                    defaults["categoria_confirmada"] = True

                existing = Producto.objects.filter(codigo__iexact=datos["codigo"]).first()
                if existing:
                    for k, v in defaults.items():
                        setattr(existing, k, v)
                    if existing.costo_promedio == 0 and defaults["costo_ultimo"] > 0:
                        existing.costo_promedio = defaults["costo_ultimo"]
                    existing.save()
                    actualizados += 1
                else:
                    if defaults["costo_ultimo"] > 0:
                        defaults["costo_promedio"] = defaults["costo_ultimo"]
                    Producto.objects.create(codigo=datos["codigo"], **defaults)
                    insertados += 1

            elif tipo == TipoImportacionMasiva.CLIENTES:
                pv = _resolve_punto_venta(datos.get("punto_venta", ""), pv_by_code, pv_by_name, default_pv)
                cat_precio, _ = _parse_int(datos.get("categoria_precio"))
                cred_hab, _ = _parse_bool(datos.get("credito_habilitado"), default=False)
                lim_cred, _ = _parse_decimal(datos.get("limite_credito"))
                dias_cred, _ = _parse_int(datos.get("dias_credito"))

                defaults = {
                    "nombre": datos["nombre"],
                    "rtn": datos.get("rtn", ""),
                    "telefono": datos.get("telefono", ""),
                    "punto": pv,
                    "zona": datos.get("zona", ""),
                    "ruta": datos.get("ruta", ""),
                    "direccion": datos.get("direccion", ""),
                    "dia_ruta": (datos.get("dia_ruta") or "").lower(),
                    "categoria_precio": cat_precio or 1,
                    "credito_habilitado": cred_hab,
                    "limite_credito": lim_cred.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if lim_cred is not None else None,
                    "dias_credito": dias_cred if dias_cred is not None else 15,
                    "activo": True,
                    "actualizado_por": user_obj,
                }

                existing = None
                if datos.get("codigo"):
                    existing = Cliente.objects.filter(codigo__iexact=datos["codigo"]).first()
                if existing is None and datos.get("rtn"):
                    existing = Cliente.objects.filter(rtn__iexact=datos["rtn"]).first()

                if existing:
                    for k, v in defaults.items():
                        setattr(existing, k, v)
                    existing.save()
                    actualizados += 1
                else:
                    Cliente.objects.create(
                        codigo=datos.get("codigo", ""),
                        creado_por=user_obj,
                        **defaults,
                    )
                    insertados += 1

            elif tipo == TipoImportacionMasiva.PROVEEDORES:
                dias_cred, _ = _parse_int(datos.get("dias_credito"))
                defaults = {
                    "nombre": datos["nombre"],
                    "rtn": datos.get("rtn", ""),
                    "contacto": datos.get("contacto", ""),
                    "telefono": datos.get("telefono", ""),
                    "email": datos.get("email", ""),
                    "direccion": datos.get("direccion", ""),
                    "condicion_pago": (datos.get("condicion_pago") or CondicionProveedor.CREDITO).lower(),
                    "dias_credito": dias_cred if dias_cred is not None else 15,
                    "notas": datos.get("notas", ""),
                    "activo": True,
                }
                existing = Proveedor.objects.filter(nombre__iexact=datos["nombre"]).first()
                if existing is None and datos.get("rtn"):
                    existing = Proveedor.objects.filter(rtn__iexact=datos["rtn"]).first()

                if existing:
                    for k, v in defaults.items():
                        setattr(existing, k, v)
                    existing.save()
                    actualizados += 1
                else:
                    Proveedor.objects.create(**defaults)
                    insertados += 1

            elif tipo == TipoImportacionMasiva.EXISTENCIAS:
                prod = Producto.objects.filter(codigo__iexact=datos["codigo_producto"]).first()
                ub = _resolve_ubicacion(datos.get("ubicacion", ""), ub_by_code, ub_by_name, default_ub)
                cant_dec, _ = _parse_decimal(datos.get("cantidad"))
                qty = cant_dec.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
                costo_dec, _ = _parse_decimal(datos.get("costo_unitario"))
                cu = (
                    costo_dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                    if costo_dec is not None and costo_dec > 0
                    else (prod.costo_promedio or prod.costo_ultimo or Decimal("0.0000"))
                )
                lote = datos.get("lote", "").strip()
                fecha_v, _ = _parse_date(datos.get("fecha_vencimiento"))
                nota = datos.get("nota", "") or "Carga masiva de saldo inicial"

                clave = clave_de(lote, fecha_v, ub.id)
                existencia = Existencia.objects.filter(producto=prod, clave=clave).first()
                if existencia:
                    existencia.cantidad = (existencia.cantidad + qty).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
                    if cu > 0:
                        existencia.costo_unitario = cu
                    existencia.save()
                    actualizados += 1
                else:
                    Existencia.objects.create(
                        ubicacion=ub,
                        producto=prod,
                        lote=lote,
                        fecha_vencimiento=fecha_v,
                        cantidad=qty,
                        costo_unitario=cu,
                    )
                    insertados += 1

                Movimiento.objects.create(
                    ubicacion=ub,
                    tipo=TipoMovimiento.INGRESO,
                    producto=prod,
                    lote=lote,
                    fecha_vencimiento=fecha_v,
                    cantidad=qty,
                    costo_unitario=cu,
                    costo_total=(qty * cu).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                    nota=nota[:200],
                    creado_por=user_obj,
                )
                registrar_kardex_entrada(
                    producto=prod,
                    ubicacion=ub,
                    cantidad=qty,
                    costo_unitario=cu,
                    tipo_movimiento=TipoKardex.INGRESO,
                    documento="CARGA-MASIVA",
                    lote=lote,
                    nota=nota[:255],
                    usuario=user_obj,
                    recalcular_cpp=True,
                    actualizar_ultimo_costo=cu > 0,
                )

        historial = HistorialImportacion.objects.create(
            usuario=user_obj,
            tipo=tipo,
            archivo=validacion["archivo"][:255],
            modo_duplicados=modo_duplicados,
            total_filas=validacion["resumen"]["total_filas"],
            insertados=insertados,
            actualizados=actualizados,
            omitidos=omitidos,
            errores=errores_count,
        )

    return {
        "tipo": tipo,
        "tipo_label": validacion["tipo_label"],
        "archivo": validacion["archivo"],
        "modo_duplicados": modo_duplicados,
        "resumen": {
            "total_filas": validacion["resumen"]["total_filas"],
            "insertados": insertados,
            "actualizados": actualizados,
            "omitidos": omitidos,
            "errores": errores_count,
        },
        "historial": {
            "id": historial.id,
            "usuario_nombre": (
                (user_obj.get_full_name() or user_obj.username) if user_obj else "Sistema"
            ),
            "tipo": historial.tipo,
            "tipo_label": historial.get_tipo_display(),
            "archivo": historial.archivo,
            "modo_duplicados": historial.modo_duplicados,
            "total_filas": historial.total_filas,
            "insertados": historial.insertados,
            "actualizados": historial.actualizados,
            "omitidos": historial.omitidos,
            "errores": historial.errores,
            "fecha": historial.fecha.isoformat(),
        },
        "filas": filas,
    }
