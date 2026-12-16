import base64
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from config.file_validation import INVOICE_AI_EXTENSIONS, validate_uploaded_file
from libros.models import Proveedor
from productos.models import Producto

ALLOWED_MIME_TYPES = {
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/png": "image/png",
    "application/pdf": "application/pdf",
}

EXT_TO_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".pdf": "application/pdf",
}

GEMINI_MODEL = "gemini-2.5-flash"
MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MB

EXTRACTION_PROMPT = """
Eres un asistente contable y de bodega para un ERP avícola/cárnico en Honduras (moneda: Lempiras).
Analiza esta imagen o PDF de una factura o guía de remisión de proveedor y extrae los datos en formato JSON estricto.

Devuelve ÚNICAMENTE un objeto JSON válido con esta estructura exacta (sin comentarios ni texto extra):
{
  "proveedor": "Nombre o razón social del proveedor (string vacío si no aparece)",
  "proveedor_rtn": "RTN del proveedor si aparece (solo dígitos/guiones, o string vacío)",
  "numero_factura": "Número de factura o guía de remisión (string vacío si no aparece)",
  "fecha": "Fecha del documento en formato YYYY-MM-DD (string vacío si no aparece)",
  "condicion_pago": "contado o credito (si no se distingue, dejar string vacío)",
  "cestas": 0,
  "total_factura": null,
  "nota": "Observaciones relevantes breves (guía, placa, motorista, etc., o string vacío)",
  "lineas": [
    {
      "codigo": "Código del producto según la factura/guía (o string vacío)",
      "descripcion": "Descripción o nombre del producto",
      "unidades": 0,
      "peso_libras": 0,
      "lote": "Número de lote si aparece (o string vacío)",
      "fecha_vencimiento": "Fecha de vencimiento YYYY-MM-DD si aparece (o string vacío)",
      "costo_unitario": 0,
      "total_linea": 0
    }
  ]
}

Reglas:
- Si la cantidad viene en libras (lb/lbs), colócala en "peso_libras" y si también hay unidades/piezas/cajas colócalas en "unidades".
- Si un producto se factura solo por unidades, coloca el valor en "unidades" y 0 en "peso_libras".
- Todos los montos y cantidades numéricas deben ser números (no strings con símbolos de moneda).
- Si "cestas" no aparece en el documento, usa 0.
- Si "total_factura" no es legible, usa null.
""".strip()


