from decimal import Decimal

from django.db.models import Count, Max, Q, Sum
from django.http import HttpResponse
from django.db.models.functions import Coalesce, ExtractMonth
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import require_access

from facturacion.models import EstadoFactura, EstadoNota, Factura, NotaCredito, Pago

from .models import CierreDiario, CompraMensual, DocumentoVenta, EmpresaFiscal, Proveedor, VendedorReporte, VentaMensual
from .serializers import CierreDiarioSerializer, DocumentoVentaSerializer

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


class DocumentoPagination(PageNumberPagination):
    page_size = 25


def _money(value):
    return f"{(value or 0):.2f}"


def _months(items):
    amounts = ["0.00"] * 12
    for item in items:
        amounts[item.mes - 1] = _money(item.monto)
    return amounts


class LibroResumenView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        company = EmpresaFiscal.objects.order_by("id").first()
        documents = DocumentoVenta.objects.all()
        zero = Decimal("0.00")
        totals = documents.aggregate(
            total=Coalesce(Sum("total"), zero),
            exenta=Coalesce(Sum("exenta"), zero),
            exonerada=Coalesce(Sum("exonerada"), zero),
            gravada_15=Coalesce(Sum("gravada_15"), zero),
            isv_15=Coalesce(Sum("isv_15"), zero),
            gravada_18=Coalesce(Sum("gravada_18"), zero),
            isv_18=Coalesce(Sum("isv_18"), zero),
            descuento=Coalesce(Sum("descuento"), zero),
        )
        by_state = {row["estado"]: row["n"] for row in documents.values("estado").annotate(n=Count("id"))}
        by_condition = {
            row["condicion"]: {"documentos": row["n"], "total": _money(row["total"])}
            for row in documents.values("condicion").annotate(n=Count("id"), total=Sum("total"))
        }
        return Response(
            {
                "razon_social": company.razon_social if company else "",
                "nombre": company.nombre if company else "",
                "desde": company.desde if company else None,
                "hasta": company.hasta if company else None,
                "documentos": documents.count(),
                "vigentes": by_state.get("VIGENTE", 0),
                "anulados": by_state.get("ANULADO", 0),
                "clientes": documents.values("cliente").distinct().count(),
                "cajas": list(documents.order_by("caja").values_list("caja", flat=True).distinct()),
                "ventas_netas": _money(totals["total"]),
                "exentas": _money(totals["exenta"]),
                "exoneradas": _money(totals["exonerada"]),
                "gravada_15": _money(totals["gravada_15"]),
                "isv_15": _money(totals["isv_15"]),
                "gravada_18": _money(totals["gravada_18"]),
                "isv_18": _money(totals["isv_18"]),
                "descuentos": _money(totals["descuento"]),
                "contado": by_condition.get("CONTADO", {"documentos": 0, "total": "0.00"}),
                "credito": by_condition.get("CREDITO", {"documentos": 0, "total": "0.00"}),
                "alertas_sar": _get_alertas_sar_cai(),
            }
        )


def _get_alertas_sar_cai():
    from .cierre_diario_views import alertas_sar_cai

    return alertas_sar_cai()


def _documentos(params):
    queryset = DocumentoVenta.objects.all()
    query = params.get("q", "").strip()
    if query:
        queryset = queryset.filter(
            Q(cliente__icontains=query)
            | Q(numero__icontains=query)
            | Q(rtn__icontains=query)
            | Q(serie__icontains=query)
        )
    if params.get("caja"):
        queryset = queryset.filter(caja=params["caja"])
    if params.get("condicion"):
        queryset = queryset.filter(condicion=params["condicion"])
    if params.get("estado"):
        queryset = queryset.filter(estado=params["estado"])
    if params.get("desde"):
        queryset = queryset.filter(fecha__gte=params["desde"])
    if params.get("hasta"):
        queryset = queryset.filter(fecha__lte=params["hasta"])
    orden = params.get("orden", "").strip().lower()
    if orden == "antigua":
        queryset = queryset.order_by("fecha", "id")
    else:
        queryset = queryset.order_by("-fecha", "-id")
    return queryset


class DocumentoListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        page = DocumentoPagination()
        chunk = page.paginate_queryset(_documentos(request.query_params), request, view=self)
        return page.get_paginated_response(DocumentoVentaSerializer(chunk, many=True).data)


def _presentar(sheet, titulo, subtitulo, headers, rows, tabla, montos):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    ultima = get_column_letter(len(headers))
    sheet.merge_cells(f"A1:{ultima}1")
    sheet.merge_cells(f"A2:{ultima}2")
    sheet.merge_cells(f"A3:{ultima}3")
    sheet["A1"] = "DEPÓSITO OLANCHITO · POLLO REY"
    sheet["A1"].font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor="10284A")
    sheet["A1"].alignment = Alignment(vertical="center", indent=1)
    sheet.row_dimensions[1].height = 30
    sheet["A2"] = titulo
    sheet["A2"].font = Font(name="Calibri", size=14, bold=True, color="10284A")
    sheet["A2"].alignment = Alignment(vertical="center", indent=1)
    sheet["A3"] = subtitulo
    sheet["A3"].font = Font(name="Calibri", size=11, color="5D6D86")
    sheet["A3"].alignment = Alignment(wrap_text=True, vertical="center", indent=1)
    sheet.row_dimensions[3].height = 32
    sheet.append([])
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    ultima_fila = 5 + max(len(rows), 1)
    if not rows:
        sheet.append([""] * len(headers))
    ref = f"A5:{ultima}{ultima_fila}"
    table = Table(displayName=tabla, ref=ref)
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    sheet.add_table(table)
    for index, header in enumerate(headers, start=1):
        letter = get_column_letter(index)
        anchos = {"Cliente": 36, "CAI": 28, "Concepto": 24, "Valor": 18, "Nota": 42}
        width = anchos.get(header, max(len(str(header)) + 3, 14))
        sheet.column_dimensions[letter].width = min(width, 46)
        if index - 1 not in montos:
            continue
        for cell in sheet[letter][5:]:
            cell.number_format = "#,##0.00"
    sheet.freeze_panes = "A6"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = "1:5"
    sheet.sheet_properties.tabColor = "10284A"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_TABLOID
    sheet.oddHeader.left.text = "Depósito Olanchito"
    sheet.oddHeader.right.text = "Pollo Rey"


