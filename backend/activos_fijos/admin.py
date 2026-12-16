from django.contrib import admin

from .models import ActivoFijo, BajaActivoFijo, CategoriaActivo, DepreciacionMensual


@admin.register(CategoriaActivo)
class CategoriaActivoAdmin(admin.ModelAdmin):
    list_display = (
        "nombre",
        "vida_util_meses",
        "valor_residual_porcentaje",
        "cuenta_activo",
        "cuenta_depreciacion_acumulada",
        "cuenta_gasto_depreciacion",
        "activo",
    )
    search_fields = ("nombre",)
    list_filter = ("activo",)


@admin.register(ActivoFijo)
class ActivoFijoAdmin(admin.ModelAdmin):
    list_display = (
        "codigo",
        "nombre",
        "categoria",
        "fecha_adquisicion",
        "costo_adquisicion",
        "depreciacion_acumulada",
        "valor_en_libros",
        "estado",
    )
    search_fields = ("codigo", "nombre", "ubicacion", "responsable")
    list_filter = ("estado", "categoria")


@admin.register(DepreciacionMensual)
class DepreciacionMensualAdmin(admin.ModelAdmin):
    list_display = ("activo", "anio", "mes", "monto_depreciado", "partida_contable", "creado_en")
    list_filter = ("anio", "mes")
    search_fields = ("activo__codigo", "activo__nombre")


@admin.register(BajaActivoFijo)
class BajaActivoFijoAdmin(admin.ModelAdmin):
    list_display = ("activo", "fecha", "valor_venta", "ganancia_perdida", "estado", "aprobado_por")
    list_filter = ("estado", "fecha")
    search_fields = ("activo__codigo", "activo__nombre", "motivo")
