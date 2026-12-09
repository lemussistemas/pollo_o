from django.urls import path

from .accounting import (
    BitacoraContableListView,
    PeriodoContableCerrarView,
    PeriodoContableListView,
    PeriodoContableReabrirView,
)
from .cierre_diario_views import CapturarAperturaDiaView, CierreResumenDiaView
from .views import (
    CierreListView,
    DocumentoExcelView,
    DocumentoListView,
    LibroResumenView,
    ProveedorListView,
    ReporteEmpresaView,
    VendedorReporteListView,
)

urlpatterns = [
    path("libros/resumen/", LibroResumenView.as_view(), name="libros-resumen"),
    path("reportes/empresa/", ReporteEmpresaView.as_view(), name="reportes-empresa"),
    path("libros/documentos/", DocumentoListView.as_view(), name="libros-documentos"),
    path("libros/documentos/excel/", DocumentoExcelView.as_view(), name="libros-documentos-excel"),
    path("libros/proveedores/", ProveedorListView.as_view(), name="libros-proveedores"),
    path("libros/vendedores/", VendedorReporteListView.as_view(), name="libros-vendedores"),
    path("libros/cierres/", CierreListView.as_view(), name="libros-cierres"),
    path("contabilidad/periodos/", PeriodoContableListView.as_view(), name="contabilidad-periodos"),
    path("contabilidad/periodos/cerrar/", PeriodoContableCerrarView.as_view(), name="contabilidad-periodos-cerrar"),
    path("contabilidad/periodos/<int:pk>/reabrir/", PeriodoContableReabrirView.as_view(), name="contabilidad-periodos-reabrir"),
    path("contabilidad/bitacora/", BitacoraContableListView.as_view(), name="contabilidad-bitacora"),
    path("contabilidad/cierre-dia/", CierreResumenDiaView.as_view(), name="contabilidad-cierre-dia"),
    path("contabilidad/cierre-dia/apertura/", CapturarAperturaDiaView.as_view(), name="contabilidad-cierre-dia-apertura"),
]