class DocumentoExcelView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        from openpyxl import Workbook

        documents = _documentos(request.query_params)
        zero = Decimal("0.00")
        totals = documents.aggregate(
            total=Coalesce(Sum("total"), zero),
            exenta=Coalesce(Sum("exenta"), zero),
            exonerada=Coalesce(Sum("exonerada"), zero),
            gravada_15=Coalesce(Sum("gravada_15"), zero),
            isv_15=Coalesce(Sum("isv_15"), zero),
            gravada_18=Coalesce(Sum("gravada_18"), zero),
            isv_18=Coalesce(Sum("isv_18"), zero),
            descuento=Coalesce(Sum("descuento"), zero),
        )
        vigentes = documents.filter(estado="VIGENTE").count()
        anulados = documents.filter(estado="ANULADO").count()
        company = EmpresaFiscal.objects.order_by("id").first()
        razon = company.razon_social if company else "DEPOSITO OLANCHITO"
        book = Workbook()
        resumen = book.active
        resumen.title = "Resumen"
        _presentar(
            resumen,
            "Libro de ventas",
            f"{razon}. Resumen del filtro aplicado. El detalle está en la hoja Documentos.",
            ["Concepto", "Valor"],
            [
                ["Documentos", documents.count()],
                ["Vigentes", vigentes],
                ["Anulados", anulados],
                ["Ventas netas", float(totals["total"])],
                ["Exentas", float(totals["exenta"])],
                ["Exoneradas", float(totals["exonerada"])],
                ["Gravada 15%", float(totals["gravada_15"])],
                ["ISV 15%", float(totals["isv_15"])],
                ["Gravada 18%", float(totals["gravada_18"])],
                ["ISV 18%", float(totals["isv_18"])],
                ["Descuentos", float(totals["descuento"])],
            ],
            "ResumenLibro",
            {3, 4, 5, 6, 7, 8, 9, 10},
        )
        detalle = book.create_sheet("Documentos")
        headers = [
            "Fecha",
            "Caja",
            "Tipo",
            "Serie",
            "Número",
            "CAI",
            "Límite de emisión",
            "Cliente",
            "RTN",
            "Condición",
            "Forma de pago",
            "Moneda",
            "Estado",
            "Exenta",
            "Exonerada",
            "Gravada 15%",
            "ISV 15%",
            "Gravada 18%",
            "ISV 18%",
            "Descuento",
            "Total",
        ]
        rows = [
            [
                document.fecha.strftime("%d/%m/%Y") if document.fecha else "",
                document.caja,
                document.tipo,
                document.serie,
                document.numero,
                document.cai,
                document.fecha_limite.strftime("%d/%m/%Y") if document.fecha_limite else "",
                document.cliente,
                document.rtn,
                "Crédito" if document.condicion == "CREDITO" else "Contado",
                document.forma_pago,
                document.moneda,
                "Anulado" if document.estado == "ANULADO" else "Vigente",
                float(document.exenta or 0),
                float(document.exonerada or 0),
                float(document.gravada_15 or 0),
                float(document.isv_15 or 0),
                float(document.gravada_18 or 0),
                float(document.isv_18 or 0),
                float(document.descuento or 0),
                float(document.total or 0),
            ]
            for document in documents.iterator()
        ]
        _presentar(
            detalle,
            "Libro de ventas",
            f"{razon}. Cada documento del filtro, con su CAI y el desglose guardado.",
            headers,
            rows,
            "DocumentosLibro",
            {13, 14, 15, 16, 17, 18, 19, 20},
        )
        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="libro-ventas.xlsx"'
        book.save(response)
        return response


class ProveedorListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        payload = []
        for supplier in Proveedor.objects.prefetch_related("compras"):
            months = _months(supplier.compras.all())
            payload.append(
                {
                    "id": supplier.id,
                    "nombre": supplier.nombre,
                    "meses": months,
                    "total": _money(sum(compra.monto for compra in supplier.compras.all())),
                }
            )
        payload.sort(key=lambda item: Decimal(item["total"]), reverse=True)
        return Response({"meses": MESES, "proveedores": payload})


class VendedorReporteListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        payload = []
        for seller in VendedorReporte.objects.prefetch_related("ventas"):
            payload.append(
                {
                    "id": seller.id,
                    "nombre": seller.nombre,
                    "meses": _months(seller.ventas.all()),
                    "total": _money(sum(sale.monto for sale in seller.ventas.all())),
                }
            )
        payload.sort(key=lambda item: Decimal(item["total"]), reverse=True)
        return Response({"meses": MESES, "vendedores": payload})


