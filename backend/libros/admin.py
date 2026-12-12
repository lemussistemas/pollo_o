from django.contrib import admin

from .models import (
    BitacoraContable,
    CierreDiario,
    CompraMensual,
    CuentaContable,
    DocumentoVenta,
    EmpresaFiscal,
    PartidaContable,
    PartidaLinea,
    PeriodoContable,
    Proveedor,
    ReglaContable,
    VendedorReporte,
    VentaMensual,
)


class CompraMensualInline(admin.TabularInline):
    model = CompraMensual
    extra = 0


class VentaMensualInline(admin.TabularInline):
    model = VentaMensual
    extra = 0


@admin.register(EmpresaFiscal)
class EmpresaFiscalAdmin(admin.ModelAdmin):
    list_display = ("razon_social", "desde", "hasta")


@admin.register(DocumentoVenta)
class DocumentoVentaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "serie", "numero", "cliente", "condicion", "total", "estado")
    list_filter = ("caja", "condicion", "estado", "tipo")
    search_fields = ("cliente", "numero", "rtn", "serie")
    date_hierarchy = "fecha"


@admin.register(Proveedor)
class ProveedorAdmin(admin.ModelAdmin):
    inlines = [CompraMensualInline]


@admin.register(VendedorReporte)
class VendedorReporteAdmin(admin.ModelAdmin):
    inlines = [VentaMensualInline]


@admin.register(CierreDiario)
class CierreDiarioAdmin(admin.ModelAdmin):
    list_display = ("fecha", "numero", "factura_desde", "factura_hasta", "total")


@admin.register(PeriodoContable)
class PeriodoContableAdmin(admin.ModelAdmin):
    list_display = ("anio", "mes", "estado", "total_facturas", "total_ventas", "cerrado_por", "cerrado_en")
    list_filter = ("estado", "anio")


@admin.register(BitacoraContable)
class BitacoraContableAdmin(admin.ModelAdmin):
    list_display = ("fecha_hora", "usuario", "modulo", "accion", "referencia")
    list_filter = ("modulo", "accion")
    search_fields = ("referencia", "detalle")
    readonly_fields = (
        "fecha_hora",
        "usuario",
        "modulo",
        "accion",
        "referencia",
        "detalle",
        "datos_anteriores",
        "datos_nuevos",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PartidaLineaInline(admin.TabularInline):
    model = PartidaLinea
    extra = 0


@admin.register(CuentaContable)
class CuentaContableAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "tipo", "naturaleza", "es_movimiento", "activo")
    list_filter = ("tipo", "naturaleza", "es_movimiento", "activo")
    search_fields = ("codigo", "nombre")


@admin.register(ReglaContable)
class ReglaContableAdmin(admin.ModelAdmin):
    list_display = ("clave", "nombre", "categoria", "cuenta_debe", "cuenta_haber", "activo")
    list_filter = ("categoria", "activo")
    search_fields = ("clave", "nombre")


@admin.register(PartidaContable)
class PartidaContableAdmin(admin.ModelAdmin):
    list_display = ("numero", "fecha", "tipo", "estado", "concepto", "total_debe", "total_haber")
    list_filter = ("tipo", "estado", "origen_modulo")
    search_fields = ("numero", "concepto", "referencia", "clave_unica")
    inlines = [PartidaLineaInline]
