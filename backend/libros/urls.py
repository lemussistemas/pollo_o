from django.urls import path

from .accounting import (
    BitacoraContableListView,
    PeriodoContableAbrirView,
    PeriodoContableCerrarView,
    PeriodoContableListView,
    PeriodoContableReabrirView,
)
from .cierre_diario_views import CapturarAperturaDiaView, CierreResumenDiaView
from .contabilidad_views import (
    BalanceGeneralView,
    BalanzaComprobacionView,
    CuentaContableDetailView,
    CuentaContableListCreateView,
    EstadoResultadosView,
    LibroComprasSarView,
    LibroMayorView,
    LibroVentasSarView,
    PartidaContableAnularView,
    PartidaContableListCreateView,
    ReglaContableListView,
    ReglaContableUpdateView,
)
from .kardex_views import (
    KardexValorizadoCsvView,
    KardexValorizadoExcelView,
    KardexValorizadoListView,
)
from .respaldo_cierre_views import RespaldoContableZipView
from .importaciones_views import (
    ImportacionEjecutarView,
    ImportacionHistorialView,
    ImportacionPlantillaView,
    ImportacionValidarView,
)
from .rentabilidad_views import (
    RentabilidadImpactoMermasView,
    RentabilidadPorClienteView,
    RentabilidadPorProductoView,
    RentabilidadPorPuntoVentaView,
    RentabilidadPorRutaView,
    RentabilidadResumenView,
)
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
    path("contabilidad/periodos/abrir/", PeriodoContableAbrirView.as_view(), name="contabilidad-periodos-abrir"),
    path("contabilidad/periodos/cerrar/", PeriodoContableCerrarView.as_view(), name="contabilidad-periodos-cerrar"),
    path("contabilidad/periodos/<int:pk>/reabrir/", PeriodoContableReabrirView.as_view(), name="contabilidad-periodos-reabrir"),
    path("contabilidad/bitacora/", BitacoraContableListView.as_view(), name="contabilidad-bitacora"),
    path("contabilidad/kardex/", KardexValorizadoListView.as_view(), name="contabilidad-kardex"),
    path("contabilidad/kardex/excel/", KardexValorizadoExcelView.as_view(), name="contabilidad-kardex-excel"),
    path("contabilidad/kardex/csv/", KardexValorizadoCsvView.as_view(), name="contabilidad-kardex-csv"),
    path("contabilidad/cierre-dia/", CierreResumenDiaView.as_view(), name="contabilidad-cierre-dia"),
    path("contabilidad/cierre-dia/apertura/", CapturarAperturaDiaView.as_view(), name="contabilidad-cierre-dia-apertura"),
    path("cierre-dia/respaldo-contable/", RespaldoContableZipView.as_view(), name="cierre-dia-respaldo-contable"),
    path("contabilidad/catalogo/", CuentaContableListCreateView.as_view(), name="contabilidad-catalogo"),
    path("contabilidad/catalogo/<int:pk>/", CuentaContableDetailView.as_view(), name="contabilidad-catalogo-detail"),
    path("contabilidad/reglas/", ReglaContableListView.as_view(), name="contabilidad-reglas"),
    path("contabilidad/reglas/<int:pk>/", ReglaContableUpdateView.as_view(), name="contabilidad-reglas-detail"),
    path("contabilidad/partidas/", PartidaContableListCreateView.as_view(), name="contabilidad-partidas"),
    path("contabilidad/partidas/<int:pk>/anular/", PartidaContableAnularView.as_view(), name="contabilidad-partidas-anular"),
    path("contabilidad/libro-diario/", PartidaContableListCreateView.as_view(), name="contabilidad-libro-diario"),
    path("contabilidad/libro-mayor/", LibroMayorView.as_view(), name="contabilidad-libro-mayor"),
    path("contabilidad/balanza/", BalanzaComprobacionView.as_view(), name="contabilidad-balanza"),
    path("contabilidad/estado-resultados/", EstadoResultadosView.as_view(), name="contabilidad-estado-resultados"),
    path("contabilidad/balance-general/", BalanceGeneralView.as_view(), name="contabilidad-balance-general"),
    path("contabilidad/libro-ventas-sar/", LibroVentasSarView.as_view(), name="contabilidad-libro-ventas-sar"),
    path("contabilidad/libro-compras-sar/", LibroComprasSarView.as_view(), name="contabilidad-libro-compras-sar"),
    path("rentabilidad/resumen/", RentabilidadResumenView.as_view(), name="rentabilidad-resumen"),
    path("rentabilidad/por-producto/", RentabilidadPorProductoView.as_view(), name="rentabilidad-por-producto"),
    path("rentabilidad/por-cliente/", RentabilidadPorClienteView.as_view(), name="rentabilidad-por-cliente"),
    path("rentabilidad/por-ruta/", RentabilidadPorRutaView.as_view(), name="rentabilidad-por-ruta"),
    path("rentabilidad/por-punto-venta/", RentabilidadPorPuntoVentaView.as_view(), name="rentabilidad-por-punto-venta"),
    path("rentabilidad/impacto-mermas/", RentabilidadImpactoMermasView.as_view(), name="rentabilidad-impacto-mermas"),
    path("importaciones/plantilla/<str:tipo>/", ImportacionPlantillaView.as_view(), name="importaciones-plantilla"),
    path("importaciones/validar/", ImportacionValidarView.as_view(), name="importaciones-validar"),
    path("importaciones/ejecutar/", ImportacionEjecutarView.as_view(), name="importaciones-ejecutar"),
    path("importaciones/historial/", ImportacionHistorialView.as_view(), name="importaciones-historial"),
]
