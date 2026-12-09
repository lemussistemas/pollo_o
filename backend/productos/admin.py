from django.contrib import admin

from .models import Categoria, PrecioCliente, Producto


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "activa", "pendiente_revision", "actualizado_en")
    list_filter = ("activa", "pendiente_revision")
    search_fields = ("nombre",)


class PrecioClienteInline(admin.TabularInline):
    model = PrecioCliente
    extra = 0
    autocomplete_fields = ("cliente",)


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = (
        "codigo",
        "nombre",
        "categoria",
        "categoria_sugerida",
        "categoria_confirmada",
        "unidad",
        "precio_base",
        "minima",
        "requiere_revision",
        "activo",
    )
    list_filter = ("unidad", "categoria", "categoria_confirmada", "requiere_revision", "activo", "controla_lote")
    search_fields = ("codigo", "nombre", "marca", "departamento")
    inlines = [PrecioClienteInline]