class CierreListView(APIView):
    permission_classes = [IsAuthenticated, require_access("contabilidad.libros")]

    def get(self, request):
        from datetime import date, timedelta
        from django.utils import timezone
        from .models import SnapshotInventarioDiario
        from .resumen_gerencia import serializar_snapshot_inventario

        closings = CierreDiario.objects.all()

        dias_param = request.query_params.get("dias")
        if dias_param:
            try:
                dias = int(dias_param)
                if dias > 0:
                    desde = timezone.localdate() - timedelta(days=dias - 1)
                    closings = closings.filter(fecha__gte=desde)
            except (TypeError, ValueError):
                pass

        fecha_desde = request.query_params.get("fecha_desde")
        if fecha_desde:
            try:
                closings = closings.filter(fecha__gte=date.fromisoformat(fecha_desde))
            except ValueError:
                pass

        fecha_hasta = request.query_params.get("fecha_hasta")
        if fecha_hasta:
            try:
                closings = closings.filter(fecha__lte=date.fromisoformat(fecha_hasta))
            except ValueError:
                pass

        closings_list = list(closings)
        fechas = [c.fecha for c in closings_list]
        snapshots_por_fecha = {
            s.fecha: serializar_snapshot_inventario(s)
            for s in SnapshotInventarioDiario.objects.filter(fecha__in=fechas)
        }

        data = CierreDiarioSerializer(closings_list, many=True).data
        for item, cierre in zip(data, closings_list):
            item["inicio_dia"] = snapshots_por_fecha.get(cierre.fecha)

        total = closings.aggregate(total=Coalesce(Sum("total"), Decimal("0.00")))["total"]
        return Response(
            {
                "total": _money(total),
                "cierres": data,
            }
        )


CORTOS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
LARGOS = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def _por_mes(queryset, amount="total"):
    rows = queryset.annotate(mes=ExtractMonth("fecha")).values("mes").annotate(total=Sum(amount), n=Count("id"))
    totals = {row["mes"]: row["total"] or Decimal("0") for row in rows}
    counts = {row["mes"]: row["n"] for row in rows}
    return [
        {"mes": month, "etiqueta": CORTOS[month - 1], "total": _money(totals.get(month)), "documentos": counts.get(month, 0)}
        for month in range(1, 13)
    ]


def _variacion(serie):
    used = [item for item in serie if Decimal(item["total"]) > 0]
    if len(used) < 2:
        return None
    actual = Decimal(used[-1]["total"])
    anterior = Decimal(used[-2]["total"])
    if anterior == 0:
        return None
    cambio = ((actual - anterior) / anterior * Decimal("100")).quantize(Decimal("0.1"))
    return {
        "mes": LARGOS[used[-1]["mes"] - 1],
        "contra": LARGOS[used[-2]["mes"] - 1],
        "porcentaje": f"{cambio}",
    }


class ReporteEmpresaView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        from .cierre_automatico import asegurar_cierre_automatico_al_dia

        asegurar_cierre_automatico_al_dia(user)
        finanzas = user.has_access("reportes.finanzas") or user.has_access("contabilidad.libros")
        if not finanzas and not user.has_access("reportes.operacion"):
            raise PermissionDenied("No tienes permiso para esta acción.")
        propio = user.access_map().get("reportes.operacion") == "own" and not finanzas
        payload = {"alcance": "propio" if propio else "empresa", "operacion": _operacion(user if propio else None)}
        if finanzas:
            payload["libro"] = _libro(request.query_params.get("anio"))
        return Response(payload)


def _operacion(vendedor):
    facturas = Factura.objects.filter(estado=EstadoFactura.VIGENTE)
    if vendedor is not None:
        facturas = facturas.filter(cliente__vendedor=vendedor)
    ids = facturas.values("id")
    bruto = facturas.aggregate(total=Coalesce(Sum("total_documento"), Decimal("0")))["total"]
    cobrado = Pago.objects.filter(factura_id__in=ids).aggregate(total=Coalesce(Sum("monto"), Decimal("0")))["total"]
    notas = NotaCredito.objects.filter(factura_id__in=ids, estado=EstadoNota.VIGENTE).aggregate(
        total=Coalesce(Sum("total"), Decimal("0"))
    )["total"]
    por_canal = []
    for row in facturas.values("canal").annotate(total=Sum("total_documento"), n=Count("id")).order_by("canal"):
        por_canal.append({"canal": row["canal"], "documentos": row["n"], "total": _money(row["total"])})
    return {
        "facturas": facturas.count(),
        "vendido": _money(bruto),
        "cobrado": _money(cobrado),
        "notas": _money(notas),
        "saldo": _money(bruto - notas - cobrado),
        "canales": por_canal,
    }


