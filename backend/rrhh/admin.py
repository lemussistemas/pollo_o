from django.contrib import admin

from .models import ConfiguracionRRHH, Empleado, Vacacion


@admin.register(ConfiguracionRRHH)
class ConfiguracionRRHHAdmin(admin.ModelAdmin):
    list_display = (
        "tope_cesantia_meses",
        "dias_alerta_vacaciones_anticipada",
        "dias_alerta_vacaciones_urgente",
        "dias_recordatorio_aniversario",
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
