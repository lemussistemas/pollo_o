from django.urls import path

from .views import (
    ConfiguracionRRHHView,
    DashboardRRHHView,
    EmpleadoDetailView,
    EmpleadoListCreateView,
    NovedadPlanillaDetailView,
    NovedadPlanillaListCreateView,
    PlanillaAprobarView,
    PlanillaDetailView,
    PlanillaGenerarView,
    PlanillaListView,
    PlanillaPagarView,
    PlanillaPreviewView,
    PrestacionesAnualesPreviewView,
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
    path("rrhh/novedades/", NovedadPlanillaListCreateView.as_view(), name="rrhh-novedades"),
    path("rrhh/novedades/<int:pk>/", NovedadPlanillaDetailView.as_view(), name="rrhh-novedad-detail"),
    path("rrhh/planillas/", PlanillaListView.as_view(), name="rrhh-planillas"),
    path("rrhh/planillas/preview/", PlanillaPreviewView.as_view(), name="rrhh-planilla-preview"),
    path("rrhh/planillas/generar/", PlanillaGenerarView.as_view(), name="rrhh-planilla-generar"),
    path("rrhh/planillas/<int:pk>/", PlanillaDetailView.as_view(), name="rrhh-planilla-detail"),
    path("rrhh/planillas/<int:pk>/aprobar/", PlanillaAprobarView.as_view(), name="rrhh-planilla-aprobar"),
    path("rrhh/planillas/<int:pk>/pagar/", PlanillaPagarView.as_view(), name="rrhh-planilla-pagar"),
    path("rrhh/prestaciones/preview/", PrestacionesAnualesPreviewView.as_view(), name="rrhh-prestaciones-preview"),
]
