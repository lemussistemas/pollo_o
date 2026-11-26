from django.urls import path

from .views import (
    FacturaAbonoView,
    FacturaAnularView,
    FacturaListCreateView,
    NotaCreditoView,
    RangoFiscalView,
    RutaAbonoView,
    RutaAnularView,
    RutaFacturaView,
)

urlpatterns = [
    path("facturacion/facturas/", FacturaListCreateView.as_view(), name="facturas"),
    path("facturacion/rangos/", RangoFiscalView.as_view(), name="rangos-fiscales"),
    path("facturacion/facturas/<int:factura_id>/abonos/", FacturaAbonoView.as_view(), name="factura-abono"),
    path("facturacion/facturas/<int:factura_id>/anular/", FacturaAnularView.as_view(), name="factura-anular"),
    path("facturacion/facturas/<int:factura_id>/notas/", NotaCreditoView.as_view(), name="factura-nota"),
    path("facturacion/ruta/", RutaFacturaView.as_view(), name="facturas-ruta"),
    path("facturacion/ruta/<int:factura_id>/abonos/", RutaAbonoView.as_view(), name="factura-ruta-abono"),
    path("facturacion/ruta/<int:factura_id>/anular/", RutaAnularView.as_view(), name="factura-ruta-anular"),
]
