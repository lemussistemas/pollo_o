from django.urls import path

from .views import (
    ConfiguracionRRHHView,
    DashboardRRHHView,
    EmpleadoDetailView,
    EmpleadoListCreateView,
    VacacionDetailView,
    VacacionListCreateView,
)

urlpatterns = [
    path("rrhh/dashboard/", DashboardRRHHView.as_view(), name="rrhh-dashboard"),
    path("rrhh/configuracion/", ConfiguracionRRHHView.as_view(), name="rrhh-configuracion"),
    path("rrhh/empleados/", EmpleadoListCreateView.as_view(), name="rrhh-empleados"),
    path("rrhh/empleados/<int:pk>/", EmpleadoDetailView.as_view(), name="rrhh-empleado-detail"),
    path("rrhh/vacaciones/", VacacionListCreateView.as_view(), name="rrhh-vacaciones"),
    path("rrhh/vacaciones/<int:pk>/", VacacionDetailView.as_view(), name="rrhh-vacacion-detail"),
]
