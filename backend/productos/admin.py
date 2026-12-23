from django.contrib import admin

from .models import Categoria, PrecioCliente, PrecioEspecialCliente, Producto, ProductoCodigoBarra, ReglaCodigoPesoVariable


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
        "precio_minimo",
        "minima",
        "requiere_revision",
        "activo",
    )
    list_filter = ("unidad", "categoria", "categoria_confirmada", "requiere_revision", "activo", "controla_lote")
    search_fields = ("codigo", "nombre", "marca", "departamento")
    inlines = [PrecioClienteInline]


@admin.register(PrecioEspecialCliente)
class PrecioEspecialClienteAdmin(admin.ModelAdmin):
    list_display = ("cliente", "producto", "precio_especial", "activo", "autorizado_bajo_minimo", "actualizado_por", "actualizado_en")
    list_filter = ("activo", "autorizado_bajo_minimo")
    search_fields = ("cliente__nombre", "cliente__codigo", "producto__nombre", "producto__codigo")


@admin.register(ProductoCodigoBarra)
class ProductoCodigoBarraAdmin(admin.ModelAdmin):
    list_display = ("codigo", "producto", "tipo_empaque", "factor_conversion", "es_principal", "activo", "creado_en")
    list_filter = ("tipo_empaque", "es_principal", "activo")
    search_fields = ("codigo", "producto__nombre", "producto__codigo")


@admin.register(ReglaCodigoPesoVariable)
class ReglaCodigoPesoVariableAdmin(admin.ModelAdmin):
    list_display = ("nombre", "producto", "prefijo", "longitud_total", "peso_inicio", "peso_longitud", "peso_decimales", "activo")
    list_filter = ("activo",)
    search_fields = ("nombre", "prefijo", "producto__nombre", "producto__codigo")
