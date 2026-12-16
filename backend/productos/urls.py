from django.urls import path

from .views import (
    CategoriaDetailView,
    CategoriaListCreateView,
    NivelPrecioDetailView,
    NivelPrecioListView,
    PrecioDetailView,
    PrecioEspecialClienteDetailView,
    PrecioEspecialClienteListCreateView,
    PrecioListCreateView,
    ProductoConfirmarCategoriaView,
    ProductoDetailView,
    ProductoImportarConfirmarView,
    ProductoImportarVistaPreviaView,
    ProductoListCreateView,
    ProductoOpcionesView,
)

urlpatterns = [
    path("precios-especiales/", PrecioEspecialClienteListCreateView.as_view(), name="precios-especiales"),
    path("productos/opciones/", ProductoOpcionesView.as_view(), name="productos-opciones"),
    path("productos/precios-especiales/", PrecioEspecialClienteListCreateView.as_view(), name="productos-precios-especiales"),
    path("productos/precios-especiales/<int:pk>/", PrecioEspecialClienteDetailView.as_view(), name="productos-precio-especial-detail"),
    path("productos/niveles-precio/", NivelPrecioListView.as_view(), name="productos-niveles-precio"),
    path("productos/niveles-precio/<int:pk>/", NivelPrecioDetailView.as_view(), name="productos-nivel-precio-detail"),
    path("productos/categorias/", CategoriaListCreateView.as_view(), name="productos-categorias"),
    path("productos/categorias/<int:pk>/", CategoriaDetailView.as_view(), name="productos-categoria-detail"),
    path("productos/importar/vista-previa/", ProductoImportarVistaPreviaView.as_view(), name="productos-import-preview"),
    path("productos/importar/confirmar/", ProductoImportarConfirmarView.as_view(), name="productos-import-confirm"),
    path("productos/", ProductoListCreateView.as_view(), name="productos"),
    path("productos/<int:pk>/", ProductoDetailView.as_view(), name="producto-detail"),
    path(
        "productos/<int:pk>/confirmar-categoria/",
        ProductoConfirmarCategoriaView.as_view(),
        name="producto-confirmar-categoria",
    ),
    path("productos/<int:producto_id>/precios/", PrecioListCreateView.as_view(), name="producto-precios"),
    path(
        "productos/<int:producto_id>/precios/<int:pk>/",
        PrecioDetailView.as_view(),
        name="producto-precio-detail",
    ),
]
