from django.contrib import admin

from .models import (
    Carga,
    CargaLinea,
    Despacho,
    DespachoLinea,
    GastoDirectoRuta,
    OrdenMantenimiento,
    PlanMantenimientoPreventivo,
    RegistroKilometraje,
    Retorno,
    RetornoLinea,
    Vehiculo,
)


class CargaLineaInline(admin.TabularInline):
    model = CargaLinea
    extra = 0


@admin.register(Vehiculo)
class VehiculoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "tipo", "vendedor", "activo")


class DespachoLineaInline(admin.TabularInline):
    model = DespachoLinea
    extra = 0


@admin.register(Despacho)
class DespachoAdmin(admin.ModelAdmin):
    list_display = ("carga", "punto", "creado_por")
    inlines = [DespachoLineaInline]


class RetornoLineaInline(admin.TabularInline):
    model = RetornoLinea
    extra = 0


@admin.register(Retorno)
class RetornoAdmin(admin.ModelAdmin):
    list_display = ("carga", "creado_por", "creado_en")
    inlines = [RetornoLineaInline]


@admin.register(Carga)
class CargaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "vehiculo", "creado_por")
    inlines = [CargaLineaInline]


@admin.register(RegistroKilometraje)
class RegistroKilometrajeAdmin(admin.ModelAdmin):
    list_display = ("vehiculo", "fecha", "kilometraje", "origen", "registrado_por")
    list_filter = ("origen", "vehiculo")


@admin.register(PlanMantenimientoPreventivo)
class PlanMantenimientoPreventivoAdmin(admin.ModelAdmin):
    list_display = ("vehiculo", "nombre_servicio", "proximo_km", "proxima_fecha", "activo")
    list_filter = ("activo", "vehiculo")


@admin.register(OrdenMantenimiento)
class OrdenMantenimientoAdmin(admin.ModelAdmin):
    list_display = ("id", "vehiculo", "tipo", "estado", "fecha_ingreso", "costo_total")
    list_filter = ("estado", "tipo", "vehiculo")


@admin.register(GastoDirectoRuta)
class GastoDirectoRutaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "tipo", "monto", "vehiculo", "ruta_codigo", "vendedor", "carga", "comprobante_ref")
    list_filter = ("tipo", "vehiculo", "ruta_codigo")
    search_fields = ("comprobante_ref", "observaciones", "ruta_codigo")
