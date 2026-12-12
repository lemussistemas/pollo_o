from django.urls import path

from .caja_cxc_views import (
    CajaAlertasView,
    CxCListView,
    TurnoCajaCambioView,
    TurnoCajaCerrarView,
    TurnoCajaEgresoView,
    TurnoCajaListCreateView,
    UmbralDenominacionView,
    VouchersClientesView,
    VouchersProveedoresView,
)
from .reports import ReporteVentasCategoriasExcelView, ReporteVentasCategoriasView
from .views import (
    ConsumidorFinalView,
    FacturaAbonoView,
    FacturaAnularView,
    FacturaHistoricoView,
    FacturaListCreateView,
    NotaCreditoView,
    RangoFiscalView,
    RutaAbonoView,
    RutaAnularView,
    RutaFacturaView,
)

urlpatterns = [
    path("facturacion/historico/", FacturaHistoricoView.as_view(), name="facturas-historico"),
    path("facturacion/facturas/", FacturaListCreateView.as_view(), name="facturas"),
    path("facturacion/consumidor-final/", ConsumidorFinalView.as_view(), name="facturas-consumidor-final"),
    path("facturacion/rangos/", RangoFiscalView.as_view(), name="rangos-fiscales"),
    path("facturacion/facturas/<int:factura_id>/abonos/", FacturaAbonoView.as_view(), name="factura-abono"),
    path("facturacion/facturas/<int:factura_id>/anular/", FacturaAnularView.as_view(), name="factura-anular"),
    path("facturacion/facturas/<int:factura_id>/notas/", NotaCreditoView.as_view(), name="factura-nota"),
    path("facturacion/ruta/", RutaFacturaView.as_view(), name="facturas-ruta"),
    path("facturacion/ruta/<int:factura_id>/abonos/", RutaAbonoView.as_view(), name="factura-ruta-abono"),
    path("facturacion/ruta/<int:factura_id>/anular/", RutaAnularView.as_view(), name="factura-ruta-anular"),
    path("caja/turnos/", TurnoCajaListCreateView.as_view(), name="caja-turnos"),
    path("caja/turnos/<int:pk>/egresos/", TurnoCajaEgresoView.as_view(), name="caja-turno-egreso"),
    path("caja/turnos/<int:pk>/cambio/", TurnoCajaCambioView.as_view(), name="caja-turno-cambio"),
    path("caja/turnos/<int:pk>/cerrar/", TurnoCajaCerrarView.as_view(), name="caja-turno-cerrar"),
    path("caja/umbrales/", UmbralDenominacionView.as_view(), name="caja-umbrales"),
    path("caja/alertas/", CajaAlertasView.as_view(), name="caja-alertas"),
    path("caja/vouchers-clientes/", VouchersClientesView.as_view(), name="caja-vouchers-clientes"),
    path("caja/vouchers-clientes/<int:pago_id>/", VouchersClientesView.as_view(), name="caja-vouchers-clientes-detail"),
    path("caja/vouchers-proveedores/", VouchersProveedoresView.as_view(), name="caja-vouchers-proveedores"),
    path("caja/vouchers-proveedores/<int:pago_id>/", VouchersProveedoresView.as_view(), name="caja-vouchers-proveedores-detail"),
    path("cxc/", CxCListView.as_view(), name="cxc-list"),
    path("reportes/categorias/", ReporteVentasCategoriasView.as_view(), name="reportes-categorias"),
    path("reportes/categorias/excel/", ReporteVentasCategoriasExcelView.as_view(), name="reportes-categorias-excel"),
]
