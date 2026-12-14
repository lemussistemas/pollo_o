import io
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import HttpResponse
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from clientes.models import PuntoVenta, RutaCliente, ZonaCliente
from productos.models import Categoria

from .models import EstadoFactura, Factura, FormaPago

ZERO = Decimal("0.00")
ZERO_QTY = Decimal("0.000")


def _q2(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q3(value):
    return Decimal(value).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _empty_bucket():
    return {
        "unidades": ZERO_QTY,
        "libras": ZERO_QTY,
        "efectivo": ZERO,
        "transferencia": ZERO,
        "credito": ZERO,
        "descuento": ZERO,
        "total": ZERO,
        "lineas": 0,
    }


def _add_bucket(bucket, unidades, libras, efectivo, transferencia, credito, total, descuento=ZERO):
    bucket["unidades"] += unidades
    bucket["libras"] += libras
    bucket["efectivo"] += efectivo
    bucket["transferencia"] += transferencia
    bucket["credito"] += credito
    bucket["descuento"] += descuento
    bucket["total"] += total
    bucket["lineas"] += 1


def _serialize_bucket(categoria, bucket):
    return {
        "categoria": categoria,
        "unidades": f"{_q3(bucket['unidades']):.3f}",
        "libras": f"{_q3(bucket['libras']):.3f}",
        "efectivo": f"{_q2(bucket['efectivo']):.2f}",
        "transferencia": f"{_q2(bucket['transferencia']):.2f}",
        "credito": f"{_q2(bucket['credito']):.2f}",
        "descuento": f"{_q2(bucket['descuento']):.2f}",
        "total": f"{_q2(bucket['total']):.2f}",
        "lineas": bucket["lineas"],
    }


def _check_report_permission(user):
    if (
        user.has_access("reportes.operacion", "own")
        or user.has_access("reportes.finanzas", "view")
        or user.has_access("contabilidad.libros", "view")
    ):
        return
    raise PermissionDenied("No tienes permiso para consultar informes de ventas.")


def construir_informe_categorias(user, params):
    _check_report_permission(user)
    User = get_user_model()

    facturas = (
        Factura.objects.filter(estado=EstadoFactura.VIGENTE)
        .select_related("cliente", "cliente__vendedor", "punto", "creado_por")
        .prefetch_related("lineas", "pagos", "notas")
        .order_by("fecha", "id")
    )

    access = user.access_map()
    is_own_only = (
        access.get("reportes.operacion") == "own"
        and not user.has_access("reportes.finanzas", "view")
        and not user.has_access("contabilidad.libros", "view")
    )
    if is_own_only:
        facturas = facturas.filter(Q(creado_por=user) | Q(cliente__vendedor=user))

    desde = (params.get("desde") or "").strip()
    hasta = (params.get("hasta") or "").strip()
    vendedor_id = (params.get("vendedor") or "").strip()
    ruta = (params.get("ruta") or "").strip()
    zona = (params.get("zona") or "").strip()
    punto_id = (params.get("punto") or "").strip()
    categoria_filter = (params.get("categoria") or "").strip()

    if desde:
        facturas = facturas.filter(fecha__gte=desde)
    if hasta:
        facturas = facturas.filter(fecha__lte=hasta)
    if vendedor_id and vendedor_id.isdigit():
        vid = int(vendedor_id)
        facturas = facturas.filter(Q(cliente__vendedor_id=vid) | Q(creado_por_id=vid))
    if ruta:
        facturas = facturas.filter(cliente__ruta=ruta)
    if zona:
        facturas = facturas.filter(cliente__zona=zona)
    if punto_id and punto_id.isdigit():
        facturas = facturas.filter(punto_id=int(punto_id))

    general = defaultdict(_empty_bucket)
    totales_general = _empty_bucket()

    by_seller = defaultdict(lambda: {"nombre": "", "cats": defaultdict(_empty_bucket), "totales": _empty_bucket()})
    by_route = defaultdict(lambda: {"label": "", "cats": defaultdict(_empty_bucket), "totales": _empty_bucket()})
    by_point = defaultdict(lambda: {"nombre": "", "cats": defaultdict(_empty_bucket), "totales": _empty_bucket()})

    ruta_labels = dict(RutaCliente.choices)
    detalle_precios = []

    for factura in facturas:
        bruto = factura.total_bruto()
        if bruto <= 0:
            continue
        efec_fac = sum((p.monto for p in factura.pagos.all() if p.forma == FormaPago.EFECTIVO), ZERO)
        transf_fac = sum((p.monto for p in factura.pagos.all() if p.forma == FormaPago.TRANSFERENCIA), ZERO)
        cred_fac = max(ZERO, bruto - efec_fac - transf_fac)

        seller_obj = factura.cliente.vendedor or factura.creado_por
        seller_key = seller_obj.id if seller_obj else 0
        seller_name = (
            (seller_obj.get_full_name().strip() or seller_obj.username)
            if seller_obj
            else "Sin vendedor asignado"
        )
        route_key = factura.cliente.ruta or "sin_ruta"
        route_label = ruta_labels.get(factura.cliente.ruta, "Sin ruta")
        point_key = factura.punto_id
        point_name = factura.punto.name

        for line in factura.lineas.all():
            cat_name = (line.categoria_nombre or "").strip() or "Sin categoría"
            if categoria_filter and cat_name != categoria_filter:
                continue

            ratio = line.importe / bruto
            efec_l = _q2(efec_fac * ratio)
            transf_l = _q2(transf_fac * ratio)
            cred_l = _q2(cred_fac * ratio)
            # Keep total exact to historical line.importe
            total_l = _q2(line.importe)
            unidades_l = _q3(line.unidades or ZERO_QTY)
            libras_l = _q3(line.libras or ZERO_QTY)
            desc_l = _q2(line.descuento_total or line.descuento or ZERO)

            _add_bucket(general[cat_name], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)
            _add_bucket(totales_general, unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)

            by_seller[seller_key]["nombre"] = seller_name
            _add_bucket(by_seller[seller_key]["cats"][cat_name], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)
            _add_bucket(by_seller[seller_key]["totales"], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)

            by_route[route_key]["label"] = route_label
            _add_bucket(by_route[route_key]["cats"][cat_name], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)
            _add_bucket(by_route[route_key]["totales"], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)

            by_point[point_key]["nombre"] = point_name
            _add_bucket(by_point[point_key]["cats"][cat_name], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)
            _add_bucket(by_point[point_key]["totales"], unidades_l, libras_l, efec_l, transf_l, cred_l, total_l, desc_l)

            if len(detalle_precios) < 200:
                p_lista = line.precio_lista if (line.precio_lista and line.precio_lista > 0) else line.precio
                p_aplicado = line.precio_aplicado if (line.precio_aplicado and line.precio_aplicado > 0) else line.precio
                detalle_precios.append(
                    {
                        "fecha": factura.fecha.isoformat(),
                        "factura": factura.codigo,
                        "cliente": factura.cliente.nombre,
                        "vendedor": seller_name,
                        "ruta": route_label,
                        "punto": point_name,
                        "codigo_articulo": line.codigo_articulo,
                        "descripcion": line.descripcion,
                        "categoria": cat_name,
                        "unidad_medida": line.unidad_medida,
                        "unidades": f"{unidades_l:.3f}",
                        "libras": f"{libras_l:.3f}",
                        "precio_historico": f"{_q2(line.precio):.2f}",
                        "precio_lista": f"{_q2(p_lista):.2f}",
                        "precio_aplicado": f"{_q2(p_aplicado):.2f}",
                        "descuento_total": f"{desc_l:.2f}",
                        "tipo_precio": line.tipo_precio,
                        "importe": f"{total_l:.2f}",
                    }
                )

    general_rows = [_serialize_bucket(cat, general[cat]) for cat in sorted(general.keys())]
    vendedores_rows = [
        {
            "vendedor_id": key,
            "vendedor": entry["nombre"],
            "categorias": [_serialize_bucket(cat, entry["cats"][cat]) for cat in sorted(entry["cats"].keys())],
            "totales": _serialize_bucket("TOTAL", entry["totales"]),
        }
        for key, entry in sorted(by_seller.items(), key=lambda item: item[1]["nombre"])
    ]
    rutas_rows = [
        {
            "ruta": key,
            "ruta_label": entry["label"],
            "categorias": [_serialize_bucket(cat, entry["cats"][cat]) for cat in sorted(entry["cats"].keys())],
            "totales": _serialize_bucket("TOTAL", entry["totales"]),
        }
        for key, entry in sorted(by_route.items(), key=lambda item: item[1]["label"])
    ]
    puntos_rows = [
        {
            "punto_id": key,
            "punto": entry["nombre"],
            "categorias": [_serialize_bucket(cat, entry["cats"][cat]) for cat in sorted(entry["cats"].keys())],
            "totales": _serialize_bucket("TOTAL", entry["totales"]),
        }
        for key, entry in sorted(by_point.items(), key=lambda item: item[1]["nombre"])
    ]

    vendedores_opt = [
        {"id": u.id, "nombre": u.get_full_name().strip() or u.username}
        for u in User.objects.filter(is_active=True).order_by("first_name", "username")
    ]
    puntos_opt = [{"id": p.id, "code": p.code, "name": p.name} for p in PuntoVenta.objects.all()]
    categorias_opt = list(Categoria.objects.filter(activa=True).values_list("nombre", flat=True).order_by("nombre"))

    return {
        "filtros": {
            "desde": desde,
            "hasta": hasta,
            "vendedor": vendedor_id,
            "ruta": ruta,
            "zona": zona,
            "punto": punto_id,
            "categoria": categoria_filter,
        },
        "general": general_rows,
        "totales": _serialize_bucket("TOTAL", totales_general),
        "por_vendedor": vendedores_rows,
        "por_ruta": rutas_rows,
        "por_punto": puntos_rows,
        "detalle_historico": detalle_precios,
        "opciones": {
            "vendedores": vendedores_opt,
            "puntos": puntos_opt,
            "rutas": [{"code": c, "name": label} for c, label in RutaCliente.choices],
            "zonas": [{"code": c, "name": label} for c, label in ZonaCliente.choices],
            "categorias": categorias_opt,
        },
    }


class ReporteVentasCategoriasView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        data = construir_informe_categorias(request.user, request.query_params)
        return Response(data)


class ReporteVentasCategoriasExcelView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        data = construir_informe_categorias(request.user, request.query_params)
        wb = openpyxl.Workbook()

        header_fill = PatternFill(start_color="003D82", end_color="003D82", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        total_fill = PatternFill(start_color="FFF4CC", end_color="FFF4CC", fill_type="solid")
        total_font = Font(bold=True, color="003D82")
        title_font = Font(size=13, bold=True, color="003D82")

        def write_sheet(ws, title, headers, rows):
            ws.cell(row=1, column=1, value="DEPÓSITO OLANCHITO — INFORME DE VENTAS POR CATEGORÍA").font = title_font
            ws.cell(row=2, column=1, value=title)
            for col_idx, text in enumerate(headers, start=1):
                cell = ws.cell(row=4, column=col_idx, value=text)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center")
            for r_idx, row_vals in enumerate(rows, start=5):
                is_total = any(str(v).upper() == "TOTAL" for v in row_vals[:2])
                for c_idx, val in enumerate(row_vals, start=1):
                    cell = ws.cell(row=r_idx, column=c_idx, value=val)
                    if is_total:
                        cell.fill = total_fill
                        cell.font = total_font
            for col_idx in range(1, len(headers) + 1):
                ws.column_dimensions[get_column_letter(col_idx)].width = 18

        ws_gen = wb.active
        ws_gen.title = "General"
        gen_rows = [
            [
                r["categoria"],
                float(r["unidades"]),
                float(r["libras"]),
                float(r["efectivo"]),
                float(r["transferencia"]),
                float(r["credito"]),
                float(r["total"]),
            ]
            for r in data["general"]
        ]
        t = data["totales"]
        gen_rows.append(
            [
                "TOTAL",
                float(t["unidades"]),
                float(t["libras"]),
                float(t["efectivo"]),
                float(t["transferencia"]),
                float(t["credito"]),
                float(t["total"]),
            ]
        )
        write_sheet(
            ws_gen,
            "Consolidado general por categoría",
            ["Categoría", "Unidades", "Libras", "Efectivo (L)", "Transferencia (L)", "Crédito (L)", "Total (L)"],
            gen_rows,
        )

        ws_vend = wb.create_sheet("Por Vendedor")
        vend_rows = []
        for grp in data["por_vendedor"]:
            for r in grp["categorias"]:
                vend_rows.append(
                    [
                        grp["vendedor"],
                        r["categoria"],
                        float(r["unidades"]),
                        float(r["libras"]),
                        float(r["efectivo"]),
                        float(r["transferencia"]),
                        float(r["credito"]),
                        float(r["total"]),
                    ]
                )
            gt = grp["totales"]
            vend_rows.append(
                [
                    grp["vendedor"],
                    "TOTAL",
                    float(gt["unidades"]),
                    float(gt["libras"]),
                    float(gt["efectivo"]),
                    float(gt["transferencia"]),
                    float(gt["credito"]),
                    float(gt["total"]),
                ]
            )
        write_sheet(
            ws_vend,
            "Ventas por vendedor y categoría",
            ["Vendedor", "Categoría", "Unidades", "Libras", "Efectivo (L)", "Transferencia (L)", "Crédito (L)", "Total (L)"],
            vend_rows,
        )

        ws_ruta = wb.create_sheet("Por Ruta")
        ruta_rows = []
        for grp in data["por_ruta"]:
            for r in grp["categorias"]:
                ruta_rows.append(
                    [
                        grp["ruta_label"],
                        r["categoria"],
                        float(r["unidades"]),
                        float(r["libras"]),
                        float(r["efectivo"]),
                        float(r["transferencia"]),
                        float(r["credito"]),
                        float(r["total"]),
                    ]
                )
            gt = grp["totales"]
            ruta_rows.append(
                [
                    grp["ruta_label"],
                    "TOTAL",
                    float(gt["unidades"]),
                    float(gt["libras"]),
                    float(gt["efectivo"]),
                    float(gt["transferencia"]),
                    float(gt["credito"]),
                    float(gt["total"]),
                ]
            )
        write_sheet(
            ws_ruta,
            "Ventas por ruta y categoría",
            ["Ruta", "Categoría", "Unidades", "Libras", "Efectivo (L)", "Transferencia (L)", "Crédito (L)", "Total (L)"],
            ruta_rows,
        )

        ws_pdv = wb.create_sheet("Por Punto")
        pdv_rows = []
        for grp in data["por_punto"]:
            for r in grp["categorias"]:
                pdv_rows.append(
                    [
                        grp["punto"],
                        r["categoria"],
                        float(r["unidades"]),
                        float(r["libras"]),
                        float(r["efectivo"]),
                        float(r["transferencia"]),
                        float(r["credito"]),
                        float(r["total"]),
                    ]
                )
            gt = grp["totales"]
            pdv_rows.append(
                [
                    grp["punto"],
                    "TOTAL",
                    float(gt["unidades"]),
                    float(gt["libras"]),
                    float(gt["efectivo"]),
                    float(gt["transferencia"]),
                    float(gt["credito"]),
                    float(gt["total"]),
                ]
            )
        write_sheet(
            ws_pdv,
            "Ventas por punto de venta y categoría",
            ["Punto de venta", "Categoría", "Unidades", "Libras", "Efectivo (L)", "Transferencia (L)", "Crédito (L)", "Total (L)"],
            pdv_rows,
        )

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        response = HttpResponse(
            buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="informe-ventas-categorias.xlsx"'
        return response
