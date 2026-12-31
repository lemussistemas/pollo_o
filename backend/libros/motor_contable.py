from decimal import Decimal, ROUND_HALF_UP

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .accounting import PeriodoCerradoError, registrar_trazabilidad, verificar_periodo_abierto
from .models import (
    CuentaContable,
    EstadoPartida,
    NaturalezaCuenta,
    PartidaContable,
    PartidaLinea,
    ReglaContable,
    TipoCuenta,
    TipoPartida,
)

ZERO = Decimal("0.00")


def _d2(val) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# Catálogo estándar comercial de Honduras (jerárquico)
# (codigo, nombre, tipo, naturaleza, es_movimiento, padre_codigo, nivel)
CATALOGO_BASE_HONDURAS = [
    ("1", "ACTIVO", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, None, 1),
    ("11", "Activo Corriente", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "1", 2),
    ("1101", "Caja y Efectivo", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "11", 3),
    ("1101.01", "Caja General", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1101", 4),
    ("1101.02", "Cajas Puntos de Venta", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1101", 4),
    ("1101.03", "Caja Chica (Fondo Fijo)", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1101", 4),
    ("1102", "Bancos", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "11", 3),
    ("1102.01", "Banco Atlántida", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1102", 4),
    ("1102.02", "Banco de Occidente", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1102", 4),
    ("1102.03", "Banco Cuscatlán", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1102", 4),
    ("1102.04", "Banco Davivienda", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1102", 4),
    ("1102.05", "Banco BAC", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1102", 4),
    ("1102.06", "Otros Bancos", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1102", 4),
    ("1103", "Cuentas por Cobrar", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "11", 3),
    ("1103.01", "Cuentas por Cobrar Clientes", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1103", 4),
    ("1103.02", "Préstamos y Anticipos a Empleados", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1103", 4),
    ("1104", "Inventarios", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "11", 3),
    ("1104.01", "Inventario de Mercadería", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1104", 4),
    ("1105", "Impuestos por Acreditar", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "11", 3),
    ("1105.01", "ISV Crédito Fiscal", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1105", 4),
    ("12", "Activo No Corriente", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "1", 2),
    ("1201", "Propiedad, Planta y Equipo", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, False, "12", 3),
    ("1201.01", "Mobiliario y Equipo de Oficina", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1201", 4),
    ("1201.02", "Equipo de Cómputo", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1201", 4),
    ("1201.03", "Vehículos y Flota de Reparto", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1201", 4),
    ("1201.04", "Maquinaria y Equipo de Refrigeración", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1201", 4),
    ("1201.05", "Edificios e Instalaciones", TipoCuenta.ACTIVO, NaturalezaCuenta.DEUDORA, True, "1201", 4),
    ("1202", "Depreciación Acumulada", TipoCuenta.ACTIVO, NaturalezaCuenta.ACREEDORA, False, "12", 3),
    ("1202.01", "Depreciación Acumulada Mobiliario y Equipo", TipoCuenta.ACTIVO, NaturalezaCuenta.ACREEDORA, True, "1202", 4),
    ("1202.02", "Depreciación Acumulada Equipo de Cómputo", TipoCuenta.ACTIVO, NaturalezaCuenta.ACREEDORA, True, "1202", 4),
    ("1202.03", "Depreciación Acumulada Vehículos", TipoCuenta.ACTIVO, NaturalezaCuenta.ACREEDORA, True, "1202", 4),
    ("1202.04", "Depreciación Acumulada Maquinaria y Refrigeración", TipoCuenta.ACTIVO, NaturalezaCuenta.ACREEDORA, True, "1202", 4),
    ("1202.05", "Depreciación Acumulada Edificios e Instalaciones", TipoCuenta.ACTIVO, NaturalezaCuenta.ACREEDORA, True, "1202", 4),
    ("2", "PASIVO", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, False, None, 1),
    ("21", "Pasivo Corriente", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, False, "2", 2),
    ("2101", "Cuentas por Pagar", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, False, "21", 3),
    ("2101.01", "Proveedores CxP", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2101", 4),
    ("2102", "Impuestos por Pagar", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, False, "21", 3),
    ("2102.01", "ISV Débito Fiscal por Pagar", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2102", 4),
    ("2102.02", "Retenciones ISR por Pagar (SAR)", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2102", 4),
    ("2102.03", "Retenciones ISV por Pagar (SAR)", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2102", 4),
    ("2103", "Obligaciones Laborales por Pagar", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, False, "21", 3),
    ("2103.01", "Sueldos y Salarios por Pagar", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2103", 4),
    ("2103.02", "IHSS por Pagar (Laboral y Patronal)", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2103", 4),
    ("2103.03", "RAP por Pagar (Laboral y Patronal)", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2103", 4),
    ("2103.04", "INFOP por Pagar", TipoCuenta.PASIVO, NaturalezaCuenta.ACREEDORA, True, "2103", 4),
    ("3", "PATRIMONIO", TipoCuenta.PATRIMONIO, NaturalezaCuenta.ACREEDORA, False, None, 1),
    ("31", "Capital y Resultados", TipoCuenta.PATRIMONIO, NaturalezaCuenta.ACREEDORA, False, "3", 2),
    ("3101.01", "Capital Social", TipoCuenta.PATRIMONIO, NaturalezaCuenta.ACREEDORA, True, "31", 3),
    ("3102.01", "Resultados Acumulados", TipoCuenta.PATRIMONIO, NaturalezaCuenta.ACREEDORA, True, "31", 3),
    ("4", "INGRESOS", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, False, None, 1),
    ("41", "Ingresos Operativos", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, False, "4", 2),
    ("4101", "Ventas de Mercadería", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, False, "41", 3),
    ("4101.01", "Ventas Gravadas 15%", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, True, "4101", 4),
    ("4101.02", "Ventas Gravadas 18%", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, True, "4101", 4),
    ("4101.03", "Ventas Exentas", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, True, "4101", 4),
    ("4102", "Devoluciones y Rebajas sobre Ventas", TipoCuenta.INGRESOS, NaturalezaCuenta.DEUDORA, False, "41", 3),
    ("4102.01", "Devoluciones/Compensaciones sobre Ventas", TipoCuenta.INGRESOS, NaturalezaCuenta.DEUDORA, True, "4102", 4),
    ("42", "Otros Ingresos", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, False, "4", 2),
    ("4201.01", "Sobrantes y Ajustes de Inventario", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, True, "42", 3),
    ("4202.01", "Ganancia en Venta de Activos Fijos", TipoCuenta.INGRESOS, NaturalezaCuenta.ACREEDORA, True, "42", 3),
    ("5", "COSTOS", TipoCuenta.COSTOS, NaturalezaCuenta.DEUDORA, False, None, 1),
    ("51", "Costo de Ventas", TipoCuenta.COSTOS, NaturalezaCuenta.DEUDORA, False, "5", 2),
    ("5101.01", "Costo de Ventas", TipoCuenta.COSTOS, NaturalezaCuenta.DEUDORA, True, "51", 3),
    ("6", "GASTOS", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, False, None, 1),
    ("61", "Gastos Operativos", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, False, "6", 2),
    ("6101.01", "Mermas y Faltantes", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.01", "Gastos Generales y Depreciaciones", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.02", "Combustibles y Lubricantes", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.03", "Papelería y Útiles de Oficina", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.04", "Limpieza y Aseo", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.05", "Viáticos y Alimentación", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.06", "Mantenimiento y Reparaciones", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6102.07", "Servicios Básicos", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "61", 3),
    ("6103", "Gastos de Personal y Planilla", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, False, "61", 3),
    ("6103.01", "Sueldos y Salarios", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6103", 4),
    ("6103.02", "Horas Extra", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6103", 4),
    ("6103.03", "Bonificaciones y Comisiones", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6103", 4),
    ("6103.04", "Aportes Patronales (IHSS, RAP, INFOP)", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6103", 4),
    ("6103.05", "Aguinaldo y Décimo Cuarto Mes", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6103", 4),
    ("6104", "Depreciación y Baja de Activos Fijos", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, False, "61", 3),
    ("6104.01", "Gasto por Depreciación de Activos Fijos", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6104", 4),
    ("6104.02", "Pérdida en Baja/Venta de Activos Fijos", TipoCuenta.GASTOS, NaturalezaCuenta.DEUDORA, True, "6104", 4),
]


# (clave, nombre, categoria, descripcion, codigo_debe, codigo_haber)
REGLAS_BASE = [
    # Ventas
    ("VENTA_CONTADO_EFECTIVO", "Venta contado en efectivo", "ventas", "Ingreso a Caja PDV por ventas en efectivo", "1101.02", "4101.01"),
    ("VENTA_BANCO_ATLANTIDA", "Venta voucher/transferencia Banco Atlántida", "ventas", "Cobro bancario en Banco Atlántida", "1102.01", "4101.01"),
    ("VENTA_BANCO_OCCIDENTE", "Venta voucher/transferencia Banco de Occidente", "ventas", "Cobro bancario en Banco de Occidente", "1102.02", "4101.01"),
    ("VENTA_BANCO_CUSCATLAN", "Venta voucher/transferencia Banco Cuscatlán", "ventas", "Cobro bancario en Banco Cuscatlán", "1102.03", "4101.01"),
    ("VENTA_BANCO_DAVIVIENDA", "Venta voucher/transferencia Banco Davivienda", "ventas", "Cobro bancario en Banco Davivienda", "1102.04", "4101.01"),
    ("VENTA_BANCO_BAC", "Venta voucher/transferencia Banco BAC", "ventas", "Cobro bancario en Banco BAC", "1102.05", "4101.01"),
    ("VENTA_BANCO_OTROS", "Venta voucher/transferencia Otros Bancos", "ventas", "Cobro bancario en otros bancos", "1102.06", "4101.01"),
    ("VENTA_CREDITO_CXC", "Venta al crédito (CxC Clientes)", "ventas", "Cuenta por cobrar al cliente por saldo pendiente", "1103.01", "4101.01"),
    ("VENTA_INGRESO_GRAVADA_15", "Ingreso por Ventas Gravadas 15%", "ventas", "Cuenta Haber para base gravada 15%", "1103.01", "4101.01"),
    ("VENTA_INGRESO_GRAVADA_18", "Ingreso por Ventas Gravadas 18%", "ventas", "Cuenta Haber para base gravada 18%", "1103.01", "4101.02"),
    ("VENTA_INGRESO_EXENTA", "Ingreso por Ventas Exentas", "ventas", "Cuenta Haber para ventas exentas", "1103.01", "4101.03"),
    ("VENTA_ISV_DEBITO", "ISV Débito Fiscal en Ventas", "ventas", "Cuenta Haber para ISV 15% y 18% por pagar", "1103.01", "2102.01"),
    ("VENTA_COSTO", "Costo de Ventas vs Inventario", "ventas", "Descarga contable de inventario al costo promedio", "5101.01", "1104.01"),
    # Notas de compensación y anulaciones
    ("DEVOLUCION_COMPENSACION_VENTA", "Nota de Compensación / Devolución sobre Venta", "notas", "Reversión de ingreso y abono a CxC Clientes", "4102.01", "1103.01"),
    ("ANULACION_VENTA", "Anulación de Factura", "notas", "Reversión de venta y débito fiscal por anulación", "4102.01", "1103.01"),
    # Compras confirmadas por Bodega
    ("COMPRA_CONTADO_EFECTIVO", "Compra de contado en efectivo", "compras", "Entrada a Inventario pagada desde Caja General", "1104.01", "1101.01"),
    ("COMPRA_BANCO_ATLANTIDA", "Compra transferencia/voucher Banco Atlántida", "compras", "Pago a proveedor desde Banco Atlántida", "1104.01", "1102.01"),
    ("COMPRA_BANCO_OCCIDENTE", "Compra transferencia/voucher Banco de Occidente", "compras", "Pago a proveedor desde Banco de Occidente", "1104.01", "1102.02"),
    ("COMPRA_BANCO_CUSCATLAN", "Compra transferencia/voucher Banco Cuscatlán", "compras", "Pago a proveedor desde Banco Cuscatlán", "1104.01", "1102.03"),
    ("COMPRA_BANCO_DAVIVIENDA", "Compra transferencia/voucher Banco Davivienda", "compras", "Pago a proveedor desde Banco Davivienda", "1104.01", "1102.04"),
    ("COMPRA_BANCO_BAC", "Compra transferencia/voucher Banco BAC", "compras", "Pago a proveedor desde Banco BAC", "1104.01", "1102.05"),
    ("COMPRA_BANCO_OTROS", "Compra transferencia/voucher Otros Bancos", "compras", "Pago a proveedor desde otros bancos", "1104.01", "1102.06"),
    ("COMPRA_CREDITO_CXP", "Compra al crédito (Proveedores CxP)", "compras", "Entrada a Inventario contra Proveedores CxP", "1104.01", "2101.01"),
    ("COMPRA_ISV_CREDITO", "ISV Crédito Fiscal en Compras", "compras", "Registro de ISV acreditable en compras confirmadas", "1105.01", "2101.01"),
    ("COMPRA_RETENCION_ISR", "Retención ISR por Pagar en Compras/CxP", "compras", "Retención ISR (12.5%, 1%, etc.) a favor de la SAR", "2101.01", "2102.02"),
    ("COMPRA_RETENCION_ISV", "Retención ISV por Pagar en Compras/CxP", "compras", "Retención ISV a favor de la SAR", "2101.01", "2102.03"),
    ("DEVOLUCION_COMPRA_PROVEEDOR", "Devolución formal a proveedor (NC/ND)", "compras", "Rebaja de CxP Proveedores contra Inventario de Mercadería", "2101.01", "1104.01"),
    # Cobros CxC y Pagos CxP
    ("COBRO_CXC_EFECTIVO", "Cobro de CxC en efectivo", "cxc", "Ingreso a Caja PDV por abono de cliente", "1101.02", "1103.01"),
    ("COBRO_CXC_BANCO_ATLANTIDA", "Cobro de CxC Banco Atlántida", "cxc", "Abono de cliente en Banco Atlántida", "1102.01", "1103.01"),
    ("COBRO_CXC_BANCO_OCCIDENTE", "Cobro de CxC Banco de Occidente", "cxc", "Abono de cliente en Banco de Occidente", "1102.02", "1103.01"),
    ("COBRO_CXC_BANCO_CUSCATLAN", "Cobro de CxC Banco Cuscatlán", "cxc", "Abono de cliente en Banco Cuscatlán", "1102.03", "1103.01"),
    ("COBRO_CXC_BANCO_DAVIVIENDA", "Cobro de CxC Banco Davivienda", "cxc", "Abono de cliente en Banco Davivienda", "1102.04", "1103.01"),
    ("COBRO_CXC_BANCO_BAC", "Cobro de CxC Banco BAC", "cxc", "Abono de cliente en Banco BAC", "1102.05", "1103.01"),
    ("COBRO_CXC_BANCO_OTROS", "Cobro de CxC Otros Bancos", "cxc", "Abono de cliente en otros bancos", "1102.06", "1103.01"),
    ("PAGO_CXP_EFECTIVO", "Pago a Proveedor CxP en efectivo", "cxp", "Salida de Caja General para abono a proveedor", "2101.01", "1101.01"),
    ("PAGO_CXP_BANCO_ATLANTIDA", "Pago a Proveedor CxP Banco Atlántida", "cxp", "Pago a proveedor desde Banco Atlántida", "2101.01", "1102.01"),
    ("PAGO_CXP_BANCO_OCCIDENTE", "Pago a Proveedor CxP Banco de Occidente", "cxp", "Pago a proveedor desde Banco de Occidente", "2101.01", "1102.02"),
    ("PAGO_CXP_BANCO_CUSCATLAN", "Pago a Proveedor CxP Banco Cuscatlán", "cxp", "Pago a proveedor desde Banco Cuscatlán", "2101.01", "1102.03"),
    ("PAGO_CXP_BANCO_DAVIVIENDA", "Pago a Proveedor CxP Banco Davivienda", "cxp", "Pago a proveedor desde Banco Davivienda", "2101.01", "1102.04"),
    ("PAGO_CXP_BANCO_BAC", "Pago a Proveedor CxP Banco BAC", "cxp", "Pago a proveedor desde Banco BAC", "2101.01", "1102.05"),
    ("PAGO_CXP_BANCO_OTROS", "Pago a Proveedor CxP Otros Bancos", "cxp", "Pago a proveedor desde otros bancos", "2101.01", "1102.06"),
    # Inventario: mermas y ajustes
    ("MERMA_INVENTARIO", "Merma o producto dañado", "inventario", "Gasto por mermas contra Inventario de Mercadería", "6101.01", "1104.01"),
    ("AJUSTE_INVENTARIO_FALTANTE", "Ajuste de inventario faltante", "inventario", "Ajuste negativo autorizado por Gerencia", "6101.01", "1104.01"),
    ("AJUSTE_INVENTARIO_SOBRANTE", "Ajuste de inventario sobrante", "inventario", "Ajuste positivo autorizado por Gerencia", "1104.01", "4201.01"),
]


@transaction.atomic
def seed_catalogo_y_reglas():
    cuentas_por_codigo = {}
    for codigo, nombre, tipo, naturaleza, es_movimiento, padre_codigo, nivel in CATALOGO_BASE_HONDURAS:
        padre = cuentas_por_codigo.get(padre_codigo) if padre_codigo else None
        cuenta, _ = CuentaContable.objects.get_or_create(
            codigo=codigo,
            defaults={
                "nombre": nombre,
                "tipo": tipo,
                "naturaleza": naturaleza,
                "es_movimiento": es_movimiento,
                "padre": padre,
                "nivel": nivel,
                "activo": True,
            },
        )
        cuentas_por_codigo[codigo] = cuenta

    for clave, nombre, categoria, descripcion, cod_debe, cod_haber in REGLAS_BASE:
        c_debe = cuentas_por_codigo.get(cod_debe) or CuentaContable.objects.filter(codigo=cod_debe).first()
        c_haber = cuentas_por_codigo.get(cod_haber) or CuentaContable.objects.filter(codigo=cod_haber).first()
        ReglaContable.objects.get_or_create(
            clave=clave,
            defaults={
                "nombre": nombre,
                "categoria": categoria,
                "descripcion": descripcion,
                "cuenta_debe": c_debe,
                "cuenta_haber": c_haber,
                "activo": True,
            },
        )


def _get_regla(clave: str):
    regla = ReglaContable.objects.select_related("cuenta_debe", "cuenta_haber").filter(clave=clave, activo=True).first()
    if regla is None:
        seed_catalogo_y_reglas()
        regla = ReglaContable.objects.select_related("cuenta_debe", "cuenta_haber").filter(clave=clave, activo=True).first()
    return regla


def _clave_banco(prefix: str, banco: str) -> str:
    b = (banco or "").strip().lower()
    mapping = {
        "atlantida": "ATLANTIDA",
        "occidente": "OCCIDENTE",
        "cuscatlan": "CUSCATLAN",
        "davivienda": "DAVIVIENDA",
        "bac": "BAC",
    }
    return f"{prefix}_{mapping.get(b, 'OTROS')}"


def _cuenta_debe_regla(clave: str):
    r = _get_regla(clave)
    return r.cuenta_debe if r and r.cuenta_debe_id else None


def _cuenta_haber_regla(clave: str):
    r = _get_regla(clave)
    return r.cuenta_haber if r and r.cuenta_haber_id else None


def crear_partida_contable(
    *,
    fecha,
    tipo=TipoPartida.AUTOMATICA,
    concepto,
    lineas,
    usuario=None,
    referencia="",
    origen_modulo="",
    origen_evento="",
    origen_objeto=None,
    clave_unica=None,
    notas="",
    validar_periodo=True,
):
    if clave_unica:
        existente = PartidaContable.objects.filter(clave_unica=clave_unica).first()
        if existente is not None:
            return existente

    if validar_periodo:
        verificar_periodo_abierto(fecha, usuario, origen_modulo or "contabilidad", referencia, "partida_contable")

    lineas_limpias = []
    total_debe = ZERO
    total_haber = ZERO

    for idx, item in enumerate(lineas):
        cuenta = item.get("cuenta")
        if isinstance(cuenta, int):
            cuenta = CuentaContable.objects.filter(pk=cuenta).first()
        if cuenta is None:
            raise ValidationError({"lineas": f"Línea {idx + 1}: cuenta contable no encontrada."})
        if not cuenta.es_movimiento:
            raise ValidationError({"lineas": f"La cuenta {cuenta.codigo} ({cuenta.nombre}) es de agrupación y no recibe asientos."})
        if not cuenta.activo:
            raise ValidationError({"lineas": f"La cuenta {cuenta.codigo} ({cuenta.nombre}) está inactiva."})
        debe = _d2(item.get("debe", 0))
        haber = _d2(item.get("haber", 0))
        if debe < ZERO or haber < ZERO:
            raise ValidationError({"lineas": "Los montos Debe y Haber no pueden ser negativos."})
        if debe == ZERO and haber == ZERO:
            continue
        if debe > ZERO and haber > ZERO:
            raise ValidationError({"lineas": f"Línea {idx + 1}: indica monto en Debe o en Haber, no en ambos."})
        total_debe += debe
        total_haber += haber
        lineas_limpias.append(
            {
                "cuenta": cuenta,
                "descripcion": (item.get("descripcion") or "")[:200],
                "debe": debe,
                "haber": haber,
                "orden": idx,
            }
        )

    if not lineas_limpias:
        return None

    if total_debe != total_haber:
        raise ValidationError(
            {
                "detail": (
                    f"La partida contable está descuadrada: Debe L {total_debe:.2f} != Haber L {total_haber:.2f}."
                )
            }
        )

    ct = ContentType.objects.get_for_model(origen_objeto) if origen_objeto is not None else None
    obj_id = origen_objeto.pk if origen_objeto is not None else None

    partida = PartidaContable.objects.create(
        fecha=fecha,
        tipo=tipo,
        estado=EstadoPartida.CONTABILIZADA,
        concepto=concepto[:255],
        referencia=(referencia or "")[:100],
        origen_modulo=(origen_modulo or "")[:40],
        origen_evento=(origen_evento or "")[:60],
        content_type=ct,
        object_id=obj_id,
        clave_unica=clave_unica,
        total_debe=total_debe,
        total_haber=total_haber,
        notas=notas or "",
        creado_por=usuario if getattr(usuario, "is_authenticated", False) else None,
    )
    PartidaLinea.objects.bulk_create(
        [
            PartidaLinea(
                partida=partida,
                cuenta=row["cuenta"],
                descripcion=row["descripcion"],
                debe=row["debe"],
                haber=row["haber"],
                orden=row["orden"],
            )
            for row in lineas_limpias
        ]
    )
    return partida


def _cta_pago_cliente(forma: str, banco: str, cuenta_bancaria=None):
    if forma == "efectivo":
        return _cuenta_debe_regla("VENTA_CONTADO_EFECTIVO")
    if cuenta_bancaria is not None and getattr(cuenta_bancaria, "cuenta_contable_id", None):
        return cuenta_bancaria.cuenta_contable
    banco_eff = banco or (cuenta_bancaria.banco if cuenta_bancaria is not None else "")
    return _cuenta_debe_regla(_clave_banco("VENTA_BANCO", banco_eff))


def _cta_cobro_cxc(forma: str, banco: str, cuenta_bancaria=None):
    if forma == "efectivo":
        return _cuenta_debe_regla("COBRO_CXC_EFECTIVO")
    if cuenta_bancaria is not None and getattr(cuenta_bancaria, "cuenta_contable_id", None):
        return cuenta_bancaria.cuenta_contable
    banco_eff = banco or (cuenta_bancaria.banco if cuenta_bancaria is not None else "")
    return _cuenta_debe_regla(_clave_banco("COBRO_CXC_BANCO", banco_eff))


def _cta_pago_compra(forma: str, banco: str):
    if forma == "efectivo":
        return _cuenta_haber_regla("COMPRA_CONTADO_EFECTIVO")
    return _cuenta_haber_regla(_clave_banco("COMPRA_BANCO", banco))


def _cta_pago_cxp(forma: str, banco: str):
    if forma == "efectivo":
        return _cuenta_haber_regla("PAGO_CXP_EFECTIVO")
    return _cuenta_haber_regla(_clave_banco("PAGO_CXP_BANCO", banco))


def contabilizar_factura(factura, usuario=None):
    factura.refresh_from_db()
    lineas = []
    pagado = ZERO
    for pago in factura.pagos.select_related("cuenta_bancaria__cuenta_contable").all():
        monto = _d2(pago.monto)
        if monto <= ZERO:
            continue
        pagado += monto
        cta = _cta_pago_cliente(pago.forma, pago.banco, getattr(pago, "cuenta_bancaria", None))
        if cta:
            extra_chq = f" #{pago.numero_cheque}" if pago.numero_cheque else ""
            lineas.append(
                {
                    "cuenta": cta,
                    "descripcion": f"Cobro {pago.get_forma_display()}{extra_chq} {factura.codigo}",
                    "debe": monto,
                    "haber": ZERO,
                }
            )

    total_doc = _d2(factura.total_documento)
    saldo_cxc = max(ZERO, total_doc - pagado)
    if saldo_cxc > ZERO:
        cta_cxc = _cuenta_debe_regla("VENTA_CREDITO_CXC")
        if cta_cxc:
            lineas.append(
                {
                    "cuenta": cta_cxc,
                    "descripcion": f"CxC Cliente {factura.cliente.nombre}",
                    "debe": saldo_cxc,
                    "haber": ZERO,
                }
            )

    g15 = _d2(factura.gravada_15)
    g18 = _d2(factura.gravada_18)
    exenta = _d2(factura.exenta)
    isv_total = _d2(factura.isv_15) + _d2(factura.isv_18)

    if g15 > ZERO:
        lineas.append({"cuenta": _cuenta_haber_regla("VENTA_INGRESO_GRAVADA_15"), "descripcion": "Ventas gravadas 15%", "debe": ZERO, "haber": g15})
    if g18 > ZERO:
        lineas.append({"cuenta": _cuenta_haber_regla("VENTA_INGRESO_GRAVADA_18"), "descripcion": "Ventas gravadas 18%", "debe": ZERO, "haber": g18})
    if exenta > ZERO:
        lineas.append({"cuenta": _cuenta_haber_regla("VENTA_INGRESO_EXENTA"), "descripcion": "Ventas exentas", "debe": ZERO, "haber": exenta})
    if isv_total > ZERO:
        lineas.append({"cuenta": _cuenta_haber_regla("VENTA_ISV_DEBITO"), "descripcion": "ISV Débito Fiscal 15%/18%", "debe": ZERO, "haber": isv_total})

    # Asiento simultáneo de Costo de Ventas vs Inventario
    costo_total = sum((_d2(l.costo_total) for l in factura.lineas.all()), ZERO)
    if costo_total > ZERO:
        regla_costo = _get_regla("VENTA_COSTO")
        if regla_costo and regla_costo.cuenta_debe and regla_costo.cuenta_haber:
            lineas.append({"cuenta": regla_costo.cuenta_debe, "descripcion": f"Costo de venta {factura.codigo}", "debe": costo_total, "haber": ZERO})
            lineas.append({"cuenta": regla_costo.cuenta_haber, "descripcion": f"Descarga inventario {factura.codigo}", "debe": ZERO, "haber": costo_total})

    doc_ref = f"{factura.serie}-{factura.numero}" if factura.numero else factura.codigo
    return crear_partida_contable(
        fecha=factura.fecha,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Venta {factura.codigo} · {factura.cliente.nombre}",
        lineas=lineas,
        usuario=usuario or factura.creado_por,
        referencia=doc_ref,
        origen_modulo="facturacion",
        origen_evento="venta_emitida",
        origen_objeto=factura,
        clave_unica=f"factura:{factura.pk}",
        validar_periodo=False,
    )


def contabilizar_anulacion_factura(factura, costo_revertido=ZERO, usuario=None):
    lineas = []
    g15 = _d2(factura.gravada_15)
    g18 = _d2(factura.gravada_18)
    exenta = _d2(factura.exenta)
    subtotal_neto = g15 + g18 + exenta
    isv_total = _d2(factura.isv_15) + _d2(factura.isv_18)

    if subtotal_neto > ZERO:
        lineas.append(
            {
                "cuenta": _cuenta_debe_regla("ANULACION_VENTA"),
                "descripcion": f"Anulación de venta {factura.codigo}",
                "debe": subtotal_neto,
                "haber": ZERO,
            }
        )
    if isv_total > ZERO:
        lineas.append(
            {
                "cuenta": _cuenta_haber_regla("VENTA_ISV_DEBITO"),
                "descripcion": f"Reversión ISV Débito Fiscal {factura.codigo}",
                "debe": isv_total,
                "haber": ZERO,
            }
        )

    pagado = ZERO
    for pago in factura.pagos.select_related("cuenta_bancaria__cuenta_contable").all():
        monto = _d2(pago.monto)
        if monto <= ZERO:
            continue
        pagado += monto
        cta = _cta_pago_cliente(pago.forma, pago.banco, getattr(pago, "cuenta_bancaria", None))
        if cta:
            lineas.append(
                {
                    "cuenta": cta,
                    "descripcion": f"Reversión cobro {pago.get_forma_display()} {factura.codigo}",
                    "debe": ZERO,
                    "haber": monto,
                }
            )
    saldo_cxc = max(ZERO, _d2(factura.total_documento) - pagado)
    if saldo_cxc > ZERO:
        lineas.append(
            {
                "cuenta": _cuenta_haber_regla("ANULACION_VENTA"),
                "descripcion": f"Reversión CxC {factura.cliente.nombre}",
                "debe": ZERO,
                "haber": saldo_cxc,
            }
        )

    costo_rev = _d2(costo_revertido)
    if costo_rev > ZERO:
        regla_costo = _get_regla("VENTA_COSTO")
        if regla_costo and regla_costo.cuenta_debe and regla_costo.cuenta_haber:
            lineas.append({"cuenta": regla_costo.cuenta_haber, "descripcion": f"Reingreso inventario anulación {factura.codigo}", "debe": costo_rev, "haber": ZERO})
            lineas.append({"cuenta": regla_costo.cuenta_debe, "descripcion": f"Reversión costo de venta {factura.codigo}", "debe": ZERO, "haber": costo_rev})

    return crear_partida_contable(
        fecha=timezone.localdate(),
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Anulación factura {factura.codigo} · {factura.cliente.nombre}",
        lineas=lineas,
        usuario=usuario,
        referencia=f"ANUL-{factura.codigo}",
        origen_modulo="facturacion",
        origen_evento="factura_anulada",
        origen_objeto=factura,
        clave_unica=f"anulacion_factura:{factura.pk}",
        validar_periodo=False,
    )


def contabilizar_nota_credito(nota, costo_revertido=ZERO, usuario=None):
    base_total = ZERO
    isv_total = ZERO
    for ncl in nota.lineas.select_related("factura_linea").all():
        tasa = Decimal(ncl.factura_linea.tasa_impuesto or 0)
        imp = _d2(ncl.importe)
        if tasa > ZERO:
            base = _d2(imp / (Decimal("1") + tasa / Decimal("100")))
            isv = imp - base
        else:
            base = imp
            isv = ZERO
        base_total += base
        isv_total += isv

    # Ajuste por redondeo para garantizar cuadre exacto con nota.total
    total_nota = _d2(nota.total)
    diff = total_nota - (base_total + isv_total)
    if diff != ZERO:
        base_total += diff

    regla_nc = _get_regla("DEVOLUCION_COMPENSACION_VENTA")
    lineas = []
    if base_total > ZERO and regla_nc and regla_nc.cuenta_debe:
        lineas.append({"cuenta": regla_nc.cuenta_debe, "descripcion": f"Devolución/Compensación {nota.codigo}", "debe": base_total, "haber": ZERO})
    if isv_total > ZERO:
        lineas.append({"cuenta": _cuenta_haber_regla("VENTA_ISV_DEBITO"), "descripcion": f"Reversión ISV {nota.codigo}", "debe": isv_total, "haber": ZERO})
    if total_nota > ZERO and regla_nc and regla_nc.cuenta_haber:
        lineas.append({"cuenta": regla_nc.cuenta_haber, "descripcion": f"Abono CxC {nota.factura.cliente.nombre}", "debe": ZERO, "haber": total_nota})

    costo_rev = _d2(costo_revertido)
    if costo_rev > ZERO:
        regla_costo = _get_regla("VENTA_COSTO")
        if regla_costo and regla_costo.cuenta_debe and regla_costo.cuenta_haber:
            lineas.append({"cuenta": regla_costo.cuenta_haber, "descripcion": f"Reingreso inventario {nota.codigo}", "debe": costo_rev, "haber": ZERO})
            lineas.append({"cuenta": regla_costo.cuenta_debe, "descripcion": f"Reversión costo de venta {nota.codigo}", "debe": ZERO, "haber": costo_rev})

    return crear_partida_contable(
        fecha=nota.fecha,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Nota de Compensación/Crédito {nota.codigo} ({nota.factura.codigo})",
        lineas=lineas,
        usuario=usuario or nota.creado_por,
        referencia=nota.codigo,
        origen_modulo="facturacion",
        origen_evento="nota_credito",
        origen_objeto=nota,
        clave_unica=f"nota_credito:{nota.pk}",
        validar_periodo=False,
    )


def _cuenta_retencion(tipo_retencion: str):
    if tipo_retencion == "isv_retenido":
        return _cuenta_haber_regla("COMPRA_RETENCION_ISV")
    return _cuenta_haber_regla("COMPRA_RETENCION_ISR")


def contabilizar_compra_confirmada(compra, usuario=None):
    subtotal = _d2(compra.subtotal)
    isv = _d2(compra.impuesto)
    total = _d2(compra.total)
    retencion = _d2(getattr(compra, "monto_retencion", ZERO))
    neto_proveedor = max(total - retencion, ZERO)
    lineas = []

    cta_inv = _cuenta_debe_regla("COMPRA_CREDITO_CXP")
    if subtotal > ZERO and cta_inv:
        lineas.append({"cuenta": cta_inv, "descripcion": f"Inventario compra {compra.codigo}", "debe": subtotal, "haber": ZERO})
    if isv > ZERO:
        cta_isv = _cuenta_debe_regla("COMPRA_ISV_CREDITO")
        if cta_isv:
            lineas.append({"cuenta": cta_isv, "descripcion": f"ISV Crédito Fiscal {compra.numero_factura}", "debe": isv, "haber": ZERO})

    if retencion > ZERO:
        cta_ret = _cuenta_retencion(getattr(compra, "tipo_retencion", "isr_otro"))
        if cta_ret:
            comp = getattr(compra, "numero_comprobante_retencion", "") or compra.numero_factura
            lineas.append(
                {
                    "cuenta": cta_ret,
                    "descripcion": f"Retención {compra.get_tipo_retencion_display()} ({comp})",
                    "debe": ZERO,
                    "haber": retencion,
                }
            )

    if compra.condicion_pago == "contado":
        pago = compra.pagos.order_by("id").first()
        cta_pago = _cta_pago_compra(pago.forma_pago if pago else "transferencia", pago.banco if pago else "")
    else:
        cta_pago = _cuenta_haber_regla("COMPRA_CREDITO_CXP")

    if neto_proveedor > ZERO and cta_pago:
        lineas.append({"cuenta": cta_pago, "descripcion": f"Proveedor {compra.proveedor.nombre}", "debe": ZERO, "haber": neto_proveedor})

    return crear_partida_contable(
        fecha=compra.fecha,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Compra {compra.codigo} · {compra.proveedor.nombre} (Fact {compra.numero_factura})",
        lineas=lineas,
        usuario=usuario or compra.recibido_por or compra.creado_por,
        referencia=compra.numero_factura or compra.codigo,
        origen_modulo="bodega",
        origen_evento="compra_confirmada",
        origen_objeto=compra,
        clave_unica=f"compra:{compra.pk}",
        validar_periodo=False,
    )


def contabilizar_cobro_cxc(pago, fecha=None, usuario=None):
    monto = _d2(pago.monto)
    if monto <= ZERO:
        return None
    cta_debe = _cta_cobro_cxc(pago.forma, pago.banco, getattr(pago, "cuenta_bancaria", None))
    cta_haber = _cuenta_haber_regla("COBRO_CXC_EFECTIVO")
    if not cta_debe or not cta_haber:
        return None
    fecha_op = fecha or (pago.creado_en.date() if pago.creado_en else timezone.localdate())
    extra_chq = f" #{pago.numero_cheque}" if getattr(pago, "numero_cheque", "") else ""
    return crear_partida_contable(
        fecha=fecha_op,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Cobro CxC {pago.factura.codigo} · {pago.factura.cliente.nombre}",
        lineas=[
            {"cuenta": cta_debe, "descripcion": f"Cobro {pago.get_forma_display()}{extra_chq} {pago.banco}".strip(), "debe": monto, "haber": ZERO},
            {"cuenta": cta_haber, "descripcion": f"Abono a factura {pago.factura.codigo}", "debe": ZERO, "haber": monto},
        ],
        usuario=usuario or pago.creado_por,
        referencia=pago.numero_recibo or pago.referencia or pago.factura.codigo,
        origen_modulo="facturacion",
        origen_evento="cobro_cxc",
        origen_objeto=pago,
        clave_unica=f"pago_cliente:{pago.pk}",
        validar_periodo=False,
    )


def contabilizar_pago_cxp(pago_proveedor, usuario=None):
    monto = _d2(pago_proveedor.monto)
    retencion = _d2(getattr(pago_proveedor, "monto_retencion", ZERO))
    total_liquidado = monto + retencion
    if total_liquidado <= ZERO:
        return None
    cta_debe = _cuenta_debe_regla("PAGO_CXP_EFECTIVO")
    cta_haber = _cta_pago_cxp(pago_proveedor.forma_pago, pago_proveedor.banco)
    if not cta_debe or (monto > ZERO and not cta_haber):
        return None
    lineas = [
        {"cuenta": cta_debe, "descripcion": f"Abono a proveedor {pago_proveedor.compra.proveedor.nombre}", "debe": total_liquidado, "haber": ZERO},
    ]
    if monto > ZERO and cta_haber:
        lineas.append(
            {"cuenta": cta_haber, "descripcion": f"Pago {pago_proveedor.forma_pago} {pago_proveedor.banco}".strip(), "debe": ZERO, "haber": monto}
        )
    if retencion > ZERO:
        cta_ret = _cuenta_retencion(getattr(pago_proveedor, "tipo_retencion", "isr_otro"))
        if not cta_ret:
            return None
        comp = getattr(pago_proveedor, "numero_comprobante_retencion", "") or pago_proveedor.compra.numero_factura
        lineas.append(
            {
                "cuenta": cta_ret,
                "descripcion": f"Retención {pago_proveedor.get_tipo_retencion_display()} ({comp})",
                "debe": ZERO,
                "haber": retencion,
            }
        )
    return crear_partida_contable(
        fecha=pago_proveedor.fecha,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Pago CxP {pago_proveedor.compra.codigo} · {pago_proveedor.compra.proveedor.nombre}",
        lineas=lineas,
        usuario=usuario or pago_proveedor.creado_por,
        referencia=pago_proveedor.referencia or pago_proveedor.compra.numero_factura,
        origen_modulo="bodega",
        origen_evento="pago_cxp",
        origen_objeto=pago_proveedor,
        clave_unica=f"pago_proveedor:{pago_proveedor.pk}",
        validar_periodo=False,
    )


def contabilizar_merma(movimiento, usuario=None):
    monto = _d2(movimiento.costo_total)
    if monto <= ZERO:
        return None
    regla = _get_regla("MERMA_INVENTARIO")
    if not regla or not regla.cuenta_debe or not regla.cuenta_haber:
        return None
    fecha_op = timezone.localtime(movimiento.fecha).date() if getattr(movimiento, "fecha", None) else timezone.localdate()
    return crear_partida_contable(
        fecha=fecha_op,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Merma autorizada · {movimiento.producto.nombre} ({movimiento.cantidad})",
        lineas=[
            {"cuenta": regla.cuenta_debe, "descripcion": f"Merma {movimiento.producto.nombre}", "debe": monto, "haber": ZERO},
            {"cuenta": regla.cuenta_haber, "descripcion": f"Baja inventario {movimiento.ubicacion.nombre}", "debe": ZERO, "haber": monto},
        ],
        usuario=usuario or movimiento.creado_por,
        referencia=f"MERMA-{movimiento.pk:05d}",
        origen_modulo="bodega",
        origen_evento="merma_inventario",
        origen_objeto=movimiento,
        clave_unica=f"merma:{movimiento.pk}",
        validar_periodo=False,
    )


def contabilizar_ajuste_inventario(solicitud, diff, costo_total, usuario=None):
    monto = _d2(costo_total)
    if monto <= ZERO or diff == 0:
        return None
    clave = "AJUSTE_INVENTARIO_SOBRANTE" if diff > 0 else "AJUSTE_INVENTARIO_FALTANTE"
    regla = _get_regla(clave)
    if not regla or not regla.cuenta_debe or not regla.cuenta_haber:
        return None
    return crear_partida_contable(
        fecha=timezone.localdate(),
        tipo=TipoPartida.AJUSTE,
        concepto=f"Ajuste inventario AJU-{solicitud.pk:05d} · {solicitud.existencia.producto.nombre}",
        lineas=[
            {"cuenta": regla.cuenta_debe, "descripcion": solicitud.motivo[:120], "debe": monto, "haber": ZERO},
            {"cuenta": regla.cuenta_haber, "descripcion": solicitud.motivo[:120], "debe": ZERO, "haber": monto},
        ],
        usuario=usuario,
        referencia=f"AJU-{solicitud.pk:05d}",
        origen_modulo="bodega",
        origen_evento="ajuste_inventario",
        origen_objeto=solicitud,
        clave_unica=f"ajuste_inventario:{solicitud.pk}",
        validar_periodo=False,
    )


def contabilizar_conteo_fisico(conteo, usuario=None):
    """
    Genera la partida contable balanceada por sobrantes y faltantes de un Conteo Físico conciliado.
    """
    lineas_conteo = list(conteo.lineas.all())
    valor_sobrantes = sum((_d2(l.valor_diferencia) for l in lineas_conteo if l.valor_diferencia > ZERO), ZERO)
    valor_faltantes = sum((_d2(abs(l.valor_diferencia)) for l in lineas_conteo if l.valor_diferencia < ZERO), ZERO)

    if valor_sobrantes <= ZERO and valor_faltantes <= ZERO:
        return None

    lineas = []
    if valor_sobrantes > ZERO:
        regla_sob = _get_regla("AJUSTE_INVENTARIO_SOBRANTE")
        if regla_sob and regla_sob.cuenta_debe and regla_sob.cuenta_haber:
            lineas.append(
                {
                    "cuenta": regla_sob.cuenta_debe,
                    "descripcion": f"Sobrante conteo {conteo.codigo} ({conteo.ubicacion.nombre})",
                    "debe": valor_sobrantes,
                    "haber": ZERO,
                }
            )
            lineas.append(
                {
                    "cuenta": regla_sob.cuenta_haber,
                    "descripcion": f"Ingreso por sobrante conteo {conteo.codigo}",
                    "debe": ZERO,
                    "haber": valor_sobrantes,
                }
            )

    if valor_faltantes > ZERO:
        regla_fal = _get_regla("AJUSTE_INVENTARIO_FALTANTE")
        if regla_fal and regla_fal.cuenta_debe and regla_fal.cuenta_haber:
            lineas.append(
                {
                    "cuenta": regla_fal.cuenta_debe,
                    "descripcion": f"Faltante conteo {conteo.codigo} ({conteo.ubicacion.nombre})",
                    "debe": valor_faltantes,
                    "haber": ZERO,
                }
            )
            lineas.append(
                {
                    "cuenta": regla_fal.cuenta_haber,
                    "descripcion": f"Baja inventario por faltante {conteo.codigo}",
                    "debe": ZERO,
                    "haber": valor_faltantes,
                }
            )

    if not lineas:
        return None

    return crear_partida_contable(
        fecha=conteo.fecha,
        tipo=TipoPartida.AJUSTE,
        concepto=f"Conciliación Conteo Físico {conteo.codigo} · {conteo.ubicacion.nombre}",
        lineas=lineas,
        usuario=usuario or conteo.aprobado_por,
        referencia=conteo.codigo,
        origen_modulo="bodega",
        origen_evento="conteo_fisico_conciliado",
        origen_objeto=conteo,
        clave_unica=f"conteo_fisico:{conteo.pk}",
        validar_periodo=False,
    )


def contabilizar_devolucion_compra(devolucion, usuario=None):
    """
    Contabiliza una devolución formal a proveedor:
    Debe: Proveedores CxP (total)
    Haber: Inventario de Mercadería (subtotal) + ISV Crédito Fiscal (impuesto)
    """
    subtotal = _d2(devolucion.subtotal)
    isv = _d2(devolucion.impuesto)
    total = _d2(devolucion.total)
    if total <= ZERO:
        return None

    regla = _get_regla("DEVOLUCION_COMPRA_PROVEEDOR")
    cta_cxp = regla.cuenta_debe if regla and regla.cuenta_debe else _cuenta_haber_regla("COMPRA_CREDITO_CXP")
    cta_inv = regla.cuenta_haber if regla and regla.cuenta_haber else _cuenta_debe_regla("COMPRA_CREDITO_CXP")
    if not cta_cxp or not cta_inv:
        return None

    lineas = [
        {
            "cuenta": cta_cxp,
            "descripcion": f"Rebaja CxP {devolucion.proveedor.nombre} ({devolucion.numero_nota_proveedor})",
            "debe": total,
            "haber": ZERO,
        }
    ]
    if subtotal > ZERO:
        lineas.append(
            {
                "cuenta": cta_inv,
                "descripcion": f"Salida inventario devolución {devolucion.codigo}",
                "debe": ZERO,
                "haber": subtotal,
            }
        )
    if isv > ZERO:
        cta_isv = _cuenta_debe_regla("COMPRA_ISV_CREDITO")
        if cta_isv:
            lineas.append(
                {
                    "cuenta": cta_isv,
                    "descripcion": f"Reversión ISV Crédito Fiscal {devolucion.numero_nota_proveedor}",
                    "debe": ZERO,
                    "haber": isv,
                }
            )
        else:
            # Fallback si no existe regla ISV: ajustar contra inventario para mantener cuadre
            lineas[1]["haber"] = _d2(subtotal + isv)

    return crear_partida_contable(
        fecha=devolucion.fecha,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Devolución a proveedor {devolucion.codigo} · {devolucion.proveedor.nombre} (NC {devolucion.numero_nota_proveedor})",
        lineas=lineas,
        usuario=usuario or devolucion.creado_por,
        referencia=devolucion.numero_nota_proveedor or devolucion.codigo,
        origen_modulo="bodega",
        origen_evento="devolucion_compra",
        origen_objeto=devolucion,
        clave_unica=f"devolucion_compra:{devolucion.pk}",
        validar_periodo=False,
    )


def contabilizar_devolucion_cliente(
    devolucion,
    *,
    fecha_asiento,
    costo_reingreso=ZERO,
    costo_perdida=ZERO,
    costo_reemplazo=ZERO,
    base_reemplazo=ZERO,
    isv_reemplazo=ZERO,
    tasa_reemplazo=Decimal("0.00"),
    usuario=None,
):
    """
    Contabiliza una devolución de cliente fechada en `fecha_asiento` (hoy) para evitar
    descuadres en días anteriores cuando `es_dia_diferente` es True.
    """
    lineas = []
    decision = devolucion.decision
    c_reing = _d2(costo_reingreso)
    c_perd = _d2(costo_perdida)
    c_reemp = _d2(costo_reemplazo)

    cta_inv = _cuenta_haber_regla("VENTA_COSTO")
    cta_costo = _cuenta_debe_regla("VENTA_COSTO")
    regla_merma = _get_regla("MERMA_INVENTARIO")
    cta_merma = regla_merma.cuenta_debe if regla_merma and regla_merma.cuenta_debe else None

    if decision == "cambio_mismo_producto":
        # El cliente devuelve producto dañado/defectuoso y se le entrega uno bueno de inventario.
        # Si el devuelto es pérdida: Gasto Mermas (Debe) vs Inventario (Haber) por el costo del producto entregado.
        if c_perd > ZERO and cta_merma and cta_inv:
            lineas.append(
                {
                    "cuenta": cta_merma,
                    "descripcion": f"Pérdida por cambio de producto {devolucion.codigo}",
                    "debe": c_perd,
                    "haber": ZERO,
                }
            )
            lineas.append(
                {
                    "cuenta": cta_inv,
                    "descripcion": f"Salida inventario reemplazo {devolucion.codigo}",
                    "debe": ZERO,
                    "haber": c_perd,
                }
            )
    else:
        # Calcular base e ISV de las líneas devueltas
        base_dev = ZERO
        isv_dev = ZERO
        for dl in devolucion.lineas.select_related("factura_linea").all():
            tasa = Decimal(dl.factura_linea.tasa_impuesto or 0)
            imp = _d2(dl.importe)
            if tasa > ZERO:
                b = _d2(imp / (Decimal("1") + tasa / Decimal("100")))
                i = imp - b
            else:
                b = imp
                i = ZERO
            base_dev += b
            isv_dev += i
        monto_dev = _d2(devolucion.monto_devuelto)
        diff_red = monto_dev - (base_dev + isv_dev)
        if diff_red != ZERO:
            base_dev += diff_red

        regla_nc = _get_regla("DEVOLUCION_COMPENSACION_VENTA")
        cta_dev_ventas = regla_nc.cuenta_debe if regla_nc and regla_nc.cuenta_debe else None
        cta_cxc = regla_nc.cuenta_haber if regla_nc and regla_nc.cuenta_haber else None
        cta_isv_debito = _cuenta_haber_regla("VENTA_ISV_DEBITO")

        if decision == "devolver_dinero":
            if base_dev > ZERO and cta_dev_ventas:
                lineas.append(
                    {
                        "cuenta": cta_dev_ventas,
                        "descripcion": f"Devolución s/venta {devolucion.codigo} ({devolucion.factura.codigo})",
                        "debe": base_dev,
                        "haber": ZERO,
                    }
                )
            if isv_dev > ZERO and cta_isv_debito:
                lineas.append(
                    {
                        "cuenta": cta_isv_debito,
                        "descripcion": f"Reversión ISV Débito {devolucion.codigo}",
                        "debe": isv_dev,
                        "haber": ZERO,
                    }
                )
            if monto_dev > ZERO:
                if devolucion.forma_reembolso == "efectivo":
                    cta_reemb = _cta_pago_cliente("efectivo", "")
                elif devolucion.forma_reembolso == "transferencia":
                    cta_reemb = _cta_pago_cliente("transferencia", devolucion.banco_reembolso)
                else:
                    cta_reemb = cta_cxc
                if cta_reemb:
                    lineas.append(
                        {
                            "cuenta": cta_reemb,
                            "descripcion": f"Reembolso / NC {devolucion.codigo} ({devolucion.cliente.nombre})",
                            "debe": ZERO,
                            "haber": monto_dev,
                        }
                    )
        elif decision == "cambio_otro_producto":
            b_reemp = _d2(base_reemplazo)
            i_reemp = _d2(isv_reemplazo)
            m_reemp = _d2(b_reemp + i_reemp)
            # Reversión por Nota de Crédito sobre lo devuelto
            if base_dev > ZERO and cta_dev_ventas:
                lineas.append(
                    {
                        "cuenta": cta_dev_ventas,
                        "descripcion": f"NC por cambio producto {devolucion.codigo}",
                        "debe": base_dev,
                        "haber": ZERO,
                    }
                )
            if isv_dev > ZERO and cta_isv_debito:
                lineas.append(
                    {
                        "cuenta": cta_isv_debito,
                        "descripcion": f"Reversión ISV devolución {devolucion.codigo}",
                        "debe": isv_dev,
                        "haber": ZERO,
                    }
                )
            # Nuevo ingreso por el producto sustituto
            if Decimal(tasa_reemplazo or 0) == Decimal("18.00"):
                cta_venta_reemp = _cuenta_haber_regla("VENTA_INGRESO_GRAVADA_18")
            elif Decimal(tasa_reemplazo or 0) == Decimal("15.00"):
                cta_venta_reemp = _cuenta_haber_regla("VENTA_INGRESO_GRAVADA_15")
            else:
                cta_venta_reemp = _cuenta_haber_regla("VENTA_INGRESO_EXENTA")

            if b_reemp > ZERO and cta_venta_reemp:
                lineas.append(
                    {
                        "cuenta": cta_venta_reemp,
                        "descripcion": f"Entrega producto sustituto {devolucion.codigo}",
                        "debe": ZERO,
                        "haber": b_reemp,
                    }
                )
            if i_reemp > ZERO and cta_isv_debito:
                lineas.append(
                    {
                        "cuenta": cta_isv_debito,
                        "descripcion": f"ISV producto sustituto {devolucion.codigo}",
                        "debe": ZERO,
                        "haber": i_reemp,
                    }
                )
            # Balancear cualquier diferencia entre monto_dev y m_reemp contra CxC / Devoluciones
            diff_cambio = monto_dev - m_reemp
            if diff_cambio > ZERO and cta_cxc:
                lineas.append(
                    {
                        "cuenta": cta_cxc,
                        "descripcion": f"Saldo a favor / ajuste cambio {devolucion.codigo}",
                        "debe": ZERO,
                        "haber": diff_cambio,
                    }
                )
            elif diff_cambio < ZERO and cta_cxc:
                lineas.append(
                    {
                        "cuenta": cta_cxc,
                        "descripcion": f"Diferencia por cambio producto {devolucion.codigo}",
                        "debe": abs(diff_cambio),
                        "haber": ZERO,
                    }
                )

            if c_reemp > ZERO and cta_costo and cta_inv:
                lineas.append(
                    {
                        "cuenta": cta_costo,
                        "descripcion": f"Costo producto sustituto {devolucion.codigo}",
                        "debe": c_reemp,
                        "haber": ZERO,
                    }
                )
                lineas.append(
                    {
                        "cuenta": cta_inv,
                        "descripcion": f"Salida inventario sustituto {devolucion.codigo}",
                        "debe": ZERO,
                        "haber": c_reemp,
                    }
                )

        # Efecto de inventario/costo sobre el producto devuelto por el cliente
        if c_reing > ZERO and cta_inv and cta_costo:
            lineas.append(
                {
                    "cuenta": cta_inv,
                    "descripcion": f"Reingreso inventario devolución {devolucion.codigo}",
                    "debe": c_reing,
                    "haber": ZERO,
                }
            )
            lineas.append(
                {
                    "cuenta": cta_costo,
                    "descripcion": f"Reversión costo de venta {devolucion.codigo}",
                    "debe": ZERO,
                    "haber": c_reing,
                }
            )
        if c_perd > ZERO and cta_merma and cta_costo:
            lineas.append(
                {
                    "cuenta": cta_merma,
                    "descripcion": f"Pérdida/merma por devolución {devolucion.codigo}",
                    "debe": c_perd,
                    "haber": ZERO,
                }
            )
            lineas.append(
                {
                    "cuenta": cta_costo,
                    "descripcion": f"Reclasificación costo a pérdida {devolucion.codigo}",
                    "debe": ZERO,
                    "haber": c_perd,
                }
            )

    if not lineas:
        return None

    return crear_partida_contable(
        fecha=fecha_asiento,
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Devolución Cliente {devolucion.codigo} · {devolucion.cliente.nombre} ({devolucion.get_decision_display()})",
        lineas=lineas,
        usuario=usuario or devolucion.resuelto_por,
        referencia=devolucion.codigo,
        origen_modulo="facturacion",
        origen_evento=f"devolucion_cliente_{decision}",
        origen_objeto=devolucion,
        clave_unica=f"devolucion_cliente:{devolucion.pk}",
        validar_periodo=False,
    )


CUENTA_GASTO_CAJA_CHICA_MAP = {
    "combustible": "6102.02",
    "papeleria": "6102.03",
    "limpieza": "6102.04",
    "viaticos": "6102.05",
    "mantenimiento": "6102.06",
    "servicios_basicos": "6102.07",
    "otros": "6102.01",
}


def contabilizar_reposicion_caja_chica(reposicion, egresos, usuario=None):
    """Genera la partida contable automática balanceada para una reposición de caja chica."""
    seed_catalogo_y_reglas()

    totales_por_categoria = {}
    for egreso in egresos:
        monto = _d2(egreso.monto)
        if monto <= ZERO:
            continue
        cat = egreso.categoria_gasto or "otros"
        totales_por_categoria[cat] = totales_por_categoria.get(cat, ZERO) + monto

    if not totales_por_categoria:
        return None

    lineas = []
    total_general = ZERO
    cat_labels = dict(egresos[0]._meta.get_field("categoria_gasto").choices) if egresos else {}

    for cat, subtotal in totales_por_categoria.items():
        subtotal = _d2(subtotal)
        if subtotal <= ZERO:
            continue
        codigo_cta = CUENTA_GASTO_CAJA_CHICA_MAP.get(cat, "6102.01")
        cuenta_gasto = (
            CuentaContable.objects.filter(codigo=codigo_cta, activo=True, es_movimiento=True).first()
            or CuentaContable.objects.filter(codigo="6102.01", activo=True, es_movimiento=True).first()
        )
        if cuenta_gasto is None:
            raise ValidationError({"cuenta": f"No se encontró la cuenta de gasto {codigo_cta} en el catálogo contable."})
        etiqueta = cat_labels.get(cat, cat)
        lineas.append(
            {
                "cuenta": cuenta_gasto,
                "descripcion": f"Gastos caja chica ({etiqueta}) · {reposicion.codigo}",
                "debe": subtotal,
                "haber": ZERO,
            }
        )
        total_general += subtotal

    banco_origen = (reposicion.banco_origen or "").strip()
    if banco_origen:
        cuenta_origen = _cuenta_haber_regla(_clave_banco("COMPRA_BANCO", banco_origen))
        origen_desc = f"Reposición caja chica desde {reposicion.get_banco_origen_display()}"
    else:
        cuenta_origen = _cuenta_haber_regla("COMPRA_CONTADO_EFECTIVO")
        origen_desc = "Reposición caja chica desde Caja General"

    if cuenta_origen is None:
        raise ValidationError({"cuenta": "No se encontró la cuenta contable de origen (Banco o Caja General)."})

    lineas.append(
        {
            "cuenta": cuenta_origen,
            "descripcion": f"{origen_desc} · {reposicion.codigo}",
            "debe": ZERO,
            "haber": _d2(total_general),
        }
    )

    return crear_partida_contable(
        fecha=reposicion.fecha or timezone.localdate(),
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Reposición Caja Chica {reposicion.codigo} · {reposicion.fondo.nombre}",
        lineas=lineas,
        usuario=usuario or reposicion.aprobado_por,
        referencia=reposicion.codigo,
        origen_modulo="facturacion",
        origen_evento="reposicion_caja_chica",
        origen_objeto=reposicion,
        clave_unica=f"reposicion_caja_chica:{reposicion.pk}",
        validar_periodo=False,
    )


def _cuenta_movimiento(codigo: str):
    cuenta = CuentaContable.objects.filter(codigo=codigo, activo=True, es_movimiento=True).first()
    if cuenta is None:
        raise ValidationError({"cuenta": f"No se encontró la cuenta contable {codigo} en el catálogo."})
    return cuenta


def contabilizar_planilla(planilla, usuario=None):
    """Genera la partida contable automática balanceada al aprobar una planilla de RRHH."""
    seed_catalogo_y_reglas()

    lineas = []
    es_prestacion = planilla.tipo in ("aguinaldo", "decimocuarto")

    if es_prestacion:
        total_bruto = _d2(planilla.total_ingresos_brutos)
        total_neto = _d2(planilla.total_neto_pagar)
        if total_bruto > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("6103.05"),
                    "descripcion": f"{planilla.get_tipo_display()} · {planilla.codigo}",
                    "debe": total_bruto,
                    "haber": ZERO,
                }
            )
        if total_neto > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("2103.01"),
                    "descripcion": f"Sueldos y prestaciones por pagar · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": total_neto,
                }
            )
    else:
        sueldos_netos = max(ZERO, _d2(planilla.total_sueldo_base) - _d2(planilla.total_ausencias))
        horas_extra = _d2(planilla.total_horas_extra)
        bonos_com = _d2(planilla.total_bonos_comisiones)
        aportes_pat = _d2(planilla.total_ihss_patronal) + _d2(planilla.total_rap_patronal) + _d2(planilla.total_infop_patronal)

        if sueldos_netos > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("6103.01"),
                    "descripcion": f"Sueldos y salarios · {planilla.codigo}",
                    "debe": sueldos_netos,
                    "haber": ZERO,
                }
            )
        if horas_extra > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("6103.02"),
                    "descripcion": f"Horas extra · {planilla.codigo}",
                    "debe": horas_extra,
                    "haber": ZERO,
                }
            )
        if bonos_com > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("6103.03"),
                    "descripcion": f"Bonificaciones y comisiones · {planilla.codigo}",
                    "debe": bonos_com,
                    "haber": ZERO,
                }
            )
        if aportes_pat > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("6103.04"),
                    "descripcion": f"Aportes patronales IHSS/RAP/INFOP · {planilla.codigo}",
                    "debe": aportes_pat,
                    "haber": ZERO,
                }
            )

        neto_pagar = _d2(planilla.total_neto_pagar)
        ihss_total = _d2(planilla.total_ihss_laboral) + _d2(planilla.total_ihss_patronal)
        rap_total = _d2(planilla.total_rap_laboral) + _d2(planilla.total_rap_patronal)
        isr_total = _d2(planilla.total_isr)
        infop_total = _d2(planilla.total_infop_patronal)
        prestamos_total = _d2(planilla.total_prestamos)

        if neto_pagar > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("2103.01"),
                    "descripcion": f"Sueldos por pagar · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": neto_pagar,
                }
            )
        if ihss_total > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("2103.02"),
                    "descripcion": f"IHSS por pagar (laboral + patronal) · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": ihss_total,
                }
            )
        if rap_total > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("2103.03"),
                    "descripcion": f"RAP por pagar (laboral + patronal) · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": rap_total,
                }
            )
        if isr_total > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("2102.02"),
                    "descripcion": f"Retención ISR por pagar (SAR) · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": isr_total,
                }
            )
        if infop_total > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("2103.04"),
                    "descripcion": f"INFOP 1% patronal por pagar · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": infop_total,
                }
            )
        if prestamos_total > ZERO:
            lineas.append(
                {
                    "cuenta": _cuenta_movimiento("1103.02"),
                    "descripcion": f"Recuperación préstamos a empleados · {planilla.codigo}",
                    "debe": ZERO,
                    "haber": prestamos_total,
                }
            )

    if not lineas:
        return None

    return crear_partida_contable(
        fecha=planilla.fecha_fin or timezone.localdate(),
        tipo=TipoPartida.AUTOMATICA,
        concepto=f"Planilla {planilla.codigo} ({planilla.get_tipo_display()}) · {planilla.fecha_inicio} a {planilla.fecha_fin}",
        lineas=lineas,
        usuario=usuario or planilla.aprobado_por,
        referencia=planilla.codigo,
        origen_modulo="rrhh",
        origen_evento="planilla_aprobada",
        origen_objeto=planilla,
        clave_unica=f"planilla:{planilla.pk}",
        validar_periodo=False,
    )


def contabilizar_depreciacion_mensual(*, anio: int, mes: int, fecha, items, usuario=None, clave_unica=None):
    """Genera una partida contable balanceada agrupando depreciaciones mensuales por cuenta."""
    seed_catalogo_y_reglas()

    debe_por_cuenta = {}
    haber_por_cuenta = {}

    for item in items:
        if isinstance(item, dict):
            activo = item["activo"]
            monto = _d2(item["monto"])
        else:
            activo, monto = item
            monto = _d2(monto)
        if monto <= ZERO:
            continue

        cta_gasto = activo.categoria.cuenta_gasto_depreciacion
        cta_dep_acum = activo.categoria.cuenta_depreciacion_acumulada

        if cta_gasto.id not in debe_por_cuenta:
            debe_por_cuenta[cta_gasto.id] = {"cuenta": cta_gasto, "monto": ZERO}
        debe_por_cuenta[cta_gasto.id]["monto"] += monto

        if cta_dep_acum.id not in haber_por_cuenta:
            haber_por_cuenta[cta_dep_acum.id] = {"cuenta": cta_dep_acum, "monto": ZERO}
        haber_por_cuenta[cta_dep_acum.id]["monto"] += monto

    lineas = []
    for entry in debe_por_cuenta.values():
        lineas.append(
            {
                "cuenta": entry["cuenta"],
                "descripcion": f"Depreciación mensual activos fijos {mes:02d}/{anio}",
                "debe": _d2(entry["monto"]),
                "haber": ZERO,
            }
        )
    for entry in haber_por_cuenta.values():
        lineas.append(
            {
                "cuenta": entry["cuenta"],
                "descripcion": f"Depreciación acumulada activos fijos {mes:02d}/{anio}",
                "debe": ZERO,
                "haber": _d2(entry["monto"]),
            }
        )

    if not lineas:
        return None

    return crear_partida_contable(
        fecha=fecha,
        tipo=TipoPartida.DEPRECIACION,
        concepto=f"Depreciación mensual de activos fijos · {mes:02d}/{anio}",
        lineas=lineas,
        usuario=usuario,
        referencia=f"DEP-{anio}{mes:02d}",
        origen_modulo="activos_fijos",
        origen_evento="depreciacion_mensual",
        clave_unica=clave_unica,
        validar_periodo=False,
    )


def contabilizar_baja_activo_fijo(
    baja,
    *,
    costo,
    depreciacion_acumulada,
    valor_venta,
    ganancia_perdida,
    usuario=None,
):
    """Genera la partida contable balanceada de baja o venta de un activo fijo."""
    seed_catalogo_y_reglas()

    costo_d = _d2(costo)
    dep_d = _d2(depreciacion_acumulada)
    venta_d = _d2(valor_venta)
    gp_d = _d2(ganancia_perdida)
    activo = baja.activo
    categoria = activo.categoria

    lineas = []
    if venta_d > ZERO:
        lineas.append(
            {
                "cuenta": _cuenta_movimiento("1101.01"),
                "descripcion": f"Ingreso por venta de activo {activo.codigo}",
                "debe": venta_d,
                "haber": ZERO,
            }
        )
    if dep_d > ZERO:
        lineas.append(
            {
                "cuenta": categoria.cuenta_depreciacion_acumulada,
                "descripcion": f"Cancelación depreciación acumulada {activo.codigo}",
                "debe": dep_d,
                "haber": ZERO,
            }
        )
    if gp_d < ZERO:
        lineas.append(
            {
                "cuenta": _cuenta_movimiento("6104.02"),
                "descripcion": f"Pérdida en baja de activo {activo.codigo}",
                "debe": abs(gp_d),
                "haber": ZERO,
            }
        )

    lineas.append(
        {
            "cuenta": categoria.cuenta_activo,
            "descripcion": f"Baja de activo fijo {activo.codigo} · {activo.nombre}",
            "debe": ZERO,
            "haber": costo_d,
        }
    )

    if gp_d > ZERO:
        lineas.append(
            {
                "cuenta": _cuenta_movimiento("4202.01"),
                "descripcion": f"Ganancia en venta de activo {activo.codigo}",
                "debe": ZERO,
                "haber": gp_d,
            }
        )

    return crear_partida_contable(
        fecha=baja.fecha,
        tipo=TipoPartida.AJUSTE,
        concepto=f"Baja de activo fijo {activo.codigo} · {activo.nombre}",
        lineas=lineas,
        usuario=usuario or baja.aprobado_por,
        referencia=activo.codigo,
        origen_modulo="activos_fijos",
        origen_evento="baja_activo_fijo",
        origen_objeto=baja,
        clave_unica=f"baja_activo_fijo:{baja.pk}",
        validar_periodo=False,
    )
