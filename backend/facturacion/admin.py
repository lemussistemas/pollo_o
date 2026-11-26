from django.contrib import admin

from .models import Factura, FacturaLinea, NotaCredito, NotaCreditoLinea, Pago, RangoFiscal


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
