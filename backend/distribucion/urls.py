from django.urls import path

from .liquidacion_views import (
    CargaLiquidarView,
    GerenciaPendientesView,
    LiquidacionDecidirView,
)
from .views import (
    AprobarChequeoSalidaView,
    CargaDecidirSalidaView,
    CargaLineaCreateView,
    CargaListCreateView,
    ChequeosResumenView,
    DespachoListCreateView,
    RetornoListCreateView,
    RutaDetailView,
    RutaListCreateView,
    VehiculoDetailView,
    VehiculoListView,
    VehiculoMantenimientoView,
    VehiculoRestablecerView,
)
from .views_workflow import (
    CargaFinalizarRutaView,
    EncargoGerenciaEstadoView,
    EncargoGerenciaListCreateView,
    HistorialTransicionListView,
    SolicitudCargaChequearSalidaView,
    SolicitudCargaDecidirView,
    SolicitudCargaListCreateView,
)

urlpatterns = [
    path("distribucion/vehiculos/", VehiculoListView.as_view(), name="vehiculos"),
    path("distribucion/vehiculos/<int:pk>/", VehiculoDetailView.as_view(), name="vehiculo-detail"),
    path("distribucion/vehiculos/<int:pk>/restablecer/", VehiculoRestablecerView.as_view(), name="vehiculo-restablecer"),
    path("distribucion/vehiculos/<int:pk>/mantenimiento/", VehiculoMantenimientoView.as_view(), name="vehiculo-mantenimiento"),
    path("distribucion/rutas/", RutaListCreateView.as_view(), name="distribucion-rutas"),
    path("distribucion/rutas/<int:pk>/", RutaDetailView.as_view(), name="distribucion-ruta-detail"),
    path("distribucion/chequeos/", ChequeosResumenView.as_view(), name="distribucion-chequeos"),
    path("distribucion/cargas/", CargaListCreateView.as_view(), name="cargas"),
    path("distribucion/cargas/<int:carga_id>/lineas/", CargaLineaCreateView.as_view(), name="carga-lineas"),
    path("distribucion/cargas/<int:carga_id>/aprobar-salida/", AprobarChequeoSalidaView.as_view(), name="carga-aprobar-salida"),
    path("distribucion/cargas/<int:carga_id>/decidir-salida/", CargaDecidirSalidaView.as_view(), name="carga-decidir-salida"),
    path("distribucion/cargas/<int:carga_id>/finalizar-ruta/", CargaFinalizarRutaView.as_view(), name="carga-finalizar-ruta"),
    path("distribucion/cargas/<int:carga_id>/liquidar/", CargaLiquidarView.as_view(), name="carga-liquidar"),
    path("distribucion/liquidaciones/<int:pk>/decidir/", LiquidacionDecidirView.as_view(), name="liquidacion-decidir"),
    path("gerencia/pendientes/", GerenciaPendientesView.as_view(), name="gerencia-pendientes"),
    path("distribucion/solicitudes/", SolicitudCargaListCreateView.as_view(), name="distribucion-solicitudes"),
    path("distribucion/solicitudes/<int:pk>/decidir/", SolicitudCargaDecidirView.as_view(), name="distribucion-solicitud-decidir"),
    path(
        "distribucion/solicitudes/<int:pk>/chequear-salida/",
        SolicitudCargaChequearSalidaView.as_view(),
        name="distribucion-solicitud-chequear-salida",
    ),
    path("distribucion/encargos/", EncargoGerenciaListCreateView.as_view(), name="distribucion-encargos"),
    path("distribucion/encargos/<int:pk>/estado/", EncargoGerenciaEstadoView.as_view(), name="distribucion-encargo-estado"),
    path("distribucion/historial/", HistorialTransicionListView.as_view(), name="distribucion-historial"),
    path("distribucion/despachos/", DespachoListCreateView.as_view(), name="despachos"),
    path("distribucion/retornos/", RetornoListCreateView.as_view(), name="retornos"),
]