def _normalize_text(val: str) -> str:
    text = (val or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _to_decimal(val, default=Decimal("0")) -> Decimal:
    if val in (None, ""):
        return default
    try:
        cleaned = str(val).replace(",", "").strip()
        return Decimal(cleaned)
    except (InvalidOperation, TypeError, ValueError):
        return default


def _to_int(val, default=0) -> int:
    try:
        return max(int(round(float(str(val).replace(",", "").strip()))), 0)
    except (TypeError, ValueError):
        return default


def _clean_date(val) -> str:
    raw = (str(val or "")).strip()[:10]
    if not raw:
        return ""
    try:
        date.fromisoformat(raw)
        return raw
    except ValueError:
        return ""


def _detect_mime_type(uploaded_file) -> str | None:
    content_type = (getattr(uploaded_file, "content_type", "") or "").lower().split(";")[0].strip()
    if content_type in ALLOWED_MIME_TYPES:
        return ALLOWED_MIME_TYPES[content_type]
    name = (getattr(uploaded_file, "name", "") or "").lower()
    for ext, mime in EXT_TO_MIME.items():
        if name.endswith(ext):
            return mime
    return None


def _parse_gemini_json(text: str) -> dict:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _match_proveedor(nombre: str, rtn: str):
    activos = list(Proveedor.objects.filter(activo=True).order_by("nombre"))
    clean_rtn = re.sub(r"[^0-9]", "", rtn or "")
    if clean_rtn:
        for p in activos:
            if re.sub(r"[^0-9]", "", p.rtn or "") == clean_rtn:
                return p
    norm_name = _normalize_text(nombre)
    if norm_name:
        for p in activos:
            p_norm = _normalize_text(p.nombre)
            if p_norm == norm_name or norm_name in p_norm or p_norm in norm_name:
                return p
    return None


def _match_producto(codigo: str, descripcion: str, productos: list[Producto]):
    clean_code = (codigo or "").strip().lower()
    if clean_code:
        for p in productos:
            if (p.codigo or "").strip().lower() == clean_code:
                return p
            if (p.codigo_barra or "").strip().lower() == clean_code:
                return p
    norm_desc = _normalize_text(descripcion)
    if norm_desc:
        for p in productos:
            p_norm = _normalize_text(p.nombre)
            if p_norm == norm_desc:
                return p
        for p in productos:
            p_norm = _normalize_text(p.nombre)
            if p_norm and (norm_desc in p_norm or p_norm in norm_desc):
                return p
    return None


def analizar_factura_con_gemini(uploaded_file) -> dict:
    """
    Llama al endpoint REST de Gemini 2.5 Flash usando urllib.request (sin SDKs externos).
    Si GEMINI_API_KEY no está configurada, devuelve un fallback limpio para captura manual.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {
            "configured": False,
            "ok": False,
            "message": (
                "La lectura automática con IA (Gemini 2.5 Flash) no está configurada en el servidor "
                "(falta la variable de entorno GEMINI_API_KEY). Puedes continuar con la captura manual."
            ),
            "datos": None,
            "anomalias": [],
        }

    try:
        validate_uploaded_file(
            uploaded_file,
            allowed_extensions=INVOICE_AI_EXTENSIONS,
            max_bytes=MAX_FILE_BYTES,
            field_name=None,
        )
    except ValidationError as exc:
        detail = exc.detail
        if isinstance(detail, list) and detail:
            msg = str(detail[0])
        elif isinstance(detail, dict) and detail:
            first_val = next(iter(detail.values()))
            msg = str(first_val[0]) if isinstance(first_val, list) and first_val else str(first_val)
        else:
            msg = str(detail)
        return {
            "configured": True,
            "ok": False,
            "message": msg,
            "datos": None,
            "anomalias": [],
        }

    mime_type = _detect_mime_type(uploaded_file)
    if not mime_type:
        return {
            "configured": True,
            "ok": False,
            "message": "Formato no soportado. Sube una imagen JPG, PNG o un documento PDF.",
            "datos": None,
            "anomalias": [],
        }

    file_bytes = uploaded_file.read()
    if not file_bytes:
        return {
            "configured": True,
            "ok": False,
            "message": "El archivo subido está vacío.",
            "datos": None,
            "anomalias": [],
        }
    if len(file_bytes) > MAX_FILE_BYTES:
        return {
            "configured": True,
            "ok": False,
            "message": "El archivo excede el tamaño máximo permitido de 15 MB.",
            "datos": None,
            "anomalias": [],
        }

    b64_data = base64.b64encode(file_bytes).decode("ascii")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": EXTRACTION_PROMPT},
                    {
                        "inlineData": {
                            "mimeType": mime_type,
                            "data": b64_data,
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw_body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8")[:300]
        except Exception:
            err_body = str(exc)
        return {
            "configured": True,
            "ok": False,
            "message": (
                f"Gemini respondió con error HTTP {exc.code}. "
                "Puedes continuar llenando la factura manualmente."
            ),
            "detail": err_body,
            "datos": None,
            "anomalias": [],
        }
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {
            "configured": True,
            "ok": False,
            "message": (
                f"No se pudo conectar con el servicio de Gemini 2.5 Flash ({exc}). "
                "Puedes continuar con la captura manual."
            ),
            "datos": None,
            "anomalias": [],
        }

    try:
        resp_json = json.loads(raw_body)
        candidates = resp_json.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text_parts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
        extracted = _parse_gemini_json("\n".join(text_parts))
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        return {
            "configured": True,
            "ok": False,
            "message": (
                "No se pudo interpretar la respuesta estructurada de la factura. "
                "Intenta con una foto más nítida o continúa con la captura manual."
            ),
            "detail": str(exc),
            "datos": None,
            "anomalias": [],
        }

    proveedor_txt = (extracted.get("proveedor") or "").strip()
    proveedor_rtn = (extracted.get("proveedor_rtn") or "").strip()
    matched_prov = _match_proveedor(proveedor_txt, proveedor_rtn)
    numero_factura = (extracted.get("numero_factura") or "").strip()
    fecha_str = _clean_date(extracted.get("fecha"))
    condicion_raw = (extracted.get("condicion_pago") or "").strip().lower()
    condicion_pago = condicion_raw if condicion_raw in ("contado", "credito") else ""
    cestas = _to_int(extracted.get("cestas"), 0)
    raw_total = extracted.get("total_factura")
    total_factura = None if raw_total in (None, "") else f"{_to_decimal(raw_total):.2f}"
    nota = (extracted.get("nota") or "").strip()[:255]

    productos_catalogo = list(Producto.objects.filter(activo=True).order_by("nombre"))
    raw_lineas = extracted.get("lineas") if isinstance(extracted.get("lineas"), list) else []

    lineas_out = []
    anomalias = []
    suma_calculada = Decimal("0.00")

    for idx, item in enumerate(raw_lineas):
        if not isinstance(item, dict):
            continue
        codigo = (str(item.get("codigo") or "")).strip()
        descripcion = (str(item.get("descripcion") or "")).strip()
        unidades = _to_decimal(item.get("unidades"))
        peso_libras = _to_decimal(item.get("peso_libras"))
        lote = (str(item.get("lote") or "")).strip()[:40]
        vence = _clean_date(item.get("fecha_vencimiento"))
        costo_unitario = _to_decimal(item.get("costo_unitario"))
        total_linea_ia = _to_decimal(item.get("total_linea"))

        prod = _match_producto(codigo, descripcion, productos_catalogo)
        if prod:
            cantidad_sugerida = peso_libras if prod.unidad == "libra" and peso_libras > 0 else (
                unidades if unidades > 0 else peso_libras
            )
            tasa = prod.tasa_impuesto
        else:
            cantidad_sugerida = peso_libras if peso_libras > 0 else unidades
            tasa = Decimal("0.00")
            anomalias.append(
                f"Línea {idx + 1}: código/producto no encontrado en catálogo ({codigo or descripcion or 'sin descripción'})."
            )

        if costo_unitario <= 0 and cantidad_sugerida > 0 and total_linea_ia > 0:
            costo_unitario = (total_linea_ia / cantidad_sugerida).quantize(Decimal("0.0001"))

        base = cantidad_sugerida * costo_unitario
        imp = base * tasa / Decimal("100")
        suma_calculada += base + imp

        lineas_out.append(
            {
                "codigo": codigo,
                "descripcion": descripcion,
                "producto_id": prod.id if prod else None,
                "producto_nombre": prod.nombre if prod else "",
                "producto_unidad": prod.unidad if prod else "unidad",
                "tasa_impuesto": f"{tasa:.2f}",
                "encontrado_en_catalogo": bool(prod),
                "unidades": f"{unidades:.3f}" if unidades > 0 else "",
                "peso_libras": f"{peso_libras:.3f}" if peso_libras > 0 else "",
                "cantidad": f"{cantidad_sugerida:.3f}" if cantidad_sugerida > 0 else "",
                "lote": lote,
                "fecha_vencimiento": vence,
                "costo_unitario": f"{costo_unitario:.4f}" if costo_unitario > 0 else "",
                "total_linea": f"{total_linea_ia:.2f}" if total_linea_ia > 0 else "",
            }
        )

    hoy = timezone.localdate()
    if not fecha_str:
        anomalias.append("Campo obligatorio incompleto: no se detectó la fecha de la factura.")
    else:
        parsed_fecha = date.fromisoformat(fecha_str)
        if parsed_fecha > hoy:
            anomalias.append(f"Fecha futura detectada ({fecha_str}): posterior a hoy ({hoy.isoformat()}).")
        elif parsed_fecha < hoy - timedelta(days=90):
            anomalias.append(f"Fecha muy antigua detectada ({fecha_str}): más de 90 días de antigüedad.")

    if not matched_prov:
        anomalias.append(
            f"Proveedor no encontrado en catálogo ({proveedor_txt or 'sin nombre detectado'}). Selecciónalo manualmente."
        )
    if not numero_factura:
        anomalias.append("Campo obligatorio incompleto: no se detectó el número de factura o guía.")
    if not lineas_out:
        anomalias.append("No se detectaron líneas de productos en el documento.")

    if total_factura is not None:
        diff = abs(suma_calculada - Decimal(total_factura))
        if diff > Decimal("0.05"):
            anomalias.append(
                f"Diferencia matemática: la suma de líneas (L {suma_calculada:.2f}) no coincide con el total de la factura (L {total_factura}) — diferencia de L {diff:.2f}."
            )

    return {
        "configured": True,
        "ok": True,
        "message": "Factura analizada correctamente con Gemini 2.5 Flash. Revisa los datos pre-llenados antes de guardar.",
        "datos": {
            "proveedor": proveedor_txt,
            "proveedor_rtn": proveedor_rtn,
            "proveedor_id": matched_prov.id if matched_prov else None,
            "numero_factura": numero_factura,
            "fecha": fecha_str,
            "condicion_pago": condicion_pago,
            "cestas": cestas,
            "total_factura": total_factura,
            "nota": nota,
            "lineas": lineas_out,
        },
        "anomalias": anomalias,
    }
