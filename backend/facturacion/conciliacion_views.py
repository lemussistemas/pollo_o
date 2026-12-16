import csv
import io
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import openpyxl
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.audit import registrar_auditoria
from bodega.models import PagoProveedor
from config.file_validation import SPREADSHEET_EXTENSIONS, validate_uploaded_file

from .models import (
    BancoHonduras,
    EstadoConciliacion,
    EstadoExtractoBancario,
    EstadoFactura,
    ExtractoBancario,
    LineaExtractoBancario,
    Pago,
    TipoMovimientoExtracto,
)

ZERO = Decimal("0.00")


def _d2(val) -> Decimal:
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError({"detail": f"Monto inválido: {val}"}) from exc


def _es_gerencia_o_contabilidad(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


def _puede_ver_conciliacion(user) -> bool:
    return bool(user.has_access("caja.ver") or _es_gerencia_o_contabilidad(user))


def _puede_operar_conciliacion(user) -> bool:
    return bool(user.has_access("caja.operar", "operate") or _es_gerencia_o_contabilidad(user))


def _user_label(user) -> str:
    if not user:
        return "—"
    return user.get_full_name().strip() or user.username


def _norm_text(raw: str) -> str:
    txt = unicodedata.normalize("NFKD", str(raw or ""))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", txt).strip().lower()


def _norm_ref(raw: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm_text(raw))


def _parse_fecha_celda(raw) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    txt = str(raw).strip()
    if not txt:
        return None
    # Quitar hora si viene "2026-12-01 00:00:00"
    txt_date = txt.split(" ")[0].split("T")[0]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(txt_date, fmt).date()
        except ValueError:
            continue
    return None


def _parse_monto_celda(raw) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float, Decimal)):
        return Decimal(str(raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    txt = str(raw).strip()
    if not txt:
        return None
    negativo = txt.startswith("(") and txt.endswith(")")
    txt = txt.strip("()")
    txt = re.sub(r"^(l\.?|hnl|usd|\$)\s*", "", txt, flags=re.IGNORECASE)
    txt = txt.replace(" ", "")
    # Manejar coma como separador de miles si hay punto decimal
    if "," in txt and "." in txt:
        if txt.rfind(".") > txt.rfind(","):
            txt = txt.replace(",", "")
        else:
            txt = txt.replace(".", "").replace(",", ".")
    elif "," in txt:
        # Si tiene exactamente 2 dígitos después de la coma, tratar como decimal
        parts = txt.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            txt = txt.replace(",", ".")
        else:
            txt = txt.replace(",", "")
    try:
        val = Decimal(txt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return -val if negativo else val
    except (InvalidOperation, ValueError):
        return None


def _cell_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val).strip()


def _leer_tabla_archivo(uploaded_file) -> tuple[list[str], list[list[str]]]:
    validate_uploaded_file(
        uploaded_file,
        allowed_extensions=SPREADSHEET_EXTENSIONS,
        field_name="file",
    )
    name = (getattr(uploaded_file, "name", "") or "").lower()
    raw_bytes = uploaded_file.read()
    if not raw_bytes:
        raise ValidationError({"file": "El archivo está vacío."})

    rows: list[list[str]] = []
    if name.endswith(".xlsx") or name.endswith(".xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            cleaned = [_cell_str(c) for c in row]
            if any(cleaned):
                rows.append(cleaned)
    else:
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1")
        sample = text[:2048]
        delimiter = ","
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            if sample.count(";") > sample.count(","):
                delimiter = ";"
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        for row in reader:
            cleaned = [str(c).strip() for c in row]
            if any(cleaned):
                rows.append(cleaned)

    if len(rows) < 2:
        raise ValidationError({"file": "El archivo debe contener encabezados y al menos una fila de movimientos."})

    headers = [h if h else f"Columna {idx + 1}" for idx, h in enumerate(rows[0])]
    data_rows = rows[1:]
    return headers, data_rows


def _detectar_columnas(headers: list[str]) -> dict:
    normed = [_norm_text(h) for h in headers]

    def _find(keywords: tuple[str, ...]) -> int | None:
        for idx, h in enumerate(normed):
            if any(k in h for k in keywords):
                return idx
        return None

    return {
        "col_fecha": _find(("fecha", "date", "fec")),
        "col_descripcion": _find(("descripcion", "concepto", "detalle", "glosa", "description")),
        "col_referencia": _find(("referencia", "ref", "documento", "doc", "comprobante", "numero")),
        "col_debito": _find(("debito", "cargo", "egreso", "retiro", "debit", "salida")),
        "col_credito": _find(("credito", "abono", "ingreso", "deposito", "credit", "entrada")),
        "col_monto": _find(("monto", "importe", "valor", "amount")),
        "col_tipo": _find(("tipo", "type", "naturaleza")),
    }


def _col_idx(raw) -> int | None:
    if raw is None or raw == "" or raw == "-1":
        return None
    try:
        idx = int(raw)
        return idx if idx >= 0 else None
    except (TypeError, ValueError):
        return None


def _extraer_lineas_desde_tabla(headers: list[str], data_rows: list[list[str]], mapping: dict) -> list[dict]:
    col_fecha = _col_idx(mapping.get("col_fecha"))
    col_desc = _col_idx(mapping.get("col_descripcion"))
    col_ref = _col_idx(mapping.get("col_referencia"))
    col_debito = _col_idx(mapping.get("col_debito"))
    col_credito = _col_idx(mapping.get("col_credito"))
    col_monto = _col_idx(mapping.get("col_monto"))
    col_tipo = _col_idx(mapping.get("col_tipo"))

    if col_fecha is None:
        raise ValidationError({"col_fecha": "Debe mapear la columna de Fecha."})
    if col_debito is None and col_credito is None and col_monto is None:
        raise ValidationError({"detail": "Debe mapear Débito/Crédito o una columna de Monto."})

    def _val(row: list[str], idx: int | None) -> str:
        if idx is None or idx >= len(row):
            return ""
        return row[idx]

    lineas = []
    for row_num, row in enumerate(data_rows, start=2):
        fecha_val = _parse_fecha_celda(_val(row, col_fecha))
        if fecha_val is None:
            continue
        desc = _val(row, col_desc) or "Movimiento bancario"
        ref = _val(row, col_ref)

        debito_val = _parse_monto_celda(_val(row, col_debito)) if col_debito is not None else None
        credito_val = _parse_monto_celda(_val(row, col_credito)) if col_credito is not None else None

        tipo = None
        monto = ZERO
        if credito_val is not None and abs(credito_val) > ZERO:
            tipo = TipoMovimientoExtracto.CREDITO
            monto = abs(credito_val)
        elif debito_val is not None and abs(debito_val) > ZERO:
            tipo = TipoMovimientoExtracto.DEBITO
            monto = abs(debito_val)
        elif col_monto is not None:
            monto_raw = _parse_monto_celda(_val(row, col_monto))
            if monto_raw is None or monto_raw == ZERO:
                continue
            tipo_raw = _norm_text(_val(row, col_tipo))
            if tipo_raw in ("debito", "debit", "cargo", "egreso", "retiro", "d", "-"):
                tipo = TipoMovimientoExtracto.DEBITO
            elif tipo_raw in ("credito", "credit", "abono", "ingreso", "deposito", "c", "+"):
                tipo = TipoMovimientoExtracto.CREDITO
            elif monto_raw < ZERO:
                tipo = TipoMovimientoExtracto.DEBITO
            else:
                tipo = TipoMovimientoExtracto.CREDITO
            monto = abs(monto_raw)

        if tipo is None or monto <= ZERO:
            continue

        lineas.append(
            {
                "fecha": fecha_val,
                "descripcion": desc[:255],
                "referencia": ref[:100],
                "monto": monto,
                "tipo": tipo,
            }
        )

    if not lineas:
        raise ValidationError({"file": "No se encontraron líneas válidas con el mapeo de columnas indicado."})
    return lineas


def _rango_periodo(anio: int, mes: int) -> tuple[date, date]:
    inicio = date(anio, mes, 1)
    if mes == 12:
        fin = date(anio, 12, 31)
    else:
        fin = date(anio, mes + 1, 1) - timedelta(days=1)
    return inicio - timedelta(days=5), fin + timedelta(days=5)


def _construir_detalle_extracto(extracto: ExtractoBancario) -> dict:
    lineas = list(
        extracto.lineas.select_related(
            "pago_vinculado__factura__cliente",
            "pago_proveedor_vinculado__compra__proveedor",
            "conciliado_por",
        ).all()
    )

    f_desde, f_hasta = _rango_periodo(extracto.periodo_anio, extracto.periodo_mes)
    pagos_clientes = list(
        Pago.objects.select_related("factura", "factura__cliente")
        .filter(
            forma__in=["transferencia", "voucher", "deposito"],
            banco=extracto.banco,
            factura__estado=EstadoFactura.VIGENTE,
            creado_en__date__gte=f_desde,
            creado_en__date__lte=f_hasta,
        )
        .order_by("creado_en", "id")
    )
    pagos_proveedores = list(
        PagoProveedor.objects.select_related("compra", "compra__proveedor")
        .filter(
            forma_pago__in=["transferencia", "voucher", "deposito", "cheque"],
            banco=extracto.banco,
            fecha__gte=f_desde,
            fecha__lte=f_hasta,
        )
        .order_by("fecha", "id")
    )

    vinculados_cliente_ids = {l.pago_vinculado_id for l in lineas if l.conciliado and l.pago_vinculado_id}
    vinculados_prov_ids = {l.pago_proveedor_vinculado_id for l in lineas if l.conciliado and l.pago_proveedor_vinculado_id}

    lineas_serializadas = []
    for l in lineas:
        sugerencias = []
        if not l.conciliado:
            ref_linea = _norm_ref(l.referencia)
            if l.tipo == TipoMovimientoExtracto.CREDITO:
                for p in pagos_clientes:
                    if p.id in vinculados_cliente_ids or p.monto != l.monto:
                        continue
                    p_fecha = p.creado_en.date()
                    diff_dias = abs((p_fecha - l.fecha).days)
                    ref_p = _norm_ref(p.referencia)
                    if ref_linea and ref_p and (ref_linea == ref_p or ref_linea in ref_p or ref_p in ref_linea):
                        score, motivo = 100, "Referencia y monto exactos"
                    elif diff_dias <= 3:
                        score, motivo = 80, "Monto exacto y fecha cercana"
                    else:
                        score, motivo = 60, "Monto exacto en el periodo"
                    sugerencias.append(
                        {
                            "origen": "cliente",
                            "pago_id": p.id,
                            "pago_proveedor_id": None,
                            "fecha": p_fecha.isoformat(),
                            "documento": p.factura.codigo,
                            "contraparte": p.factura.cliente.nombre,
                            "referencia": p.referencia,
                            "monto": f"{p.monto:.2f}",
                            "score": score,
                            "motivo": motivo,
                        }
                    )
            else:
                for p in pagos_proveedores:
                    if p.id in vinculados_prov_ids or p.monto != l.monto:
                        continue
                    diff_dias = abs((p.fecha - l.fecha).days)
                    ref_p = _norm_ref(p.referencia)
                    if ref_linea and ref_p and (ref_linea == ref_p or ref_linea in ref_p or ref_p in ref_linea):
                        score, motivo = 100, "Referencia y monto exactos"
                    elif diff_dias <= 3:
                        score, motivo = 80, "Monto exacto y fecha cercana"
                    else:
                        score, motivo = 60, "Monto exacto en el periodo"
                    sugerencias.append(
                        {
                            "origen": "proveedor",
                            "pago_id": None,
                            "pago_proveedor_id": p.id,
                            "fecha": p.fecha.isoformat(),
                            "documento": p.compra.numero_factura or f"COMP-{p.compra_id}",
                            "contraparte": p.compra.proveedor.nombre,
                            "referencia": p.referencia,
                            "monto": f"{p.monto:.2f}",
                            "score": score,
                            "motivo": motivo,
                        }
                    )
            sugerencias.sort(key=lambda s: (-s["score"], s["fecha"]))

        vinculo_resumen = None
        if l.pago_vinculado_id:
            p = l.pago_vinculado
            vinculo_resumen = (
                f"Cobro {p.factura.codigo} · {p.factura.cliente.nombre} (Ref: {p.referencia or 'S/N'})"
            )
        elif l.pago_proveedor_vinculado_id:
            pp = l.pago_proveedor_vinculado
            doc = pp.compra.numero_factura or f"COMP-{pp.compra_id}"
            vinculo_resumen = f"Pago {doc} · {pp.compra.proveedor.nombre} (Ref: {pp.referencia or 'S/N'})"

        lineas_serializadas.append(
            {
                "id": l.id,
                "fecha": l.fecha.isoformat(),
                "descripcion": l.descripcion,
                "referencia": l.referencia,
                "monto": f"{l.monto:.2f}",
                "tipo": l.tipo,
                "tipo_label": l.get_tipo_display(),
                "conciliado": l.conciliado,
                "pago_vinculado_id": l.pago_vinculado_id,
                "pago_proveedor_vinculado_id": l.pago_proveedor_vinculado_id,
                "vinculo_resumen": vinculo_resumen,
                "nota_conciliacion": l.nota_conciliacion,
                "conciliado_por": _user_label(l.conciliado_por) if l.conciliado_por_id else None,
                "conciliado_en": l.conciliado_en.isoformat() if l.conciliado_en else None,
                "sugerencias": sugerencias[:5],
            }
        )

    # Partidas en tránsito: en libros (no conciliadas en este extracto)
    en_transito_libros = []
    for p in pagos_clientes:
        if p.id not in vinculados_cliente_ids and p.estado_conciliacion != EstadoConciliacion.CONCILIADO:
            en_transito_libros.append(
                {
                    "origen": "cliente",
                    "pago_id": p.id,
                    "pago_proveedor_id": None,
                    "tipo": "credito",
                    "fecha": p.creado_en.date().isoformat(),
                    "documento": p.factura.codigo,
                    "contraparte": p.factura.cliente.nombre,
                    "referencia": p.referencia,
                    "monto": f"{p.monto:.2f}",
                }
            )
    for pp in pagos_proveedores:
        if pp.id not in vinculados_prov_ids and pp.estado_conciliacion != EstadoConciliacion.CONCILIADO:
            en_transito_libros.append(
                {
                    "origen": "proveedor",
                    "pago_id": None,
                    "pago_proveedor_id": pp.id,
                    "tipo": "debito",
                    "fecha": pp.fecha.isoformat(),
                    "documento": pp.compra.numero_factura or f"COMP-{pp.compra_id}",
                    "contraparte": pp.compra.proveedor.nombre,
                    "referencia": pp.referencia,
                    "monto": f"{pp.monto:.2f}",
                }
            )

    en_transito_banco = [row for row in lineas_serializadas if not row["conciliado"]]

    total_creditos = sum((l.monto for l in lineas if l.tipo == TipoMovimientoExtracto.CREDITO), ZERO)
    total_debitos = sum((l.monto for l in lineas if l.tipo == TipoMovimientoExtracto.DEBITO), ZERO)
    saldo_calculado = (extracto.saldo_inicial_banco + total_creditos - total_debitos).quantize(Decimal("0.01"))
    diferencia_extracto = (extracto.saldo_final_banco - saldo_calculado).quantize(Decimal("0.01"))

    pendiente_creditos = sum(
        (l.monto for l in lineas if not l.conciliado and l.tipo == TipoMovimientoExtracto.CREDITO), ZERO
    )
    pendiente_debitos = sum(
        (l.monto for l in lineas if not l.conciliado and l.tipo == TipoMovimientoExtracto.DEBITO), ZERO
    )
    diferencia_conciliacion = (diferencia_extracto + pendiente_creditos - pendiente_debitos).quantize(Decimal("0.01"))

    conciliadas_count = sum(1 for l in lineas if l.conciliado)
    pendientes_count = len(lineas) - conciliadas_count
    puede_cerrar = (
        extracto.estado == EstadoExtractoBancario.ABIERTO
        and pendientes_count == 0
        and diferencia_conciliacion == ZERO
    )

    return {
        "id": extracto.id,
        "banco": extracto.banco,
        "banco_label": extracto.get_banco_display(),
        "periodo_mes": extracto.periodo_mes,
        "periodo_anio": extracto.periodo_anio,
        "saldo_inicial_banco": f"{extracto.saldo_inicial_banco:.2f}",
        "saldo_final_banco": f"{extracto.saldo_final_banco:.2f}",
        "estado": extracto.estado,
        "estado_label": extracto.get_estado_display(),
        "nombre_archivo": extracto.nombre_archivo,
        "creado_por": _user_label(extracto.creado_por),
        "cerrado_por": _user_label(extracto.cerrado_por) if extracto.cerrado_por_id else None,
        "cerrado_en": extracto.cerrado_en.isoformat() if extracto.cerrado_en else None,
        "creado_en": extracto.creado_en.isoformat(),
        "resumen": {
            "total_lineas": len(lineas),
            "conciliadas": conciliadas_count,
            "pendientes": pendientes_count,
            "total_creditos_banco": f"{total_creditos:.2f}",
            "total_debitos_banco": f"{total_debitos:.2f}",
            "saldo_calculado_banco": f"{saldo_calculado:.2f}",
            "diferencia_extracto": f"{diferencia_extracto:.2f}",
            "diferencia_conciliacion": f"{diferencia_conciliacion:.2f}",
            "en_transito_banco_count": len(en_transito_banco),
            "en_transito_libros_count": len(en_transito_libros),
            "puede_cerrar": puede_cerrar,
        },
        "lineas": lineas_serializadas,
        "en_transito_banco": en_transito_banco,
        "en_transito_libros": en_transito_libros,
    }


class ExtractoPrevisualizarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _puede_operar_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para importar extractos bancarios.")
        uploaded = request.FILES.get("file")
        if not uploaded:
            raise ValidationError({"file": "Debe adjuntar un archivo Excel (.xlsx) o CSV."})

        headers, data_rows = _leer_tabla_archivo(uploaded)
        return Response(
            {
                "nombre_archivo": uploaded.name,
                "headers": headers,
                "preview_rows": data_rows[:5],
                "total_rows": len(data_rows),
                "sugerencia_mapeo": _detectar_columnas(headers),
            }
        )


class ExtractoBancarioListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _puede_ver_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para consultar conciliaciones bancarias.")

        extractos = ExtractoBancario.objects.select_related("creado_por", "cerrado_por").prefetch_related("lineas").all()[:50]
        items = []
        for ex in extractos:
            lineas = list(ex.lineas.all())
            conciliadas = sum(1 for l in lineas if l.conciliado)
            total_cred = sum((l.monto for l in lineas if l.tipo == TipoMovimientoExtracto.CREDITO), ZERO)
            total_deb = sum((l.monto for l in lineas if l.tipo == TipoMovimientoExtracto.DEBITO), ZERO)
            saldo_calc = (ex.saldo_inicial_banco + total_cred - total_deb).quantize(Decimal("0.01"))
            dif_ext = (ex.saldo_final_banco - saldo_calc).quantize(Decimal("0.01"))
            pend_cred = sum((l.monto for l in lineas if not l.conciliado and l.tipo == TipoMovimientoExtracto.CREDITO), ZERO)
            pend_deb = sum((l.monto for l in lineas if not l.conciliado and l.tipo == TipoMovimientoExtracto.DEBITO), ZERO)
            dif_conc = (dif_ext + pend_cred - pend_deb).quantize(Decimal("0.01"))
            items.append(
                {
                    "id": ex.id,
                    "banco": ex.banco,
                    "banco_label": ex.get_banco_display(),
                    "periodo_mes": ex.periodo_mes,
                    "periodo_anio": ex.periodo_anio,
                    "saldo_inicial_banco": f"{ex.saldo_inicial_banco:.2f}",
                    "saldo_final_banco": f"{ex.saldo_final_banco:.2f}",
                    "estado": ex.estado,
                    "estado_label": ex.get_estado_display(),
                    "nombre_archivo": ex.nombre_archivo,
                    "total_lineas": len(lineas),
                    "conciliadas": conciliadas,
                    "pendientes": len(lineas) - conciliadas,
                    "diferencia_conciliacion": f"{dif_conc:.2f}",
                    "creado_en": ex.creado_en.isoformat(),
                }
            )
        return Response(
            {
                "extractos": items,
                "bancos": [{"code": c, "label": label} for c, label in BancoHonduras.choices],
            }
        )

    def post(self, request):
        if not _puede_operar_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para importar extractos bancarios.")

        banco = (request.data.get("banco") or "").strip()
        if banco not in BancoHonduras.values:
            raise ValidationError({"banco": "Debe seleccionar un banco válido."})

        try:
            periodo_mes = int(request.data.get("periodo_mes", 0))
            periodo_anio = int(request.data.get("periodo_anio", 0))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"detail": "Periodo mes y año deben ser numéricos."}) from exc

        if periodo_mes < 1 or periodo_mes > 12:
            raise ValidationError({"periodo_mes": "El mes debe estar entre 1 y 12."})
        if periodo_anio < 2000 or periodo_anio > 2100:
            raise ValidationError({"periodo_anio": "El año del periodo es inválido."})

        saldo_inicial = _d2(request.data.get("saldo_inicial_banco", 0))
        saldo_final = _d2(request.data.get("saldo_final_banco", 0))

        uploaded = request.FILES.get("file")
        lineas_limpias = []
        nombre_archivo = (request.data.get("nombre_archivo") or "").strip()

        if uploaded is not None:
            nombre_archivo = uploaded.name[:200]
            headers, data_rows = _leer_tabla_archivo(uploaded)
            mapping = {
                "col_fecha": request.data.get("col_fecha"),
                "col_descripcion": request.data.get("col_descripcion"),
                "col_referencia": request.data.get("col_referencia"),
                "col_debito": request.data.get("col_debito"),
                "col_credito": request.data.get("col_credito"),
                "col_monto": request.data.get("col_monto"),
                "col_tipo": request.data.get("col_tipo"),
            }
            if all(mapping[k] in (None, "") for k in mapping):
                mapping = _detectar_columnas(headers)
            lineas_limpias = _extraer_lineas_desde_tabla(headers, data_rows, mapping)
        else:
            raw_lineas = request.data.get("lineas")
            if isinstance(raw_lineas, str):
                try:
                    raw_lineas = json.loads(raw_lineas)
                except json.JSONDecodeError as exc:
                    raise ValidationError({"lineas": "JSON de líneas inválido."}) from exc
            if not isinstance(raw_lineas, list) or not raw_lineas:
                raise ValidationError({"file": "Adjunte un archivo Excel/CSV o envíe las líneas del extracto."})
            for idx, item in enumerate(raw_lineas):
                fecha_val = _parse_fecha_celda(item.get("fecha"))
                if fecha_val is None:
                    raise ValidationError({"lineas": f"Línea {idx + 1}: fecha inválida."})
                monto = _d2(item.get("monto", 0))
                if monto <= ZERO:
                    raise ValidationError({"lineas": f"Línea {idx + 1}: monto debe ser mayor a 0."})
                tipo = (item.get("tipo") or "").strip()
                if tipo not in TipoMovimientoExtracto.values:
                    raise ValidationError({"lineas": f"Línea {idx + 1}: tipo debe ser 'credito' o 'debito'."})
                lineas_limpias.append(
                    {
                        "fecha": fecha_val,
                        "descripcion": (str(item.get("descripcion") or "Movimiento bancario").strip())[:255],
                        "referencia": (str(item.get("referencia") or "").strip())[:100],
                        "monto": monto,
                        "tipo": tipo,
                    }
                )

        with transaction.atomic():
            extracto = ExtractoBancario.objects.create(
                banco=banco,
                periodo_mes=periodo_mes,
                periodo_anio=periodo_anio,
                saldo_inicial_banco=saldo_inicial,
                saldo_final_banco=saldo_final,
                estado=EstadoExtractoBancario.ABIERTO,
                nombre_archivo=nombre_archivo,
                creado_por=request.user,
            )
            LineaExtractoBancario.objects.bulk_create(
                [
                    LineaExtractoBancario(
                        extracto=extracto,
                        fecha=row["fecha"],
                        descripcion=row["descripcion"],
                        referencia=row["referencia"],
                        monto=row["monto"],
                        tipo=row["tipo"],
                        conciliado=False,
                    )
                    for row in lineas_limpias
                ]
            )
            registrar_auditoria(
                usuario=request.user,
                modulo="CONCILIACION_BANCARIA",
                accion="IMPORTAR_EXTRACTO",
                detalle=(
                    f"Extracto {extracto.get_banco_display()} {periodo_mes:02d}/{periodo_anio} "
                    f"importado con {len(lineas_limpias)} líneas."
                ),
                referencia=f"EXT-{extracto.pk}",
                origen="WEB",
            )

        return Response(_construir_detalle_extracto(extracto), status=status.HTTP_201_CREATED)


class ExtractoBancarioDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not _puede_ver_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para consultar conciliaciones bancarias.")
        extracto = get_object_or_404(ExtractoBancario, pk=pk)
        return Response(_construir_detalle_extracto(extracto))


class ExtractoAutoConciliarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para conciliar movimientos bancarios.")

        with transaction.atomic():
            extracto = get_object_or_404(ExtractoBancario.objects.select_for_update(), pk=pk)
            if extracto.estado != EstadoExtractoBancario.ABIERTO:
                raise ValidationError({"detail": "Este extracto ya está cerrado/conciliado."})

            detalle = _construir_detalle_extracto(extracto)
            usados_clientes = {
                l.pago_vinculado_id
                for l in extracto.lineas.all()
                if l.conciliado and l.pago_vinculado_id
            }
            usados_prov = {
                l.pago_proveedor_vinculado_id
                for l in extracto.lineas.all()
                if l.conciliado and l.pago_proveedor_vinculado_id
            }

            conciliadas_auto = 0
            ahora = timezone.now()
            for row in detalle["lineas"]:
                if row["conciliado"]:
                    continue
                candidatos = [s for s in row["sugerencias"] if s["score"] >= 80]
                if not candidatos:
                    continue
                mejor = candidatos[0]
                linea = LineaExtractoBancario.objects.select_for_update().get(pk=row["id"])
                if mejor["origen"] == "cliente":
                    pid = mejor["pago_id"]
                    if pid in usados_clientes:
                        continue
                    pago = Pago.objects.select_for_update().get(pk=pid)
                    usados_clientes.add(pid)
                    linea.pago_vinculado = pago
                    linea.conciliado = True
                    linea.nota_conciliacion = f"Auto-conciliado ({mejor['motivo']})"
                    linea.conciliado_por = request.user
                    linea.conciliado_en = ahora
                    linea.save()
                    pago.estado_conciliacion = EstadoConciliacion.CONCILIADO
                    pago.save(update_fields=["estado_conciliacion"])
                    conciliadas_auto += 1
                else:
                    ppid = mejor["pago_proveedor_id"]
                    if ppid in usados_prov:
                        continue
                    pago_prov = PagoProveedor.objects.select_for_update().get(pk=ppid)
                    usados_prov.add(ppid)
                    linea.pago_proveedor_vinculado = pago_prov
                    linea.conciliado = True
                    linea.nota_conciliacion = f"Auto-conciliado ({mejor['motivo']})"
                    linea.conciliado_por = request.user
                    linea.conciliado_en = ahora
                    linea.save()
                    pago_prov.estado_conciliacion = "conciliado"
                    pago_prov.save(update_fields=["estado_conciliacion"])
                    conciliadas_auto += 1

            registrar_auditoria(
                usuario=request.user,
                modulo="CONCILIACION_BANCARIA",
                accion="AUTO_CONCILIAR",
                detalle=f"Auto-conciliación en extracto EXT-{extracto.pk}: {conciliadas_auto} cruces.",
                referencia=f"EXT-{extracto.pk}",
                origen="WEB",
            )

        return Response(
            {
                "conciliadas_auto": conciliadas_auto,
                "extracto": _construir_detalle_extracto(extracto),
            }
        )


class LineaExtractoConciliarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, linea_id):
        if not _puede_operar_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para conciliar líneas bancarias.")

        accion = (request.data.get("accion") or "conciliar").strip().lower()

        with transaction.atomic():
            linea = get_object_or_404(LineaExtractoBancario.objects.select_for_update(), pk=linea_id)
            extracto = get_object_or_404(ExtractoBancario.objects.select_for_update(), pk=linea.extracto_id)
            if extracto.estado != EstadoExtractoBancario.ABIERTO:
                raise ValidationError({"detail": "No se pueden modificar líneas de un extracto ya cerrado."})

            if accion == "desconciliar":
                if linea.pago_vinculado_id:
                    pago = Pago.objects.select_for_update().get(pk=linea.pago_vinculado_id)
                    pago.estado_conciliacion = EstadoConciliacion.PENDIENTE
                    pago.save(update_fields=["estado_conciliacion"])
                if linea.pago_proveedor_vinculado_id:
                    pp = PagoProveedor.objects.select_for_update().get(pk=linea.pago_proveedor_vinculado_id)
                    pp.estado_conciliacion = "pendiente"
                    pp.save(update_fields=["estado_conciliacion"])
                linea.pago_vinculado = None
                linea.pago_proveedor_vinculado = None
                linea.conciliado = False
                linea.nota_conciliacion = ""
                linea.conciliado_por = None
                linea.conciliado_en = None
                linea.save()
            else:
                pago_id = request.data.get("pago_id")
                pago_prov_id = request.data.get("pago_proveedor_id")
                nota = (request.data.get("nota_conciliacion") or "").strip()

                if pago_id:
                    if linea.tipo != TipoMovimientoExtracto.CREDITO:
                        raise ValidationError({"pago_id": "Solo las líneas de crédito pueden vincularse a cobros de clientes."})
                    if extracto.lineas.filter(conciliado=True, pago_vinculado_id=pago_id).exclude(pk=linea.pk).exists():
                        raise ValidationError({"pago_id": "Este cobro ya está vinculado a otra línea de este extracto."})
                    pago = get_object_or_404(Pago.objects.select_for_update(), pk=pago_id)
                    linea.pago_vinculado = pago
                    linea.pago_proveedor_vinculado = None
                    pago.estado_conciliacion = EstadoConciliacion.CONCILIADO
                    pago.save(update_fields=["estado_conciliacion"])
                elif pago_prov_id:
                    if linea.tipo != TipoMovimientoExtracto.DEBITO:
                        raise ValidationError(
                            {"pago_proveedor_id": "Solo las líneas de débito pueden vincularse a pagos a proveedores."}
                        )
                    if (
                        extracto.lineas.filter(conciliado=True, pago_proveedor_vinculado_id=pago_prov_id)
                        .exclude(pk=linea.pk)
                        .exists()
                    ):
                        raise ValidationError(
                            {"pago_proveedor_id": "Este pago a proveedor ya está vinculado a otra línea de este extracto."}
                        )
                    pp = get_object_or_404(PagoProveedor.objects.select_for_update(), pk=pago_prov_id)
                    linea.pago_proveedor_vinculado = pp
                    linea.pago_vinculado = None
                    pp.estado_conciliacion = "conciliado"
                    pp.save(update_fields=["estado_conciliacion"])
                else:
                    linea.pago_vinculado = None
                    linea.pago_proveedor_vinculado = None
                    if not nota:
                        nota = "Conciliación manual"

                linea.conciliado = True
                linea.nota_conciliacion = nota[:200]
                linea.conciliado_por = request.user
                linea.conciliado_en = timezone.now()
                linea.save()

        return Response(_construir_detalle_extracto(extracto))


