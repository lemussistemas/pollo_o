from django.contrib import admin

from .models import ConfiguracionRRHH, Empleado, NovedadPlanilla, Planilla, PlanillaDetalle, Vacacion


@admin.register(ConfiguracionRRHH)
class ConfiguracionRRHHAdmin(admin.ModelAdmin):
    list_display = (
        "tope_cesantia_meses",
        "ihss_techo_salarial",
        "ihss_tasa_laboral",
        "rap_tasa_laboral",
        "infop_tasa_patronal",
        "actualizado_en",
    )


@admin.register(Empleado)
class EmpleadoAdmin(admin.ModelAdmin):
    list_display = ("nombre_completo", "identidad", "puesto", "sueldo_base", "fecha_ingreso", "activo")
    list_filter = ("activo", "puesto")
    search_fields = ("nombre_completo", "identidad", "puesto")


@admin.register(Vacacion)
class VacacionAdmin(admin.ModelAdmin):
    list_display = ("empleado", "periodo_anio", "fecha_inicio", "fecha_fin", "dias_tomados", "estado")
    list_filter = ("estado", "periodo_anio")
    search_fields = ("empleado__nombre_completo", "empleado__identidad")


@admin.register(NovedadPlanilla)
class NovedadPlanillaAdmin(admin.ModelAdmin):
    list_display = ("empleado", "periodo", "fecha", "tipo", "cantidad_horas", "monto", "planilla")
    list_filter = ("tipo", "periodo")
    search_fields = ("empleado__nombre_completo", "observaciones")


class PlanillaDetalleInline(admin.TabularInline):
    model = PlanillaDetalle
    extra = 0


@admin.register(Planilla)
class PlanillaAdmin(admin.ModelAdmin):
    list_display = ("codigo", "tipo", "fecha_inicio", "fecha_fin", "estado", "total_neto_pagar", "partida_contable")
    list_filter = ("tipo", "estado")
    search_fields = ("codigo", "descripcion")
    inlines = [PlanillaDetalleInline]