def _libro(anio):
    years = [item.year for item in DocumentoVenta.objects.dates("fecha", "year", order="DESC")]
    if anio:
        try:
            year = int(str(anio)[:4])
        except ValueError:
            year = years[0] if years else None
    elif years:
        year = years[0]
    else:
        year = None
    documents = DocumentoVenta.objects.filter(estado__iexact="VIGENTE")
    if year:
        documents = documents.filter(fecha__year=year)
    zero = Decimal("0.00")
    totals = documents.aggregate(
        total=Coalesce(Sum("total"), zero),
        exenta=Coalesce(Sum("exenta"), zero),
        isv=Coalesce(Sum("isv_15"), zero) + Coalesce(Sum("isv_18"), zero),
        descuento=Coalesce(Sum("descuento"), zero),
    )
    conteo = documents.count()
    ticket = (totals["total"] / conteo) if conteo else zero
    serie = _por_mes(documents)
    condiciones = []
    for row in documents.values("condicion").annotate(total=Sum("total"), n=Count("id")).order_by("-total"):
        condiciones.append({"nombre": row["condicion"] or "Sin condición", "documentos": row["n"], "total": _money(row["total"])})
    cajas = []
    for row in documents.values("caja").annotate(total=Sum("total"), n=Count("id")).order_by("-total"):
        cajas.append({"nombre": row["caja"] or "Sin caja", "documentos": row["n"], "total": _money(row["total"])})
    clientes = []
    for row in documents.values("cliente").annotate(total=Sum("total"), n=Count("id")).order_by("-total")[:8]:
        clientes.append({"nombre": row["cliente"], "documentos": row["n"], "total": _money(row["total"])})
    vendedores = []
    ventas = VentaMensual.objects.all()
    if year:
        ventas = ventas.filter(anio=year)
    for seller in VendedorReporte.objects.all():
        amount = ventas.filter(vendedor=seller).aggregate(total=Coalesce(Sum("monto"), zero))["total"]
        if amount:
            vendedores.append({"nombre": seller.nombre, "total": _money(amount)})
    vendedores.sort(key=lambda item: Decimal(item["total"]), reverse=True)
    compras = []
    compra_qs = CompraMensual.objects.all()
    if year:
        compra_qs = compra_qs.filter(anio=year)
    for supplier in Proveedor.objects.all():
        amount = compra_qs.filter(proveedor=supplier).aggregate(total=Coalesce(Sum("monto"), zero))["total"]
        if amount:
            compras.append({"nombre": supplier.nombre, "total": _money(amount)})
    compras.sort(key=lambda item: Decimal(item["total"]), reverse=True)
    anulados = DocumentoVenta.objects.filter(estado__iexact="ANULADO")
    if year:
        anulados = anulados.filter(fecha__year=year)
    company = EmpresaFiscal.objects.order_by("id").first()
    ultima = documents.aggregate(ultima=Max("fecha"))["ultima"]
    return {
        "anio": year,
        "hasta": ultima.isoformat() if ultima else None,
        "anios": years,
        "razon_social": company.razon_social if company else "Depósito Olanchito",
        "ventas_netas": _money(totals["total"]),
        "exentas": _money(totals["exenta"]),
        "isv": _money(totals["isv"]),
        "descuentos": _money(totals["descuento"]),
        "documentos": conteo,
        "anulados": anulados.count(),
        "ticket": _money(ticket),
        "clientes": documents.values("cliente").distinct().count(),
        "variacion": _variacion(serie),
        "meses": serie,
        "condiciones": condiciones,
        "cajas": cajas,
        "top_clientes": clientes,
        "vendedores": vendedores,
        "compras": compras[:6],
    }