class ExtractoCerrarView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not _puede_operar_conciliacion(request.user):
            raise PermissionDenied("No tienes permiso para cerrar conciliaciones bancarias.")

        with transaction.atomic():
            extracto = get_object_or_404(ExtractoBancario.objects.select_for_update(), pk=pk)
            if extracto.estado != EstadoExtractoBancario.ABIERTO:
                raise ValidationError({"detail": "Este extracto ya fue cerrado."})

            detalle = _construir_detalle_extracto(extracto)
            resumen = detalle["resumen"]
            if resumen["pendientes"] > 0:
                raise ValidationError(
                    {
                        "detail": (
                            f"No se puede cerrar la conciliación: aún hay {resumen['pendientes']} "
                            f"movimiento(s) del banco sin conciliar."
                        )
                    }
                )
            if Decimal(resumen["diferencia_conciliacion"]) != ZERO:
                raise ValidationError(
                    {
                        "detail": (
                            f"No se puede cerrar la conciliación: existe una diferencia de "
                            f"L {resumen['diferencia_conciliacion']} (debe ser 0.00)."
                        )
                    }
                )

            extracto.estado = EstadoExtractoBancario.CONCILIADO
            extracto.cerrado_por = request.user
            extracto.cerrado_en = timezone.now()
            extracto.save(update_fields=["estado", "cerrado_por", "cerrado_en"])

            registrar_auditoria(
                usuario=request.user,
                modulo="CONCILIACION_BANCARIA",
                accion="CERRAR_CONCILIACION",
                detalle=(
                    f"Conciliación EXT-{extracto.pk} ({extracto.get_banco_display()} "
                    f"{extracto.periodo_mes:02d}/{extracto.periodo_anio}) cerrada con diferencia L 0.00."
                ),
                referencia=f"EXT-{extracto.pk}",
                origen="WEB",
            )

        return Response(_construir_detalle_extracto(extracto))
