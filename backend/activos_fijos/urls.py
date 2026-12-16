from django.urls import path

from .views import (
    ActivoFijoDetailView,
    ActivoFijoListCreateView,
    BajaActivoAprobarView,
    BajaActivoFijoListCreateView,
    BajaActivoRechazarView,
    CategoriaActivoDetailView,
    CategoriaActivoListCreateView,
    DepreciacionMensualListView,
    EjecutarDepreciacionMensualView,
    ResumenActivosFijosView,
)

urlpatterns = [
    path("activos-fijos/resumen/", ResumenActivosFijosView.as_view(), name="activos-fijos-resumen"),
    path("activos-fijos/categorias/", CategoriaActivoListCreateView.as_view(), name="activos-fijos-categorias"),
    path("activos-fijos/categorias/<int:pk>/", CategoriaActivoDetailView.as_view(), name="activos-fijos-categoria-detail"),
    path("activos-fijos/activos/", ActivoFijoListCreateView.as_view(), name="activos-fijos-list"),
    path("activos-fijos/activos/<int:pk>/", ActivoFijoDetailView.as_view(), name="activos-fijos-detail"),
    path("activos-fijos/depreciaciones/", DepreciacionMensualListView.as_view(), name="activos-fijos-depreciaciones"),
    path(
        "activos-fijos/depreciaciones/ejecutar/",
        EjecutarDepreciacionMensualView.as_view(),
        name="activos-fijos-depreciaciones-ejecutar",
    ),
    path("activos-fijos/bajas/", BajaActivoFijoListCreateView.as_view(), name="activos-fijos-bajas"),
    path("activos-fijos/bajas/<int:pk>/aprobar/", BajaActivoAprobarView.as_view(), name="activos-fijos-baja-aprobar"),
    path("activos-fijos/bajas/<int:pk>/rechazar/", BajaActivoRechazarView.as_view(), name="activos-fijos-baja-rechazar"),
]
