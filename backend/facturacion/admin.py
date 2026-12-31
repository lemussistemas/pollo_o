from django.contrib import admin

from .models import (
    ConfiguracionFiscalEmisor,
    CuentaBancaria,
    EgresoCajaChica,
    ExtractoBancario,
    Factura,
    FacturaLinea,
    FondoCajaChica,
    LineaExtractoBancario,
    NotaCredito,
    NotaCreditoLinea,
    Pago,
    RangoFiscal,
    ReposicionCajaChica,
)


class FacturaLineaInline(admin.TabularInline):
    model = FacturaLinea
    extra = 0


class PagoInline(admin.TabularInline):
    model = Pago
    extra = 0


@admin.register(Factura)
class FacturaAdmin(admin.ModelAdmin):
    list_display = ("codigo", "serie", "numero", "fecha", "punto", "cliente", "condicion", "estado")
    inlines = [FacturaLineaInline, PagoInline]


class NotaCreditoLineaInline(admin.TabularInline):
    model = NotaCreditoLinea
    extra = 0


@admin.register(NotaCredito)
class NotaCreditoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "factura", "fecha", "total")
    inlines = [NotaCreditoLineaInline]


@admin.register(RangoFiscal)
class RangoFiscalAdmin(admin.ModelAdmin):
    list_display = ("punto", "tipo", "serie", "siguiente", "hasta", "fecha_limite", "activo")


@admin.register(ConfiguracionFiscalEmisor)
class ConfiguracionFiscalEmisorAdmin(admin.ModelAdmin):
    list_display = ("nombre_emisor", "nombre_comercial", "rtn", "telefono", "correo", "actualizado_en")


@admin.register(CuentaBancaria)
class CuentaBancariaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "banco", "numero_cuenta", "moneda", "cuenta_contable", "activa", "creado_en")


@admin.register(FondoCajaChica)
class FondoCajaChicaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "responsable", "monto_fijo", "saldo_actual", "cuenta_contable", "activo")


@admin.register(EgresoCajaChica)
class EgresoCajaChicaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "fondo", "concepto", "categoria_gasto", "monto", "repuesto")


@admin.register(ReposicionCajaChica)
class ReposicionCajaChicaAdmin(admin.ModelAdmin):
    list_display = ("codigo", "fondo", "fecha", "monto_repuesto", "banco_origen", "estado")


class LineaExtractoBancarioInline(admin.TabularInline):
    model = LineaExtractoBancario
    extra = 0


@admin.register(ExtractoBancario)
class ExtractoBancarioAdmin(admin.ModelAdmin):
    list_display = ("banco", "periodo_mes", "periodo_anio", "saldo_inicial_banco", "saldo_final_banco", "estado")
    inlines = [LineaExtractoBancarioInline]
