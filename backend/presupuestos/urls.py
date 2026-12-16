from django.urls import path

from .views import (
    FlujoCajaProyectadoView,
    PresupuestoClonarView,
    PresupuestoComparativoView,
    PresupuestoDetailView,
    PresupuestoLineasBulkUpsertView,
    PresupuestoListCreateView,
)

urlpatterns = [
    path("presupuestos/", PresupuestoListCreateView.as_view(), name="presupuestos-list-create"),
    path("presupuestos/flujo-proyectado/", FlujoCajaProyectadoView.as_view(), name="presupuestos-flujo-proyectado"),
    path("presupuestos/<int:pk>/", PresupuestoDetailView.as_view(), name="presupuestos-detail"),
    path("presupuestos/<int:pk>/lineas/", PresupuestoLineasBulkUpsertView.as_view(), name="presupuestos-lineas"),
    path("presupuestos/<int:pk>/clonar/", PresupuestoClonarView.as_view(), name="presupuestos-clonar"),
    path("presupuestos/<int:pk>/comparativo/", PresupuestoComparativoView.as_view(), name="presupuestos-comparativo"),
]
