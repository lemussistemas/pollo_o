from django.urls import path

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
]
