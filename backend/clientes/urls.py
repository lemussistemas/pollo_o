from django.urls import path

from .views import (
    AsignacionEquipoView,
    ClienteAvisosView,
    ClienteDetailView,
    ClienteListCreateView,
    ClienteOpcionesView,
    ClienteVerificarTelefonoView,
    EquipoDetailView,
    EquipoListCreateView,
    SolicitudCreditoListCreateView,
    SolicitudCreditoResolverView,
)

urlpatterns = [
    path("equipo/", AsignacionEquipoView.as_view(), name="equipo-asignado"),
    path("clientes/opciones/", ClienteOpcionesView.as_view()),
    path("clientes/verificar-telefono/", ClienteVerificarTelefonoView.as_view()),
    path("clientes/avisos/", ClienteAvisosView.as_view()),
    path("clientes/creditos/solicitudes/", SolicitudCreditoListCreateView.as_view()),
    path("clientes/creditos/solicitudes/<int:pk>/resolver/", SolicitudCreditoResolverView.as_view()),
    path("clientes/", ClienteListCreateView.as_view()),
    path("clientes/<int:pk>/", ClienteDetailView.as_view()),
    path("clientes/<int:cliente_id>/equipos/", EquipoListCreateView.as_view()),
    path("clientes/<int:cliente_id>/equipos/<int:pk>/", EquipoDetailView.as_view()),
]
