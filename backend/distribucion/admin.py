from django.contrib import admin

from .models import Carga, CargaLinea, Despacho, DespachoLinea, Retorno, RetornoLinea, Vehiculo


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
