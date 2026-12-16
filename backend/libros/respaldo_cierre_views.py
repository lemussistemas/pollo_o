"""Endpoint de respaldo contable descargable en ZIP (Excel multi-hoja + JSON) para Cierre del Día."""

import io
import json
import zipfile
from decimal import Decimal

import openpyxl
from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from bodega.models import Compra, EstadoCompra, Existencia
from facturacion.models import EstadoFactura, Factura

from .cierre_diario_views import (
    _construir_bloque_finanzas,
    _construir_bloque_flota,
    _construir_bloque_inventario,
    _parse_fecha,
    _user_label,
)
from .models import (
    CierreDiario,
    CuentaContable,
    EstadoPartida,
    InstantaneaAperturaDiaria,
    NaturalezaCuenta,
    PartidaContable,
    PartidaLinea,
    TipoCuenta,
)
from .motor_contable import ZERO, _d2


def _es_gerencia_o_admin(user) -> bool:
    role_code = getattr(getattr(user, "role", None), "code", "")
    return bool(user.is_superuser or role_code in ("admin", "gerencia"))


def _saldos_por_cuenta(desde=None, hasta=None) -> dict:
    qs = PartidaLinea.objects.filter(partida__estado=EstadoPartida.CONTABILIZADA)
    if desde:
        qs = qs.filter(partida__fecha__gte=desde)
    if hasta:
        qs = qs.filter(partida__fecha__lte=hasta)
    agg = qs.values("cuenta_id").annotate(d=Sum("debe"), h=Sum("haber"))
    return {row["cuenta_id"]: (_d2(row["d"]), _d2(row["h"])) for row in agg}


def _num(val) -> float:
    return float(_d2(val))


def _str_money(val) -> str:
    return f"{_d2(val):.2f}"


def _write_sheet(wb: openpyxl.Workbook, title: str, headers: list[str], rows: list[list], money_cols: set[int] | None = None, first: bool = False):
    ws = wb.active if first else wb.create_sheet(title=title[:31])
    if first:
        ws.title = title[:31]

    header_fill = PatternFill(start_color="1F3A52", end_color="1F3A52", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    money_cols = money_cols or set()

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_data in rows:
        ws.append(row_data)

    for row_idx in range(2, len(rows) + 2):
        for col_idx in money_cols:
            cell = ws.cell(row=row_idx, column=col_idx + 1)
            if isinstance(cell.value, (int, float, Decimal)):
                cell.number_format = "#,##0.00"

    for col_idx in range(1, len(headers) + 1):
        col_letter = get_column_letter(col_idx)
        max_len = max(
            (len(str(ws.cell(row=r, column=col_idx).value or "")) for r in range(1, min(len(rows) + 2, 200))),
            default=10,
        )
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 42)

    ws.freeze_panes = "A2"
    return ws


