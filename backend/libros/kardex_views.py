import csv
from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from bodega.models import KardexMovimiento, TipoKardex, TipoUbicacion, Ubicacion
from bodega.services import ubicacion_default
from productos.models import Producto

from .models import EmpresaFiscal
from .views import _presentar


def _es_gerencia_o_contabilidad(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia", "contador"))


def _parse_fecha(raw: str, field_name: str):
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError as exc:
        raise ValidationError({field_name: "Fecha inválida. Usa formato YYYY-MM-DD."}) from exc


def _filtrar_kardex(params):
    qs = KardexMovimiento.objects.select_related("producto", "ubicacion", "creado_por").order_by("fecha", "id")

    producto_id = (params.get("producto") or params.get("producto_id") or "").strip()
    ubicacion_id = (params.get("ubicacion") or params.get("ubicacion_id") or "").strip()
    tipo = (params.get("tipo") or "").strip()
    desde = _parse_fecha(params.get("desde") or "", "desde")
    hasta = _parse_fecha(params.get("hasta") or "", "hasta")
    q = (params.get("q") or "").strip()

    if producto_id:
        if not producto_id.isdigit():
            raise ValidationError({"producto": "Identificador de producto inválido."})
        qs = qs.filter(producto_id=int(producto_id))

    ub_filtrada = None
    if ubicacion_id:
        if not ubicacion_id.isdigit():
            raise ValidationError({"ubicacion": "Identificador de ubicación inválido."})
        ub_filtrada = int(ubicacion_id)
        qs = qs.filter(ubicacion_id=ub_filtrada)

    if tipo:
        qs = qs.filter(tipo_movimiento=tipo)
    if desde:
        qs = qs.filter(fecha__date__gte=desde)
    if hasta:
        qs = qs.filter(fecha__date__lte=hasta)
    if q:
        qs = qs.filter(
            Q(documento__icontains=q)
            | Q(nota__icontains=q)
            | Q(lote__icontains=q)
            | Q(producto__nombre__icontains=q)
            | Q(producto__codigo__icontains=q)
        )

    return qs, {
        "producto_id": int(producto_id) if producto_id else None,
        "ubicacion_id": ub_filtrada,
        "tipo": tipo,
        "desde": desde.isoformat() if desde else "",
        "hasta": hasta.isoformat() if hasta else "",
    }


def _serializar_fila(row: KardexMovimiento, por_ubicacion: bool):
    local_dt = timezone.localtime(row.fecha) if timezone.is_aware(row.fecha) else row.fecha
    saldo_cant = row.saldo_ubicacion_cantidad if por_ubicacion else row.saldo_cantidad
    saldo_val = row.saldo_ubicacion_valor if por_ubicacion else row.saldo_valor_total
    return {
        "id": row.id,
        "fecha": local_dt.isoformat(),
        "fecha_corta": local_dt.strftime("%d/%m/%Y %H:%M"),
        "producto_id": row.producto_id,
        "producto_codigo": row.producto.codigo or "",
        "producto_nombre": row.producto.nombre,
        "unidad_codigo": row.producto.unidad_codigo,
        "ubicacion_id": row.ubicacion_id,
        "ubicacion_nombre": row.ubicacion.nombre if row.ubicacion_id else "Bodega Principal",
        "documento": row.documento or f"KDX-{row.id:05d}",
        "tipo_movimiento": row.tipo_movimiento,
        "tipo_label": row.get_tipo_movimiento_display(),
        "lote": row.lote,
        "nota": row.nota,
        "entrada_cantidad": f"{row.entrada_cantidad:.3f}",
        "entrada_costo_unitario": f"{row.entrada_costo_unitario:.4f}",
        "entrada_costo_total": f"{row.entrada_costo_total:.2f}",
        "salida_cantidad": f"{row.salida_cantidad:.3f}",
        "salida_costo_unitario": f"{row.salida_costo_unitario:.4f}",
        "salida_costo_total": f"{row.salida_costo_total:.2f}",
        "saldo_cantidad": f"{saldo_cant:.3f}",
        "saldo_costo_promedio": f"{row.saldo_costo_promedio:.4f}",
        "saldo_valor_total": f"{saldo_val:.2f}",
        "usuario": (row.creado_por.get_full_name().strip() or row.creado_por.username) if row.creado_por_id else "Sistema",
    }


class KardexValorizadoListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia y Contabilidad pueden consultar el Kárdex Valorizado.")

        ubicacion_default()
        Ubicacion.objects.get_or_create(
            codigo="cuarto-frio",
            defaults={"nombre": "Cuarto Frío", "tipo": TipoUbicacion.CUARTO_FRIO, "activa": True},
        )

        qs, filtros = _filtrar_kardex(request.query_params)
        por_ubicacion = filtros["ubicacion_id"] is not None

        aggs = qs.aggregate(
            ent_cant=Sum("entrada_cantidad"),
            ent_val=Sum("entrada_costo_total"),
            sal_cant=Sum("salida_cantidad"),
            sal_val=Sum("salida_costo_total"),
        )
        zero3 = Decimal("0.000")
        zero2 = Decimal("0.00")
        total_count = qs.count()
        rows = list(qs[:500])
        serialized = [_serializar_fila(r, por_ubicacion) for r in rows]

        producto_sel = None
        if filtros["producto_id"]:
            producto_sel = Producto.objects.filter(pk=filtros["producto_id"]).first()
            ultima = qs.last()
            saldo_final_cant = (
                (ultima.saldo_ubicacion_cantidad if por_ubicacion else ultima.saldo_cantidad)
                if ultima is not None
                else zero3
            )
            saldo_final_cpp = (
                ultima.saldo_costo_promedio
                if ultima is not None
                else (producto_sel.costo_promedio if producto_sel is not None else Decimal("0.0000"))
            )
            saldo_final_val = (
                (ultima.saldo_ubicacion_valor if por_ubicacion else ultima.saldo_valor_total)
                if ultima is not None
                else zero2
            )
        else:
            ultimos_por_producto = {}
            for row_vals in qs.values(
                "producto_id",
                "saldo_cantidad",
                "saldo_valor_total",
                "saldo_ubicacion_cantidad",
                "saldo_ubicacion_valor",
            ):
                ultimos_por_producto[row_vals["producto_id"]] = row_vals
            saldo_final_cant = zero3
            saldo_final_val = zero2
            for rv in ultimos_por_producto.values():
                saldo_final_cant += rv["saldo_ubicacion_cantidad"] if por_ubicacion else rv["saldo_cantidad"]
                saldo_final_val += rv["saldo_ubicacion_valor"] if por_ubicacion else rv["saldo_valor_total"]
            saldo_final_cpp = (
                (saldo_final_val / saldo_final_cant).quantize(Decimal("0.0001"))
                if saldo_final_cant > 0
                else Decimal("0.0000")
            )

        productos = [
            {
                "id": p.id,
                "codigo": p.codigo or "",
                "nombre": p.nombre,
                "unidad_codigo": p.unidad_codigo,
                "costo_promedio": f"{p.costo_promedio:.4f}",
                "costo_ultimo": f"{p.costo_ultimo:.4f}",
            }
            for p in Producto.objects.filter(activo=True).order_by("nombre")
        ]
        ubicaciones = [
            {
                "id": u.id,
                "codigo": u.codigo,
                "nombre": u.nombre,
                "tipo": u.tipo,
                "tipo_label": u.get_tipo_display(),
            }
            for u in Ubicacion.objects.filter(activa=True).order_by("tipo", "nombre")
        ]
        tipos = [{"code": code, "label": label} for code, label in TipoKardex.choices]

        return Response(
            {
                "count": total_count,
                "por_ubicacion": por_ubicacion,
                "filtros": filtros,
                "resumen": {
                    "movimientos": total_count,
                    "entrada_cantidad": f"{(aggs['ent_cant'] or zero3):.3f}",
                    "entrada_valor": f"{(aggs['ent_val'] or zero2):.2f}",
                    "salida_cantidad": f"{(aggs['sal_cant'] or zero3):.3f}",
                    "salida_valor": f"{(aggs['sal_val'] or zero2):.2f}",
                    "saldo_cantidad": f"{saldo_final_cant:.3f}",
                    "saldo_costo_promedio": f"{saldo_final_cpp:.4f}",
                    "saldo_valor_total": f"{saldo_final_val:.2f}",
                },
                "productos": productos,
                "ubicaciones": ubicaciones,
                "tipos": tipos,
                "results": serialized,
            }
        )


KARDEX_HEADERS = [
    "Fecha",
    "Producto",
    "Ubicación",
    "Documento / Referencia",
    "Tipo de movimiento",
    "Entrada Cant.",
    "Entrada Costo Unit.",
    "Entrada Total",
    "Salida Cant.",
    "Salida Costo Unit.",
    "Salida Total",
    "Saldo Cant.",
    "Saldo Costo Prom.",
    "Saldo Valor Total",
    "Usuario",
]


class KardexValorizadoExcelView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia y Contabilidad pueden exportar el Kárdex Valorizado.")

        from openpyxl import Workbook

        qs, filtros = _filtrar_kardex(request.query_params)
        por_ubicacion = filtros["ubicacion_id"] is not None
        company = EmpresaFiscal.objects.order_by("id").first()
        razon = company.razon_social if company else "DEPÓSITO OLANCHITO"

        rows = []
        for row in qs.iterator():
            item = _serializar_fila(row, por_ubicacion)
            prod_label = f"{item['producto_codigo']} · {item['producto_nombre']}" if item["producto_codigo"] else item["producto_nombre"]
            rows.append(
                [
                    item["fecha_corta"],
                    prod_label,
                    item["ubicacion_nombre"],
                    item["documento"],
                    item["tipo_label"],
                    float(item["entrada_cantidad"]),
                    float(item["entrada_costo_unitario"]),
                    float(item["entrada_costo_total"]),
                    float(item["salida_cantidad"]),
                    float(item["salida_costo_unitario"]),
                    float(item["salida_costo_total"]),
                    float(item["saldo_cantidad"]),
                    float(item["saldo_costo_promedio"]),
                    float(item["saldo_valor_total"]),
                    item["usuario"],
                ]
            )

        book = Workbook()
        sheet = book.active
        sheet.title = "Kardex Valorizado"
        subtitulo = f"{razon} · Método Costo Promedio Ponderado."
        if filtros["desde"] or filtros["hasta"]:
            subtitulo += f" Rango: {filtros['desde'] or 'Inicio'} al {filtros['hasta'] or 'Hoy'}."
        _presentar(
            sheet,
            "Kárdex Valorizado (Costo Promedio Ponderado)",
            subtitulo,
            KARDEX_HEADERS,
            rows,
            "KardexValorizado",
            {6, 7, 9, 10, 12, 13},
        )
        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="kardex-valorizado.xlsx"'
        book.save(response)
        return response


class KardexValorizadoCsvView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _es_gerencia_o_contabilidad(request.user):
            raise PermissionDenied("Solo Gerencia y Contabilidad pueden exportar el Kárdex Valorizado.")

        qs, filtros = _filtrar_kardex(request.query_params)
        por_ubicacion = filtros["ubicacion_id"] is not None

        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="kardex-valorizado.csv"'
        # UTF-8 BOM para compatibilidad directa con Excel en español
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(KARDEX_HEADERS)
        for row in qs.iterator():
            item = _serializar_fila(row, por_ubicacion)
            prod_label = f"{item['producto_codigo']} · {item['producto_nombre']}" if item["producto_codigo"] else item["producto_nombre"]
            writer.writerow(
                [
                    item["fecha_corta"],
                    prod_label,
                    item["ubicacion_nombre"],
                    item["documento"],
                    item["tipo_label"],
                    item["entrada_cantidad"],
                    item["entrada_costo_unitario"],
                    item["entrada_costo_total"],
                    item["salida_cantidad"],
                    item["salida_costo_unitario"],
                    item["salida_costo_total"],
                    item["saldo_cantidad"],
                    item["saldo_costo_promedio"],
                    item["saldo_valor_total"],
                    item["usuario"],
                ]
            )
        return response
