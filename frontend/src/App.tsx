import { Suspense, lazy } from "react"
import { Navigate, Route, Routes } from "react-router-dom"

import { useAuth } from "./auth/useAuth.ts"
import { ConnectivityStatus } from "./components/ConnectivityStatus.tsx"
import { RouteErrorBoundary } from "./components/ErrorBoundary.tsx"
import { Shell } from "./components/Shell.tsx"
import { BooksPage } from "./pages/BooksPage.tsx"
import { CashPage } from "./pages/CashPage.tsx"
import { DailySummaryPage } from "./pages/DailySummaryPage.tsx"
import { PurchasesPage } from "./pages/PurchasesPage.tsx"
import { WarehousePage } from "./pages/WarehousePage.tsx"
import { ClientsPage } from "./pages/ClientsPage.tsx"
import { DispatchPage } from "./pages/DispatchPage.tsx"
import { EquipmentPage } from "./pages/EquipmentPage.tsx"
import { LoadsPage } from "./pages/LoadsPage.tsx"
import { HomePage } from "./pages/HomePage.tsx"
import { HelpGuidesPage } from "./pages/HelpGuidesPage.tsx"
import { LiveOperationsPage } from "./pages/LiveOperationsPage.tsx"
import { ReportsPage } from "./pages/ReportsPage.tsx"
import { InvoicesPage } from "./pages/InvoicesPage.tsx"
import { LoginPage } from "./pages/LoginPage.tsx"
import { ProductsPage } from "./pages/ProductsPage.tsx"
import { QuickSettingsPage } from "./pages/QuickSettingsPage.tsx"
import { ReturnPage } from "./pages/ReturnPage.tsx"
import { RouteAnalysisPage } from "./pages/RouteAnalysisPage.tsx"
import { RouteInvoicePage } from "./pages/RouteInvoicePage.tsx"
import { RolesPage } from "./pages/RolesPage.tsx"
import { UsersPage } from "./pages/UsersPage.tsx"

const RrhhPage = lazy(() => import("./pages/RrhhPage.tsx").then((m) => ({ default: m.RrhhPage })))
const ActivosFijosPage = lazy(() =>
  import("./pages/ActivosFijosPage.tsx").then((m) => ({ default: m.ActivosFijosPage })),
)
const MantenimientoFlotaPage = lazy(() =>
  import("./pages/MantenimientoFlotaPage.tsx").then((m) => ({ default: m.MantenimientoFlotaPage })),
)
const PresupuestosPage = lazy(() =>
  import("./pages/PresupuestosPage.tsx").then((m) => ({ default: m.PresupuestosPage })),
)
const RentabilidadPage = lazy(() =>
  import("./pages/RentabilidadPage.tsx").then((m) => ({ default: m.RentabilidadPage })),
)
const CargasMasivasPage = lazy(() =>
  import("./pages/CargasMasivasPage.tsx").then((m) => ({ default: m.CargasMasivasPage })),
)
const AlertsCenterPage = lazy(() =>
  import("./pages/AlertsCenterPage.tsx").then((m) => ({ default: m.AlertsCenterPage })),
)

function RequireAuth() {
  const { user, ready } = useAuth()
  if (!ready) return <p className="boot">Cargando sesión…</p>
  if (!user) return <Navigate to="/login" replace />
  return <Shell />
}

function GuestOnly() {
  const { user, ready } = useAuth()
  if (!ready) return <p className="boot">Cargando sesión…</p>
  if (user) return <Navigate to="/" replace />
  return (
    <>
      <LoginPage />
      <ConnectivityStatus />
    </>
  )
}

export function App() {
  return (
    <RouteErrorBoundary>
      <Routes>
        <Route path="/login" element={<GuestOnly />} />
        <Route element={<RequireAuth />}>
          <Route path="/" element={<HomePage />} />
          <Route path="/roles" element={<RolesPage />} />
          <Route path="/usuarios" element={<UsersPage />} />
          <Route path="/clientes" element={<ClientsPage />} />
          <Route path="/equipo" element={<EquipmentPage />} />
            <Route path="/libros" element={<BooksPage />} />
            <Route path="/reportes" element={<ReportsPage />} />
            <Route path="/cierre-dia" element={<DailySummaryPage />} />
          <Route path="/productos" element={<ProductsPage />} />
          <Route path="/bodega" element={<WarehousePage />} />
          <Route path="/compras" element={<PurchasesPage />} />
          <Route path="/caja" element={<CashPage />} />
          <Route path="/carga" element={<LoadsPage />} />
          <Route path="/despacho" element={<DispatchPage />} />
          <Route path="/regreso" element={<ReturnPage />} />
          <Route path="/facturas" element={<InvoicesPage />} />
          <Route path="/ruta" element={<RouteInvoicePage />} />
          <Route path="/analisis-rutas" element={<RouteAnalysisPage />} />
          <Route path="/guias" element={<HelpGuidesPage />} />
          <Route path="/en-vivo" element={<LiveOperationsPage />} />
          <Route path="/ajustes-rapidos" element={<QuickSettingsPage />} />
          <Route
            path="/rrhh"
            element={
              <Suspense fallback={<p className="boot">Cargando Recursos Humanos…</p>}>
                <RrhhPage />
              </Suspense>
            }
          />
          <Route
            path="/activos-fijos"
            element={
              <Suspense fallback={<p className="boot">Cargando Activos Fijos…</p>}>
                <ActivosFijosPage />
              </Suspense>
            }
          />
          <Route
            path="/mantenimiento-flota"
            element={
              <Suspense fallback={<p className="boot">Cargando Mantenimiento de Flota…</p>}>
                <MantenimientoFlotaPage />
              </Suspense>
            }
          />
          <Route
            path="/presupuestos"
            element={
              <Suspense fallback={<p className="boot">Cargando Presupuestos…</p>}>
                <PresupuestosPage />
              </Suspense>
            }
          />
          <Route
            path="/rentabilidad"
            element={
              <Suspense fallback={<p className="boot">Cargando Rentabilidad y Costos…</p>}>
                <RentabilidadPage />
              </Suspense>
            }
          />
          <Route
            path="/cargas-masivas"
            element={
              <Suspense fallback={<p className="boot">Cargando Cargas Masivas…</p>}>
                <CargasMasivasPage />
              </Suspense>
            }
          />
          <Route
            path="/alertas"
            element={
              <Suspense fallback={<p className="boot">Cargando Centro de Alertas…</p>}>
                <AlertsCenterPage />
              </Suspense>
            }
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </RouteErrorBoundary>
  )
}
