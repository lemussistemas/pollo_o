from django.urls import path

from .compras_views import (
    BodegaConfirmarRecepcionView,
    BodegaRecepcionesPendientesView,
    CompraAnalizarFacturaView,
    CompraListCreateView,
    CxPAbonoCreateView,
    CxPListView,
    ProveedorDetailView,
    ProveedorListCreateView,
    SolicitudAjusteCreateView,
    SolicitudAjusteDecidirView,
    SolicitudReabastecimientoDecidirView,
    SolicitudReabastecimientoListCreateView,
    TrasladoAPuntoView,
    TrasladoUbicacionView,
    UbicacionListView,
)
from .views import (
    BodegaOpcionesView,
    ExistenciaDetailView,
    ExistenciaListView,
    MermasDanadosView,
    MovimientoListCreateView,
)

urlpatterns = [
    path("bodega/opciones/", BodegaOpcionesView.as_view(), name="bodega-opciones"),
    path("bodega/existencias/", ExistenciaListView.as_view(), name="bodega-existencias"),
    path("bodega/existencias/<int:pk>/", ExistenciaDetailView.as_view(), name="bodega-existencia-detail"),
    path("bodega/movimientos/", MovimientoListCreateView.as_view(), name="bodega-movimientos"),
    path("bodega/mermas-danados/", MermasDanadosView.as_view(), name="bodega-mermas-danados"),
    path("ubicaciones/", UbicacionListView.as_view(), name="ubicaciones"),
    path("bodega/traslados/", TrasladoUbicacionView.as_view(), name="bodega-traslados"),
    path("bodega/traslado-punto/", TrasladoAPuntoView.as_view(), name="bodega-traslado-punto"),
    path("bodega/ajustes-solicitud/", SolicitudAjusteCreateView.as_view(), name="bodega-ajuste-solicitud"),
    path("bodega/ajustes-solicitud/<int:pk>/decidir/", SolicitudAjusteDecidirView.as_view(), name="bodega-ajuste-decidir"),
    path("bodega/reabastecimientos/", SolicitudReabastecimientoListCreateView.as_view(), name="bodega-reabastecimientos"),
    path(
        "bodega/reabastecimientos/<int:pk>/decidir/",
        SolicitudReabastecimientoDecidirView.as_view(),
        name="bodega-reabastecimiento-decidir",
    ),
    path("bodega/recepciones-pendientes/", BodegaRecepcionesPendientesView.as_view(), name="bodega-recepciones-pendientes"),
    path(
        "bodega/recepciones-pendientes/<int:compra_id>/confirmar/",
        BodegaConfirmarRecepcionView.as_view(),
        name="bodega-confirmar-recepcion",
    ),
    path("proveedores/", ProveedorListCreateView.as_view(), name="proveedores"),
    path("proveedores/<int:pk>/", ProveedorDetailView.as_view(), name="proveedor-detail"),
    path("compras/", CompraListCreateView.as_view(), name="compras"),
    path("compras/analizar-factura/", CompraAnalizarFacturaView.as_view(), name="compras-analizar-factura"),
    path("cxp/", CxPListView.as_view(), name="cxp-list"),
    path("cxp/<int:compra_id>/abonos/", CxPAbonoCreateView.as_view(), name="cxp-abono"),
]
