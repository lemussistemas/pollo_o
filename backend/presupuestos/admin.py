from django.contrib import admin

from .models import PresupuestoAnual, PresupuestoLinea


class PresupuestoLineaInline(admin.TabularInline):
    model = PresupuestoLinea
    extra = 0


@admin.register(PresupuestoAnual)
class PresupuestoAnualAdmin(admin.ModelAdmin):
    list_display = ("anio", "nombre", "version", "estado", "creado_por", "aprobado_por")
    list_filter = ("anio", "estado")
    inlines = [PresupuestoLineaInline]


@admin.register(PresupuestoLinea)
class PresupuestoLineaAdmin(admin.ModelAdmin):
    list_display = ("presupuesto", "cuenta_contable", "mes", "monto_presupuestado")
    list_filter = ("mes", "presupuesto")