class RespaldoContableZipView(APIView):
    """Genera un respaldo contable completo en memoria (.ZIP con Excel multi-hoja + JSON)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _es_gerencia_o_admin(request.user):
            raise PermissionDenied("Solo Gerencia o Administración pueden descargar el respaldo contable.")

        dia = _parse_fecha(request.query_params.get("fecha"))
        inicio_mes = dia.replace(day=1)
        fecha_iso = dia.isoformat()

        # 1. Resumen del Cierre del Día
        cierre_obj = CierreDiario.objects.filter(fecha=dia).first()
        snapshot = InstantaneaAperturaDiaria.objects.filter(fecha=dia).first()
        inv_bloque = _construir_bloque_inventario(dia, snapshot)
        fin_bloque = _construir_bloque_finanzas(dia)
        flo_bloque = _construir_bloque_flota(dia)

        resumen_cierre = {
            "fecha": fecha_iso,
            "estado_cierre": cierre_obj.get_estado_display() if cierre_obj else "Pendiente / Sin cerrar",
            "inventario_global": inv_bloque["global"],
            "inventario_por_ubicacion": inv_bloque["por_ubicacion"],
            "finanzas_cajas": fin_bloque,
            "flota_rutas": flo_bloque,
        }

        # 2. Ventas y Facturas del período (inicio de mes hasta fecha de corte)
        facturas_qs = (
            Factura.objects.filter(fecha__gte=inicio_mes, fecha__lte=dia)
            .select_related("cliente", "punto")
            .order_by("fecha", "id")
        )
        ventas_data = []
        ventas_rows = []
        for f in facturas_qs:
            correlativo = f"{f.serie}-{f.numero}" if f.serie and f.numero else f.codigo
            item = {
                "id": f.id,
                "fecha": f.fecha.isoformat(),
                "codigo": f.codigo,
                "correlativo_cai": correlativo,
                "cliente": f.cliente.nombre,
                "rtn": f.rtn or f.cliente.rtn or "",
                "punto_venta": f.punto.name,
                "condicion": f.get_condicion_display(),
                "estado": f.estado,
                "exenta": _str_money(f.exenta),
                "gravada_15": _str_money(f.gravada_15),
                "isv_15": _str_money(f.isv_15),
                "gravada_18": _str_money(f.gravada_18),
                "isv_18": _str_money(f.isv_18),
                "descuento": _str_money(f.descuento),
                "total": _str_money(f.total_documento),
            }
            ventas_data.append(item)
            ventas_rows.append(
                [
                    item["fecha"],
                    item["codigo"],
                    item["correlativo_cai"],
                    item["cliente"],
                    item["rtn"],
                    item["punto_venta"],
                    item["condicion"],
                    item["estado"],
                    _num(f.exenta),
                    _num(f.gravada_15),
                    _num(f.isv_15),
                    _num(f.gravada_18),
                    _num(f.isv_18),
                    _num(f.descuento),
                    _num(f.total_documento),
                ]
            )

        # 3. Compras del período
        compras_qs = (
            Compra.objects.filter(fecha__gte=inicio_mes, fecha__lte=dia)
            .select_related("proveedor", "ubicacion_destino")
            .prefetch_related("pagos", "devoluciones")
            .order_by("fecha", "id")
        )
        compras_data = []
        compras_rows = []
        for c in compras_qs:
            saldo_c = c.saldo_pendiente()
            item = {
                "id": c.id,
                "fecha": c.fecha.isoformat(),
                "codigo": c.codigo,
                "numero_factura": c.numero_factura,
                "proveedor": c.proveedor.nombre,
                "ubicacion": c.ubicacion_destino.nombre,
                "condicion_pago": c.get_condicion_pago_display(),
                "estado": c.get_estado_display(),
                "subtotal": _str_money(c.subtotal),
                "impuesto": _str_money(c.impuesto),
                "monto_retencion": _str_money(c.monto_retencion),
                "total": _str_money(c.total),
                "saldo_pendiente": _str_money(saldo_c),
            }
            compras_data.append(item)
            compras_rows.append(
                [
                    item["fecha"],
                    item["codigo"],
                    item["numero_factura"],
                    item["proveedor"],
                    item["ubicacion"],
                    item["condicion_pago"],
                    item["estado"],
                    _num(c.subtotal),
                    _num(c.impuesto),
                    _num(c.monto_retencion),
                    _num(c.total),
                    _num(saldo_c),
                ]
            )

        # 4. Inventario / Existencias actuales
        existencias_qs = Existencia.objects.select_related("ubicacion", "producto").order_by(
            "ubicacion__nombre", "producto__nombre"
        )
        inv_data = []
        inv_rows = []
        for ex in existencias_qs:
            qty = ex.cantidad or Decimal("0.000")
            costo = ex.costo_unitario or ex.producto.costo_ultimo or Decimal("0.00")
            valor = (qty * costo).quantize(Decimal("0.01"))
            item = {
                "ubicacion": ex.ubicacion.nombre if ex.ubicacion_id else "Sin ubicación",
                "producto_codigo": ex.producto.codigo,
                "producto_nombre": ex.producto.nombre,
                "unidad": ex.producto.unidad,
                "lote": ex.lote,
                "fecha_vencimiento": ex.fecha_vencimiento.isoformat() if ex.fecha_vencimiento else "",
                "cantidad": f"{qty:.3f}",
                "costo_unitario": f"{costo:.4f}",
                "valor_total": f"{valor:.2f}",
            }
            inv_data.append(item)
            inv_rows.append(
                [
                    item["ubicacion"],
                    item["producto_codigo"],
                    item["producto_nombre"],
                    item["unidad"],
                    item["lote"],
                    item["fecha_vencimiento"],
                    float(qty),
                    float(costo),
                    float(valor),
                ]
            )

        # 5. Cuentas por Cobrar pendientes
        cxc_qs = (
            Factura.objects.filter(estado=EstadoFactura.VIGENTE)
            .select_related("cliente", "punto")
            .prefetch_related("lineas", "pagos", "notas")
            .order_by("fecha_vencimiento", "fecha", "id")
        )
        cxc_data = []
        cxc_rows = []
        for f in cxc_qs:
            saldo = f.saldo()
            if saldo <= 0:
                continue
            item = {
                "factura_id": f.id,
                "codigo": f.codigo,
                "fecha": f.fecha.isoformat(),
                "fecha_vencimiento": f.fecha_vencimiento.isoformat() if f.fecha_vencimiento else "",
                "cliente": f.cliente.nombre,
                "punto": f.punto.name,
                "total": _str_money(f.total()),
                "pagado": _str_money(f.pagado()),
                "saldo": _str_money(saldo),
            }
            cxc_data.append(item)
            cxc_rows.append(
                [
                    item["codigo"],
                    item["fecha"],
                    item["fecha_vencimiento"],
                    item["cliente"],
                    item["punto"],
                    _num(f.total()),
                    _num(f.pagado()),
                    _num(saldo),
                ]
            )

        # 6. Cuentas por Pagar pendientes
        cxp_qs = (
            Compra.objects.exclude(estado=EstadoCompra.ANULADA)
            .select_related("proveedor")
            .prefetch_related("pagos", "devoluciones")
            .order_by("fecha_vencimiento", "fecha", "id")
        )
        cxp_data = []
        cxp_rows = []
        for c in cxp_qs:
            saldo = c.saldo_pendiente()
            if saldo <= 0:
                continue
            item = {
                "compra_id": c.id,
                "codigo": c.codigo,
                "numero_factura": c.numero_factura,
                "fecha": c.fecha.isoformat(),
                "fecha_vencimiento": c.fecha_vencimiento.isoformat() if c.fecha_vencimiento else "",
                "proveedor": c.proveedor.nombre,
                "neto_a_pagar": _str_money(c.neto_a_pagar()),
                "pagado": _str_money(c.pagado()),
                "saldo_pendiente": _str_money(saldo),
            }
            cxp_data.append(item)
            cxp_rows.append(
                [
                    item["codigo"],
                    item["numero_factura"],
                    item["fecha"],
                    item["fecha_vencimiento"],
                    item["proveedor"],
                    _num(c.neto_a_pagar()),
                    _num(c.pagado()),
                    _num(saldo),
                ]
            )

        # 7. Libro Diario (partidas del período)
        partidas_qs = (
            PartidaContable.objects.filter(fecha__gte=inicio_mes, fecha__lte=dia)
            .prefetch_related("lineas__cuenta")
            .order_by("fecha", "id")
        )
        diario_data = []
        diario_rows = []
        for p in partidas_qs:
            p_lineas = []
            for l in p.lineas.all():
                p_lineas.append(
                    {
                        "cuenta_codigo": l.cuenta.codigo,
                        "cuenta_nombre": l.cuenta.nombre,
                        "descripcion": l.descripcion,
                        "debe": _str_money(l.debe),
                        "haber": _str_money(l.haber),
                    }
                )
                diario_rows.append(
                    [
                        p.fecha.isoformat(),
                        p.numero,
                        p.get_tipo_display(),
                        p.get_estado_display(),
                        p.concepto,
                        p.referencia,
                        l.cuenta.codigo,
                        l.cuenta.nombre,
                        l.descripcion,
                        _num(l.debe),
                        _num(l.haber),
                    ]
                )
            diario_data.append(
                {
                    "id": p.id,
                    "numero": p.numero,
                    "fecha": p.fecha.isoformat(),
                    "tipo": p.tipo,
                    "estado": p.estado,
                    "concepto": p.concepto,
                    "referencia": p.referencia,
                    "total_debe": _str_money(p.total_debe),
                    "total_haber": _str_money(p.total_haber),
                    "lineas": p_lineas,
                }
            )

        # 8. Balanza de Comprobación
        cuentas_mov = list(CuentaContable.objects.filter(es_movimiento=True).order_by("codigo"))
        lineas_base = PartidaLinea.objects.filter(partida__estado=EstadoPartida.CONTABILIZADA)
        ini_map = {
            row["cuenta_id"]: (_d2(row["d"]), _d2(row["h"]))
            for row in lineas_base.filter(partida__fecha__lt=inicio_mes)
            .values("cuenta_id")
            .annotate(d=Sum("debe"), h=Sum("haber"))
        }
        per_map = {
            row["cuenta_id"]: (_d2(row["d"]), _d2(row["h"]))
            for row in lineas_base.filter(partida__fecha__gte=inicio_mes, partida__fecha__lte=dia)
            .values("cuenta_id")
            .annotate(d=Sum("debe"), h=Sum("haber"))
        }

        balanza_data = []
        balanza_rows = []
        tot_ini_d = tot_ini_a = tot_mov_d = tot_mov_a = tot_fin_d = tot_fin_a = ZERO
        for c in cuentas_mov:
            ini_d_raw, ini_a_raw = ini_map.get(c.id, (ZERO, ZERO))
            mov_d, mov_a = per_map.get(c.id, (ZERO, ZERO))
            if ini_d_raw == ZERO and ini_a_raw == ZERO and mov_d == ZERO and mov_a == ZERO:
                continue
            neto_ini = ini_d_raw - ini_a_raw
            ini_deudor = neto_ini if neto_ini > ZERO else ZERO
            ini_acreedor = -neto_ini if neto_ini < ZERO else ZERO
            neto_fin = neto_ini + mov_d - mov_a
            fin_deudor = neto_fin if neto_fin > ZERO else ZERO
            fin_acreedor = -neto_fin if neto_fin < ZERO else ZERO

            tot_ini_d += ini_deudor
            tot_ini_a += ini_acreedor
            tot_mov_d += mov_d
            tot_mov_a += mov_a
            tot_fin_d += fin_deudor
            tot_fin_a += fin_acreedor

            row_dict = {
                "codigo": c.codigo,
                "nombre": c.nombre,
                "tipo": c.tipo,
                "saldo_inicial_deudor": _str_money(ini_deudor),
                "saldo_inicial_acreedor": _str_money(ini_acreedor),
                "mov_debe": _str_money(mov_d),
                "mov_haber": _str_money(mov_a),
                "saldo_final_deudor": _str_money(fin_deudor),
                "saldo_final_acreedor": _str_money(fin_acreedor),
            }
            balanza_data.append(row_dict)
            balanza_rows.append(
                [
                    c.codigo,
                    c.nombre,
                    c.tipo,
                    _num(ini_deudor),
                    _num(ini_acreedor),
                    _num(mov_d),
                    _num(mov_a),
                    _num(fin_deudor),
                    _num(fin_acreedor),
                ]
            )

        balanza_rows.append(
            [
                "TOTALES",
                "",
                "",
                _num(tot_ini_d),
                _num(tot_ini_a),
                _num(tot_mov_d),
                _num(tot_mov_a),
                _num(tot_fin_d),
                _num(tot_fin_a),
            ]
        )

        # 9. Estado de Resultados (del período)
        saldos_er = _saldos_por_cuenta(desde=inicio_mes, hasta=dia)
        er_ingresos, er_costos, er_gastos = [], [], []
        tot_ingresos = tot_costos = tot_gastos = ZERO
        for c in cuentas_mov:
            if c.tipo not in (TipoCuenta.INGRESOS, TipoCuenta.COSTOS, TipoCuenta.GASTOS):
                continue
            d, h = saldos_er.get(c.id, (ZERO, ZERO))
            if d == ZERO and h == ZERO:
                continue
            if c.tipo == TipoCuenta.INGRESOS:
                monto = (h - d) if c.naturaleza == NaturalezaCuenta.ACREEDORA else -(d - h)
                tot_ingresos += monto
                er_ingresos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _str_money(monto)})
            elif c.tipo == TipoCuenta.COSTOS:
                monto = d - h
                tot_costos += monto
                er_costos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _str_money(monto)})
            else:
                monto = d - h
                tot_gastos += monto
                er_gastos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _str_money(monto)})

        utilidad_bruta = tot_ingresos - tot_costos
        utilidad_neta = utilidad_bruta - tot_gastos
        estado_resultados = {
            "desde": inicio_mes.isoformat(),
            "hasta": fecha_iso,
            "ingresos": er_ingresos,
            "costos": er_costos,
            "gastos": er_gastos,
            "total_ingresos": _str_money(tot_ingresos),
            "total_costos": _str_money(tot_costos),
            "utilidad_bruta": _str_money(utilidad_bruta),
            "total_gastos": _str_money(tot_gastos),
            "utilidad_neta": _str_money(utilidad_neta),
        }
        er_rows = []
        for item in er_ingresos:
            er_rows.append(["Ingresos", item["codigo"], item["nombre"], float(item["monto"])])
        er_rows.append(["TOTAL INGRESOS", "", "", _num(tot_ingresos)])
        for item in er_costos:
            er_rows.append(["Costos", item["codigo"], item["nombre"], float(item["monto"])])
        er_rows.append(["TOTAL COSTOS", "", "", _num(tot_costos)])
        er_rows.append(["UTILIDAD BRUTA", "", "", _num(utilidad_bruta)])
        for item in er_gastos:
            er_rows.append(["Gastos", item["codigo"], item["nombre"], float(item["monto"])])
        er_rows.append(["TOTAL GASTOS", "", "", _num(tot_gastos)])
        er_rows.append(["UTILIDAD NETA", "", "", _num(utilidad_neta)])

        # 10. Balance General (acumulado a la fecha de corte)
        saldos_bg = _saldos_por_cuenta(hasta=dia)
        bg_activos, bg_pasivos, bg_patrimonio = [], [], []
        tot_activos = tot_pasivos = tot_patrimonio = resultado_periodo = ZERO
        for c in cuentas_mov:
            d, h = saldos_bg.get(c.id, (ZERO, ZERO))
            if d == ZERO and h == ZERO:
                continue
            if c.tipo == TipoCuenta.ACTIVO:
                monto = d - h
                tot_activos += monto
                bg_activos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _str_money(monto)})
            elif c.tipo == TipoCuenta.PASIVO:
                monto = h - d
                tot_pasivos += monto
                bg_pasivos.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _str_money(monto)})
            elif c.tipo == TipoCuenta.PATRIMONIO:
                monto = h - d
                tot_patrimonio += monto
                bg_patrimonio.append({"codigo": c.codigo, "nombre": c.nombre, "monto": _str_money(monto)})
            elif c.tipo == TipoCuenta.INGRESOS:
                resultado_periodo += h - d
            elif c.tipo in (TipoCuenta.COSTOS, TipoCuenta.GASTOS):
                resultado_periodo -= d - h

        if resultado_periodo != ZERO:
            bg_patrimonio.append(
                {
                    "codigo": "3999.99",
                    "nombre": "Resultado del Período (Utilidad / Pérdida)",
                    "monto": _str_money(resultado_periodo),
                }
            )
            tot_patrimonio += resultado_periodo

        pasivo_mas_patrimonio = tot_pasivos + tot_patrimonio
        balance_general = {
            "fecha_corte": fecha_iso,
            "activos": bg_activos,
            "pasivos": bg_pasivos,
            "patrimonio": bg_patrimonio,
            "total_activos": _str_money(tot_activos),
            "total_pasivos": _str_money(tot_pasivos),
            "total_patrimonio": _str_money(tot_patrimonio),
            "total_pasivo_patrimonio": _str_money(pasivo_mas_patrimonio),
            "cuadra": tot_activos == pasivo_mas_patrimonio,
        }
        bg_rows = []
        for item in bg_activos:
            bg_rows.append(["Activo", item["codigo"], item["nombre"], float(item["monto"])])
        bg_rows.append(["TOTAL ACTIVOS", "", "", _num(tot_activos)])
        for item in bg_pasivos:
            bg_rows.append(["Pasivo", item["codigo"], item["nombre"], float(item["monto"])])
        bg_rows.append(["TOTAL PASIVOS", "", "", _num(tot_pasivos)])
        for item in bg_patrimonio:
            bg_rows.append(["Patrimonio", item["codigo"], item["nombre"], float(item["monto"])])
        bg_rows.append(["TOTAL PATRIMONIO", "", "", _num(tot_patrimonio)])
        bg_rows.append(["TOTAL PASIVO + PATRIMONIO", "", "", _num(pasivo_mas_patrimonio)])

        # Construir Excel multi-hoja en memoria
        wb = openpyxl.Workbook()
        resumen_rows = [
            ["Empresa", "Depósito Olanchito"],
            ["Fecha de corte", fecha_iso],
            ["Estado de Cierre Diario", resumen_cierre["estado_cierre"]],
            ["Inventario Inicio del Día", float(inv_bloque["global"]["inicio_dia"])],
            ["Inventario Entradas / Compras", float(inv_bloque["global"]["entradas_compras"])],
            ["Inventario Ventas", float(inv_bloque["global"]["ventas"])],
            ["Inventario Mermas", float(inv_bloque["global"]["mermas"])],
            ["Inventario Cierre del Día", float(inv_bloque["global"]["cierre_dia"])],
            ["Facturas del Período", len(ventas_data)],
            ["Compras del Período", len(compras_data)],
            ["CxC Pendientes (cantidad)", len(cxc_data)],
            ["CxP Pendientes (cantidad)", len(cxp_data)],
            ["Utilidad Neta del Período", _num(utilidad_neta)],
        ]
        _write_sheet(wb, "Resumen del Cierre", ["Concepto", "Valor"], resumen_rows, money_cols={1}, first=True)
        _write_sheet(
            wb,
            "Ventas y Facturas",
            [
                "Fecha",
                "Código",
                "Correlativo CAI",
                "Cliente",
                "RTN",
                "Punto de Venta",
                "Condición",
                "Estado",
                "Exenta",
                "Gravada 15%",
                "ISV 15%",
                "Gravada 18%",
                "ISV 18%",
                "Descuento",
                "Total",
            ],
            ventas_rows,
            money_cols={8, 9, 10, 11, 12, 13, 14},
        )
        _write_sheet(
            wb,
            "Compras",
            [
                "Fecha",
                "Código",
                "N° Factura",
                "Proveedor",
                "Ubicación",
                "Condición",
                "Estado",
                "Subtotal",
                "ISV",
                "Retención",
                "Total",
                "Saldo Pendiente",
            ],
            compras_rows,
            money_cols={7, 8, 9, 10, 11},
        )
        _write_sheet(
            wb,
            "Inventario Actual",
            ["Ubicación", "Código", "Producto", "Unidad", "Lote", "Vencimiento", "Cantidad", "Costo Unitario", "Valor Total"],
            inv_rows,
            money_cols={6, 7, 8},
        )
        _write_sheet(
            wb,
            "CxC Pendientes",
            ["Factura", "Fecha", "Vencimiento", "Cliente", "Punto", "Total", "Pagado", "Saldo"],
            cxc_rows,
            money_cols={5, 6, 7},
        )
        _write_sheet(
            wb,
            "CxP Pendientes",
            ["Código", "N° Factura", "Fecha", "Vencimiento", "Proveedor", "Neto a Pagar", "Pagado", "Saldo Pendiente"],
            cxp_rows,
            money_cols={5, 6, 7},
        )
        _write_sheet(
            wb,
            "Libro Diario",
            ["Fecha", "N° Partida", "Tipo", "Estado", "Concepto", "Referencia", "Cuenta Código", "Cuenta Nombre", "Descripción", "Debe", "Haber"],
            diario_rows,
            money_cols={9, 10},
        )
        _write_sheet(
            wb,
            "Balanza Comprobacion",
            ["Código", "Cuenta", "Tipo", "Ini. Deudor", "Ini. Acreedor", "Mov. Debe", "Mov. Haber", "Fin. Deudor", "Fin. Acreedor"],
            balanza_rows,
            money_cols={3, 4, 5, 6, 7, 8},
        )
        _write_sheet(
            wb,
            "Estado de Resultados",
            ["Sección", "Código", "Cuenta", "Monto (L)"],
            er_rows,
            money_cols={3},
        )
        _write_sheet(
            wb,
            "Balance General",
            ["Clasificación", "Código", "Cuenta", "Monto (L)"],
            bg_rows,
            money_cols={3},
        )

        xlsx_buf = io.BytesIO()
        wb.save(xlsx_buf)
        xlsx_bytes = xlsx_buf.getvalue()

        json_payload = {
            "meta": {
                "empresa": "Depósito Olanchito",
                "fecha_corte": fecha_iso,
                "periodo_inicio": inicio_mes.isoformat(),
                "generado_en": timezone.now().isoformat(),
                "generado_por": _user_label(request.user),
            },
            "resumen_cierre": resumen_cierre,
            "ventas": ventas_data,
            "compras": compras_data,
            "inventario": inv_data,
            "cxc_pendientes": cxc_data,
            "cxp_pendientes": cxp_data,
            "libro_diario": diario_data,
            "balanza_comprobacion": {
                "filas": balanza_data,
                "totales": {
                    "saldo_inicial_deudor": _str_money(tot_ini_d),
                    "saldo_inicial_acreedor": _str_money(tot_ini_a),
                    "mov_debe": _str_money(tot_mov_d),
                    "mov_haber": _str_money(tot_mov_a),
                    "saldo_final_deudor": _str_money(tot_fin_d),
                    "saldo_final_acreedor": _str_money(tot_fin_a),
                },
            },
            "estado_resultados": estado_resultados,
            "balance_general": balance_general,
        }
        json_bytes = json.dumps(json_payload, ensure_ascii=False, indent=2).encode("utf-8")

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"contabilidad_deposito_olanchito_{fecha_iso}.xlsx", xlsx_bytes)
            zf.writestr("respaldo_datos.json", json_bytes)

        response = HttpResponse(zip_buf.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="respaldo_deposito_olanchito_{fecha_iso}.zip"'
        return response
