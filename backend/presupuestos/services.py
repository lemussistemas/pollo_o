from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Max, Q, Sum
from django.db.models.functions import ExtractMonth

from bodega.models import EstadoProgramacionPago, ProgramacionPagoCxP
from facturacion.models import CondicionDocumento, EstadoFactura, Factura
from libros.models import (
    EstadoPartida,
    NaturalezaCuenta,
    PartidaLinea,
    TipoCuenta,
)

from .models import EstadoPresupuesto, PresupuestoAnual, PresupuestoLinea

MESES_NOMBRES = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}


def _q2(val) -> Decimal:
    return Decimal(val or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _calcular_variacion_porcentaje(presupuestado: Decimal, real: Decimal) -> Decimal:
    if presupuestado == Decimal("0.00"):
        return Decimal("0.00") if real == Decimal("0.00") else Decimal("100.00")
    pct = ((real - presupuestado) / presupuestado) * Decimal("100")
    return pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _evaluar_semaforo(tipo_cuenta: str, presupuestado: Decimal, real: Decimal, variacion_pct: Decimal) -> str:
    if tipo_cuenta in (TipoCuenta.GASTOS, TipoCuenta.COSTOS):
        if real <= (presupuestado * Decimal("0.90")):
            return "verde"
        if real <= presupuestado:
            return "amarillo"
        return "rojo"
    if tipo_cuenta == TipoCuenta.INGRESOS:
        if real >= presupuestado:
            return "verde"
        if real >= (presupuestado * Decimal("0.85")):
            return "amarillo"
        return "rojo"
    abs_pct = abs(variacion_pct)
    if abs_pct <= Decimal("10.00"):
        return "verde"
    if abs_pct <= Decimal("25.00"):
        return "amarillo"
    return "rojo"


def clonar_presupuesto(presupuesto_origen: PresupuestoAnual, usuario, nuevo_nombre: str = None) -> PresupuestoAnual:
    nombre_destino = (nuevo_nombre or presupuesto_origen.nombre).strip()
    with transaction.atomic():
        max_ver = (
            PresupuestoAnual.objects.filter(anio=presupuesto_origen.anio, nombre=nombre_destino)
            .aggregate(max_v=Max("version"))
            .get("max_v")
            or 0
        )
        clon = PresupuestoAnual.objects.create(
            anio=presupuesto_origen.anio,
            nombre=nombre_destino[:160],
            version=max_ver + 1,
            estado=EstadoPresupuesto.BORRADOR,
            notas=presupuesto_origen.notas,
            creado_por=usuario,
            version_origen=presupuesto_origen,
        )
        lineas_origen = list(presupuesto_origen.lineas.all())
        PresupuestoLinea.objects.bulk_create(
            [
                PresupuestoLinea(
                    presupuesto=clon,
                    cuenta_contable_id=l.cuenta_contable_id,
                    mes=l.mes,
                    monto_presupuestado=l.monto_presupuestado,
                    notas=l.notas,
                )
                for l in lineas_origen
            ]
        )
    return clon


def calcular_comparativo_real_vs_presupuestado(
    presupuesto: PresupuestoAnual,
    mes_desde: int = 1,
    mes_hasta: int = 12,
    tipo_cuenta: str = None,
) -> dict:
    lineas_qs = (
        PresupuestoLinea.objects.filter(
            presupuesto=presupuesto,
            mes__gte=mes_desde,
            mes__lte=mes_hasta,
        )
        .select_related("cuenta_contable")
        .order_by("cuenta_contable__codigo", "mes")
    )
    if tipo_cuenta:
        lineas_qs = lineas_qs.filter(cuenta_contable__tipo=tipo_cuenta)

    lineas = list(lineas_qs)
    cuentas_map = {}
    presup_por_cuenta_mes = {}

    for l in lineas:
        c = l.cuenta_contable
        if c.id not in cuentas_map:
            cuentas_map[c.id] = c
        presup_por_cuenta_mes[(c.id, l.mes)] = _q2(l.monto_presupuestado)

    partidas_qs = PartidaLinea.objects.filter(
        partida__estado=EstadoPartida.CONTABILIZADA,
        partida__fecha__year=presupuesto.anio,
        partida__fecha__month__gte=mes_desde,
        partida__fecha__month__lte=mes_hasta,
        cuenta_id__in=list(cuentas_map.keys()),
    )
    reales_agg = (
        partidas_qs.annotate(mes_num=ExtractMonth("partida__fecha"))
        .values("cuenta_id", "mes_num")
        .annotate(total_debe=Sum("debe"), total_haber=Sum("haber"))
    )

    real_por_cuenta_mes = {}
    for row in reales_agg:
        cid = row["cuenta_id"]
        mes_num = row["mes_num"]
        cuenta = cuentas_map[cid]
        debe = _q2(row["total_debe"])
        haber = _q2(row["total_haber"])
        if cuenta.naturaleza == NaturalezaCuenta.ACREEDORA:
            monto_real = _q2(haber - debe)
        else:
            monto_real = _q2(debe - haber)
        real_por_cuenta_mes[(cid, mes_num)] = monto_real

    por_cuenta = []
    totales_mes = {m: {"presupuestado": Decimal("0.00"), "real": Decimal("0.00")} for m in range(mes_desde, mes_hasta + 1)}
    total_presup = Decimal("0.00")
    total_real = Decimal("0.00")

    for cid, cuenta in sorted(cuentas_map.items(), key=lambda kv: kv[1].codigo):
        cuenta_presup = Decimal("0.00")
        cuenta_real = Decimal("0.00")
        meses_detalle = []

        for m in range(mes_desde, mes_hasta + 1):
            p_val = presup_por_cuenta_mes.get((cid, m), Decimal("0.00"))
            r_val = real_por_cuenta_mes.get((cid, m), Decimal("0.00"))
            cuenta_presup += p_val
            cuenta_real += r_val
            totales_mes[m]["presupuestado"] += p_val
            totales_mes[m]["real"] += r_val
            var_m = _q2(r_val - p_val)
            var_pct_m = _calcular_variacion_porcentaje(p_val, r_val)
            meses_detalle.append(
                {
                    "mes": m,
                    "mes_nombre": MESES_NOMBRES.get(m, str(m)),
                    "presupuestado": f"{p_val:.2f}",
                    "real": f"{r_val:.2f}",
                    "variacion_monto": f"{var_m:.2f}",
                    "variacion_porcentaje": f"{var_pct_m:.2f}",
                }
            )

        cuenta_presup = _q2(cuenta_presup)
        cuenta_real = _q2(cuenta_real)
        var_monto = _q2(cuenta_real - cuenta_presup)
        var_pct = _calcular_variacion_porcentaje(cuenta_presup, cuenta_real)
        semaforo = _evaluar_semaforo(cuenta.tipo, cuenta_presup, cuenta_real, var_pct)

        total_presup += cuenta_presup
        total_real += cuenta_real

        por_cuenta.append(
            {
                "cuenta_id": cuenta.id,
                "cuenta_codigo": cuenta.codigo,
                "cuenta_nombre": cuenta.nombre,
                "tipo": cuenta.tipo,
                "naturaleza": cuenta.naturaleza,
                "presupuestado": f"{cuenta_presup:.2f}",
                "real": f"{cuenta_real:.2f}",
                "variacion_monto": f"{var_monto:.2f}",
                "variacion_porcentaje": f"{var_pct:.2f}",
                "semaforo": semaforo,
                "meses": meses_detalle,
            }
        )

    por_mes = []
    for m in range(mes_desde, mes_hasta + 1):
        p_m = _q2(totales_mes[m]["presupuestado"])
        r_m = _q2(totales_mes[m]["real"])
        var_m = _q2(r_m - p_m)
        var_pct_m = _calcular_variacion_porcentaje(p_m, r_m)
        por_mes.append(
            {
                "mes": m,
                "mes_nombre": MESES_NOMBRES.get(m, str(m)),
                "presupuestado": f"{p_m:.2f}",
                "real": f"{r_m:.2f}",
                "variacion_monto": f"{var_m:.2f}",
                "variacion_porcentaje": f"{var_pct_m:.2f}",
            }
        )

    total_presup = _q2(total_presup)
    total_real = _q2(total_real)
    total_var_monto = _q2(total_real - total_presup)
    total_var_pct = _calcular_variacion_porcentaje(total_presup, total_real)
    ejecucion_pct = (
        ((total_real / total_presup) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if total_presup > Decimal("0.00")
        else Decimal("0.00")
    )

    return {
        "presupuesto": {
            "id": presupuesto.id,
            "anio": presupuesto.anio,
            "nombre": presupuesto.nombre,
            "version": presupuesto.version,
            "estado": presupuesto.estado,
        },
        "filtros": {
            "mes_desde": mes_desde,
            "mes_hasta": mes_hasta,
            "tipo_cuenta": tipo_cuenta or None,
        },
        "totales": {
            "presupuestado": f"{total_presup:.2f}",
            "real": f"{total_real:.2f}",
            "variacion_monto": f"{total_var_monto:.2f}",
            "variacion_porcentaje": f"{total_var_pct:.2f}",
            "ejecucion_porcentaje": f"{ejecucion_pct:.2f}",
        },
        "por_mes": por_mes,
        "por_cuenta": por_cuenta,
    }


def calcular_flujo_caja_proyectado(anio: int, mes: int, presupuesto_id: int = None) -> dict:
    primer_dia = date(anio, mes, 1)
    ultimo_dia = date(anio, mes, monthrange(anio, mes)[1])

    # 1. Entradas: Cuentas por Cobrar (Facturas crédito vigentes por vencer en el mes)
    facturas_qs = (
        Factura.objects.filter(
            estado=EstadoFactura.VIGENTE,
            condicion=CondicionDocumento.CREDITO,
        )
        .filter(
            Q(fecha_vencimiento__range=(primer_dia, ultimo_dia))
            | Q(fecha_vencimiento__isnull=True, fecha__range=(primer_dia, ultimo_dia))
        )
        .select_related("cliente")
        .prefetch_related("lineas", "notas", "pagos")
        .order_by("fecha_vencimiento", "fecha", "id")
    )

    cxc_detalle = []
    entradas_cxc_total = Decimal("0.00")
    for f in facturas_qs:
        total_bruto = f.total()
        base_total = total_bruto if total_bruto > Decimal("0.00") else _q2(f.total_documento)
        saldo = _q2(base_total - f.pagado())
        if saldo <= Decimal("0.00"):
            continue
        entradas_cxc_total += saldo
        cxc_detalle.append(
            {
                "factura_id": f.id,
                "codigo": f.codigo,
                "cliente_nombre": f.cliente.nombre if f.cliente_id else "",
                "fecha": f.fecha.isoformat(),
                "fecha_vencimiento": (f.fecha_vencimiento or f.fecha).isoformat(),
                "saldo_pendiente": f"{saldo:.2f}",
            }
        )

    # 2. Salidas: Programaciones de Pago CxP aprobadas o pendientes en el mes
    cxp_qs = (
        ProgramacionPagoCxP.objects.filter(
            estado__in=[
                EstadoProgramacionPago.PENDIENTE_APROBACION,
                EstadoProgramacionPago.APROBADO,
            ],
            fecha_programada__range=(primer_dia, ultimo_dia),
        )
        .order_by("fecha_programada", "id")
    )
    cxp_detalle = []
    salidas_cxp_total = Decimal("0.00")
    for p in cxp_qs:
        monto = _q2(p.monto_total)
        salidas_cxp_total += monto
        cxp_detalle.append(
            {
                "programacion_id": p.id,
                "codigo": p.codigo,
                "fecha_programada": p.fecha_programada.isoformat(),
                "estado": p.estado,
                "estado_label": p.get_estado_display(),
                "forma_pago": p.forma_pago,
                "monto_total": f"{monto:.2f}",
                "nota": p.nota,
            }
        )

    # 3. Salidas: Gastos y costos presupuestados del mes
    presupuesto_usado = None
    if presupuesto_id:
        presupuesto_usado = PresupuestoAnual.objects.filter(pk=presupuesto_id).first()
    if presupuesto_usado is None:
        presupuesto_usado = (
            PresupuestoAnual.objects.filter(anio=anio, estado=EstadoPresupuesto.APROBADO)
            .order_by("-version", "-id")
            .first()
        )
    if presupuesto_usado is None:
        presupuesto_usado = (
            PresupuestoAnual.objects.filter(anio=anio).order_by("-version", "-id").first()
        )

    gastos_detalle = []
    gastos_presupuestados_total = Decimal("0.00")
    if presupuesto_usado is not None:
        gastos_qs = (
            PresupuestoLinea.objects.filter(
                presupuesto=presupuesto_usado,
                mes=mes,
                cuenta_contable__tipo__in=[TipoCuenta.GASTOS, TipoCuenta.COSTOS],
            )
            .select_related("cuenta_contable")
            .order_by("cuenta_contable__codigo")
        )
        for g in gastos_qs:
            monto = _q2(g.monto_presupuestado)
            if monto <= Decimal("0.00"):
                continue
            gastos_presupuestados_total += monto
            gastos_detalle.append(
                {
                    "cuenta_id": g.cuenta_contable_id,
                    "cuenta_codigo": g.cuenta_contable.codigo,
                    "cuenta_nombre": g.cuenta_contable.nombre,
                    "tipo": g.cuenta_contable.tipo,
                    "monto_presupuestado": f"{monto:.2f}",
                }
            )

    entradas_cxc_total = _q2(entradas_cxc_total)
    salidas_cxp_total = _q2(salidas_cxp_total)
    gastos_presupuestados_total = _q2(gastos_presupuestados_total)
    flujo_neto = _q2(entradas_cxc_total - salidas_cxp_total - gastos_presupuestados_total)

    return {
        "anio": anio,
        "mes": mes,
        "mes_nombre": MESES_NOMBRES.get(mes, str(mes)),
        "presupuesto": (
            {
                "id": presupuesto_usado.id,
                "anio": presupuesto_usado.anio,
                "nombre": presupuesto_usado.nombre,
                "version": presupuesto_usado.version,
                "estado": presupuesto_usado.estado,
            }
            if presupuesto_usado
            else None
        ),
        "totales": {
            "entradas_cxc_total": f"{entradas_cxc_total:.2f}",
            "salidas_cxp_programadas_total": f"{salidas_cxp_total:.2f}",
            "gastos_presupuestados_total": f"{gastos_presupuestados_total:.2f}",
            "flujo_neto_proyectado": f"{flujo_neto:.2f}",
        },
        "cxc_detalle": cxc_detalle,
        "cxp_detalle": cxp_detalle,
        "gastos_detalle": gastos_detalle,
    }
