import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { NavLink, Outlet, useLocation } from "react-router-dom"

import { api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { AlertsBell } from "./AlertsBell.tsx"
import { ConnectivityBadge, ConnectivityToast, useConnectivity } from "./ConnectivityStatus.tsx"
import { RouteErrorBoundary } from "./ErrorBoundary.tsx"
import { GerenciaApprovalGate } from "./GerenciaApprovalGate.tsx"
import { InstallPwaButton } from "./InstallPwaButton.tsx"

function NavIcon({ children }: { children: ReactNode }) {
  return (
    <span className="nav-icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        {children}
      </svg>
    </span>
  )
}

const ICONS = {
  day: (
    <>
      <rect width="7" height="9" x="3" y="3" rx="1" />
      <rect width="7" height="5" x="14" y="3" rx="1" />
      <rect width="7" height="9" x="14" y="12" rx="1" />
      <rect width="7" height="5" x="3" y="16" rx="1" />
    </>
  ),
  route: (
    <>
      <circle cx="6" cy="19" r="3" />
      <path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15" />
      <circle cx="18" cy="5" r="3" />
    </>
  ),
  invoices: (
    <>
      <path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z" />
      <path d="M8 7h8" />
      <path d="M8 11h8" />
      <path d="M8 15h5" />
    </>
  ),
  returnTrip: (
    <>
      <path d="M9 14 4 9l5-5" />
      <path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11" />
    </>
  ),
  dispatch: (
    <>
      <path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2" />
      <path d="M15 18H9" />
      <path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14" />
      <circle cx="17" cy="18" r="2" />
      <circle cx="7" cy="18" r="2" />
    </>
  ),
  loads: (
    <>
      <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
      <path d="m3.3 7 8.7 5 8.7-5" />
      <path d="M12 22V12" />
    </>
  ),
  warehouse: (
    <>
      <path d="M22 8.35V20a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8.35A2 2 0 0 1 3.26 6.5l8-3.2a2 2 0 0 1 1.48 0l8 3.2A2 2 0 0 1 22 8.35Z" />
      <path d="M6 18h12" />
      <path d="M6 14h12" />
    </>
  ),
  purchases: (
    <>
      <circle cx="8" cy="21" r="1" />
      <circle cx="19" cy="21" r="1" />
      <path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12" />
    </>
  ),
  cash: (
    <>
      <rect width="20" height="12" x="2" y="6" rx="2" />
      <circle cx="12" cy="12" r="2" />
      <path d="M6 12h.01M18 12h.01" />
    </>
  ),
  dailyClose: (
    <>
      <path d="M8 2v4" />
      <path d="M16 2v4" />
      <rect width="18" height="18" x="3" y="4" rx="2" />
      <path d="M3 10h18" />
      <path d="m9 16 2 2 4-4" />
    </>
  ),
  books: (
    <>
      <path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H19a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H6.5a1 1 0 0 1 0-5H20" />
    </>
  ),
  reports: (
    <>
      <path d="M3 3v18h18" />
      <path d="M18 17V9" />
      <path d="M13 17V5" />
      <path d="M8 17v-3" />
    </>
  ),
  products: (
    <>
      <path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z" />
      <circle cx="7.5" cy="7.5" r=".5" fill="currentColor" />
    </>
  ),
  clients: (
    <>
      <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </>
  ),
  equipment: (
    <>
      <rect width="14" height="20" x="5" y="2" rx="2" />
      <path d="M5 10h14" />
      <path d="M9 6h.01" />
      <path d="M9 14h.01" />
    </>
  ),
  help: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
      <path d="M12 17h.01" />
    </>
  ),
  alerts: (
    <>
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </>
  ),
  roles: (
    <>
      <path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" />
    </>
  ),
  users: (
    <>
      <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
      <circle cx="12" cy="7" r="4" />
    </>
  ),
  rrhh: (
    <>
      <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
      <path d="M16 3.13a4 4 0 0 1 0 7.75" />
    </>
  ),
  settings: (
    <>
      <line x1="4" x2="4" y1="21" y2="14" />
      <line x1="4" x2="4" y1="10" y2="3" />
      <line x1="12" x2="12" y1="21" y2="12" />
      <line x1="12" x2="12" y1="8" y2="3" />
      <line x1="20" x2="20" y1="21" y2="16" />
      <line x1="20" x2="20" y1="12" y2="3" />
      <line x1="2" x2="6" y1="14" y2="14" />
      <line x1="10" x2="14" y1="8" y2="8" />
      <line x1="18" x2="22" y1="16" y2="16" />
    </>
  ),
}

const SIDEBAR_COLLAPSED_KEY = "pollo:sidebar-collapsed"
const THEME_STORAGE_KEY = "deposito_theme"

type ThemeMode = "light" | "dark"

interface NavItem {
  to: string
  end?: boolean
  label: string
  subtitle: string
  icon: ReactNode
  badgeCount?: number
  badgeText?: string
  badgeTitle?: string
}

interface NavCategory {
  id: string
  label: string
  icon: ReactNode
  items: NavItem[]
}

function readSidebarCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1"
  } catch {
    return false
  }
}

function readThemeMode(): ThemeMode {
  try {
    return window.localStorage.getItem(THEME_STORAGE_KEY) === "dark" ? "dark" : "light"
  } catch {
    return "light"
  }
}

function isRouteActive(pathname: string, item: NavItem): boolean {
  if (item.end || item.to === "/") {
    return pathname === item.to
  }
  return pathname === item.to || pathname.startsWith(`${item.to}/`)
}

function ThemeToggleButton({
  theme,
  onToggle,
  compact = false,
}: {
  theme: ThemeMode
  onToggle: () => void
  compact?: boolean
}) {
  const isDark = theme === "dark"
  const label = isDark ? "Cambiar a modo claro" : "Cambiar a modo oscuro"
  return (
    <button
      type="button"
      className={compact ? "theme-toggle-btn theme-toggle-btn-compact" : "theme-toggle-btn"}
      onClick={onToggle}
      title={label}
      aria-label={label}
      aria-pressed={isDark}
    >
      {isDark ? (
        <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2" />
          <path d="M12 20v2" />
          <path d="m4.93 4.93 1.41 1.41" />
          <path d="m17.66 17.66 1.41 1.41" />
          <path d="M2 12h2" />
          <path d="M20 12h2" />
          <path d="m6.34 17.66-1.41 1.41" />
          <path d="m19.07 4.93-1.41 1.41" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
        </svg>
      )}
    </button>
  )
}

export function Shell() {
  const { user, logout, can } = useAuth()
  const location = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(readSidebarCollapsed)
  const [theme, setTheme] = useState<ThemeMode>(readThemeMode)
  const [pendientesBodega, setPendientesBodega] = useState(0)
  const [openCategoryId, setOpenCategoryId] = useState<string | null>(null)
  const [flyoutCoords, setFlyoutCoords] = useState<{ top: number; left: number; maxHeight: number }>({
    top: 120,
    left: 264,
    maxHeight: 500,
  })
  const closeTimerRef = useRef<number | null>(null)
  const triggerRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const connectivity = useConnectivity()

  useEffect(() => {
    try {
      window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, sidebarCollapsed ? "1" : "0")
    } catch {
      // Ignorar si localStorage no está disponible
    }
  }, [sidebarCollapsed])

  useEffect(() => {
    if (theme === "dark") {
      document.documentElement.setAttribute("data-theme", "dark")
    } else {
      document.documentElement.removeAttribute("data-theme")
    }
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme)
    } catch {
      // Ignorar si localStorage no está disponible
    }
  }, [theme])

  useEffect(() => {
    setMenuOpen(false)
    setOpenCategoryId(null)
  }, [location.pathname, location.search, location.hash])

  useEffect(() => {
    if (!menuOpen && !openCategoryId) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMenuOpen(false)
        setOpenCategoryId(null)
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [menuOpen, openCategoryId])

  useEffect(() => {
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current)
      }
    }
  }, [])

  const roleCode = user?.role?.code || ""
  const isAdmin = Boolean(user?.is_admin || roleCode === "admin")
  const isGerencia = roleCode === "gerencia" || isAdmin
  const seesUsers = can("usuarios.ver") || can("usuarios.gestionar")
  const seesClients = can("clientes.ver")
  const seesEquipment = seesClients || can("inventario.ingreso")
  const seesBooks = can("contabilidad.libros")
  const seesReports = can("reportes.operacion", "own") || can("reportes.finanzas") || seesBooks || isGerencia
  const seesRentabilidad = isGerencia || roleCode === "contador" || can("reportes.finanzas") || seesBooks
  const seesProducts = can("productos.ver")
  const seesWarehouse = can("inventario.ingreso") || isGerencia
  const seesLoads = can("distribucion.carga")
  const seesDispatch = can("distribucion.despacho")
  const seesReturn = can("distribucion.retorno") || isGerencia
  const seesInvoices = can("facturacion.pdv") || isGerencia
  const seesRoute = can("facturacion.ruta")
  const seesCompras = can("compras.ver") || isGerencia
  const seesCaja = can("caja.ver") || isGerencia || roleCode === "facturacion" || roleCode === "contador"
  const seesLiveOps = isGerencia || roleCode === "chequeo"
  const seesDailySummary = isGerencia || roleCode === "contador" || roleCode === "chequeo"

  const fetchPendientesBodega = useCallback(async () => {
    if (!seesWarehouse) return
    try {
      const res = await api<{ pendientes_count: number }>("/api/bodega/recepciones-pendientes/?solo_conteo=1")
      setPendientesBodega(res.pendientes_count || 0)
    } catch {
      // Silencioso en el menú lateral
    }
  }, [seesWarehouse])

  useEffect(() => {
    if (!seesWarehouse) return
    void fetchPendientesBodega()
    const onChanged = () => {
      void fetchPendientesBodega()
    }
    window.addEventListener("pollo:bodega-pendientes-changed", onChanged)
    const timer = window.setInterval(() => {
      void fetchPendientesBodega()
    }, 30000)
    return () => {
      window.removeEventListener("pollo:bodega-pendientes-changed", onChanged)
      window.clearInterval(timer)
    }
  }, [seesWarehouse, fetchPendientesBodega, location.pathname])

  const quickAccessItems = useMemo<NavItem[]>(() => {
    const items: NavItem[] = [
      {
        to: "/",
        end: true,
        label: isGerencia ? "Panel Gerencia" : "El día",
        subtitle: "Resumen operativo diario",
        icon: ICONS.day,
      },
    ]
    if (seesInvoices) {
      items.push({
        to: "/facturas",
        label: "Facturas",
        subtitle: "Punto de venta",
        icon: ICONS.invoices,
      })
    }
    if (seesWarehouse) {
      items.push({
        to: "/bodega",
        label: "Bodega",
        subtitle: "Stock y recepciones",
        icon: ICONS.warehouse,
        badgeCount: pendientesBodega > 0 ? pendientesBodega : undefined,
        badgeTitle:
          pendientesBodega > 0
            ? `${pendientesBodega} compra(s) pendiente(s) de comprobación física`
            : undefined,
      })
    }
    if (seesCaja) {
      items.push({
        to: "/caja",
        label: "Caja y CxC",
        subtitle: "Cobros y efectivo",
        icon: ICONS.cash,
      })
    }
    return items
  }, [isGerencia, seesInvoices, seesWarehouse, seesCaja, pendientesBodega])

  const areaCategories = useMemo<NavCategory[]>(() => {
    const ventasItems: NavItem[] = []
    if (seesInvoices) {
      ventasItems.push({ to: "/facturas", label: "Facturas", subtitle: "Punto de venta", icon: ICONS.invoices })
    }
    if (seesRoute) {
      ventasItems.push({ to: "/ruta", label: "En ruta", subtitle: "Cobros en calle", icon: ICONS.route })
    }
    if (seesDispatch) {
      ventasItems.push({ to: "/despacho", label: "Despacho", subtitle: "Salida de camiones", icon: ICONS.dispatch })
    }
    if (seesLoads) {
      ventasItems.push({ to: "/carga", label: "Carga", subtitle: "Preparación de pedidos", icon: ICONS.loads })
    }
    if (seesReturn) {
      ventasItems.push({ to: "/regreso", label: "Regreso", subtitle: "Liquidación de ruta", icon: ICONS.returnTrip })
    }

    const inventarioItems: NavItem[] = []
    if (seesWarehouse) {
      inventarioItems.push({
        to: "/bodega",
        label: "Bodega",
        subtitle: "Stock y recepciones",
        icon: ICONS.warehouse,
        badgeCount: pendientesBodega > 0 ? pendientesBodega : undefined,
        badgeTitle:
          pendientesBodega > 0
            ? `${pendientesBodega} compra(s) pendiente(s) de comprobación física`
            : undefined,
      })
    }
    if (seesCompras) {
      inventarioItems.push({ to: "/compras", label: "Compras y CxP", subtitle: "Proveedores y pagos", icon: ICONS.purchases })
    }
    if (seesProducts) {
      inventarioItems.push({ to: "/productos", label: "Productos", subtitle: "Catálogo y precios", icon: ICONS.products })
    }

    const dineroItems: NavItem[] = []
    if (seesCaja) {
      dineroItems.push({ to: "/caja", label: "Caja y CxC", subtitle: "Cobros y efectivo", icon: ICONS.cash })
    }
    if (seesDailySummary) {
      dineroItems.push({ to: "/cierre-dia", label: "Cierre del Día", subtitle: "Cuadre diario general", icon: ICONS.dailyClose })
    }
    if (seesBooks) {
      dineroItems.push({ to: "/libros", label: "Contabilidad y Libros", subtitle: "Libros y pólizas", icon: ICONS.books })
    }
    if (seesRentabilidad) {
      dineroItems.push({ to: "/rentabilidad", label: "Rentabilidad y Costos", subtitle: "Márgenes y utilidad", icon: ICONS.reports })
    }

    const catalogosAdminItems: NavItem[] = []
    if (seesClients) {
      catalogosAdminItems.push({ to: "/clientes", label: "Clientes", subtitle: "Cartera de clientes", icon: ICONS.clients })
    }
    if (isGerencia) {
      catalogosAdminItems.push({ to: "/activos-fijos", label: "Activos Fijos", subtitle: "Bienes y depreciación", icon: ICONS.equipment })
    }
    if (seesBooks || isGerencia) {
      catalogosAdminItems.push({ to: "/presupuestos", label: "Presupuestos", subtitle: "Control de gastos", icon: ICONS.books })
    }
    if (seesEquipment) {
      catalogosAdminItems.push({ to: "/equipo", label: "Equipo", subtitle: "Flota y congeladores", icon: ICONS.equipment })
    }
    if (seesReports) {
      catalogosAdminItems.push({ to: "/reportes", label: "Reportes", subtitle: "Informes y exportación", icon: ICONS.reports })
    }
    if (isGerencia || seesReports) {
      catalogosAdminItems.push({ to: "/analisis-rutas", label: "Análisis de Rutas", subtitle: "Rendimiento por ruta", icon: ICONS.route })
    }
    if (isGerencia) {
      catalogosAdminItems.push({ to: "/mantenimiento-flota", label: "Mantenimiento de Flota", subtitle: "Servicios de vehículos", icon: ICONS.equipment })
    }
    if (seesLiveOps) {
      catalogosAdminItems.push({ to: "/en-vivo", label: "En Vivo y Bitácora", subtitle: "Operación en vivo", icon: ICONS.reports })
    }
    if (isGerencia) {
      catalogosAdminItems.push({ to: "/rrhh", label: "Recursos Humanos", subtitle: "Personal y planilla", icon: ICONS.rrhh })
      catalogosAdminItems.push({ to: "/ajustes-rapidos", label: "Ajustes Rápidos", subtitle: "Configuración general", icon: ICONS.settings })
      catalogosAdminItems.push({ to: "/cargas-masivas", label: "Cargas Masivas", subtitle: "Importación de datos", icon: ICONS.loads })
    }
    catalogosAdminItems.push({ to: "/alertas", label: "Centro de Alertas", subtitle: "Avisos del sistema", icon: ICONS.alerts })
    catalogosAdminItems.push({ to: "/guias", label: "Guías de Ayuda", subtitle: "Manuales de uso", icon: ICONS.help, badgeText: "Guía" })
    catalogosAdminItems.push({ to: "/roles", label: "Roles", subtitle: "Permisos por rol", icon: ICONS.roles })
    if (seesUsers) {
      catalogosAdminItems.push({ to: "/usuarios", label: "Usuarios", subtitle: "Cuentas de acceso", icon: ICONS.users })
    }

    return [
      { id: "ventas", label: "Ventas y Ruta", icon: ICONS.route, items: ventasItems },
      { id: "inventario", label: "Inventario y Compras", icon: ICONS.warehouse, items: inventarioItems },
      { id: "dinero", label: "Dinero y Cierres", icon: ICONS.cash, items: dineroItems },
      { id: "admin", label: "Catálogos y Admin", icon: ICONS.settings, items: catalogosAdminItems },
    ].filter((cat) => cat.items.length > 0)
  }, [
    seesInvoices,
    seesRoute,
    seesDispatch,
    seesLoads,
    seesReturn,
    seesWarehouse,
    pendientesBodega,
    seesCompras,
    seesProducts,
    seesCaja,
    seesDailySummary,
    seesBooks,
    seesRentabilidad,
    seesClients,
    isGerencia,
    seesEquipment,
    seesReports,
    seesLiveOps,
    seesUsers,
  ])

  const cancelCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current)
      closeTimerRef.current = null
    }
  }, [])

  const scheduleCloseFlyout = useCallback(() => {
    cancelCloseTimer()
    closeTimerRef.current = window.setTimeout(() => {
      setOpenCategoryId(null)
    }, 150)
  }, [cancelCloseTimer])

  const isDesktopViewport = useCallback(() => {
    return typeof window !== "undefined" && window.matchMedia("(min-width: 1024px)").matches
  }, [])

  const openFlyoutFor = useCallback(
    (categoryId: string, itemCount: number) => {
      cancelCloseTimer()
      const btn = triggerRefs.current[categoryId]
      if (btn && isDesktopViewport()) {
        const rect = btn.getBoundingClientRect()
        const viewportH = window.innerHeight
        const estimatedRows = itemCount > 6 ? Math.ceil(itemCount / 2) : itemCount
        const estimatedHeight = Math.min(viewportH - 24, estimatedRows * 58 + 56)
        const maxTop = Math.max(12, viewportH - estimatedHeight - 12)
        const clampedTop = Math.max(12, Math.min(rect.top, maxTop))
        setFlyoutCoords({
          top: clampedTop,
          left: rect.right + 8,
          maxHeight: viewportH - 24,
        })
      }
      setOpenCategoryId(categoryId)
    },
    [cancelCloseTimer, isDesktopViewport],
  )

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"))
  }, [])

  const activeFlyoutCategory = useMemo(
    () => areaCategories.find((cat) => cat.id === openCategoryId && cat.items.length > 1) ?? null,
    [areaCategories, openCategoryId],
  )

  return (
    <div className={sidebarCollapsed ? "shell sidebar-collapsed" : "shell"}>
      {menuOpen ? (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setMenuOpen(false)}
        />
      ) : null}
      {sidebarCollapsed ? (
        <button
          type="button"
          className="sidebar-expand-tab"
          onClick={() => setSidebarCollapsed(false)}
          title="Mostrar menú"
          aria-label="Mostrar menú"
        >
          <span aria-hidden="true">›</span>
        </button>
      ) : null}
      <aside
        className={menuOpen ? "sidebar nav-open" : "sidebar"}
        aria-label="Navegación principal"
      >
        <div className="sidebar-head">
          <div className="brand">
            <div className="brand-logo-wrap">
              <img
                src="/logos/deposito-olanchito.jpg"
                alt="Depósito Olanchito"
                className="brand-logo-main"
              />
            </div>
            <button
              type="button"
              className="sidebar-collapse-btn"
              title="Ocultar menú"
              aria-label="Ocultar menú"
              onClick={() => setSidebarCollapsed(true)}
            >
              <span aria-hidden="true">‹</span>
            </button>
            <button
              type="button"
              className="menu-toggle"
              aria-expanded={menuOpen}
              aria-controls="modulos"
              aria-label="Cerrar menú"
              onClick={() => setMenuOpen(false)}
            >
              ✕ Cerrar
            </button>
          </div>
          <div className="brand-partners" aria-label="Marcas distribuidas">
            <span className="partner-chip">
              <img src="/logos/pollo-rey.jpg" alt="Pollo Rey" />
            </span>
            <span className="partner-chip">
              <img src="/logos/toledo.jpg" alt="Toledo" />
            </span>
          </div>
        </div>

        <nav
          id="modulos"
          className="nav nav-xp"
          aria-label="Módulos"
          onClick={(e) => {
            if ((e.target as HTMLElement).closest("a")) {
              setMenuOpen(false)
              setOpenCategoryId(null)
            }
          }}
        >
          <div className="nav-group">
            <p className="nav-label">Accesos rápidos</p>
            {quickAccessItems.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
              >
                <NavIcon>{item.icon}</NavIcon>
                <span className="nav-text">{item.label}</span>
                {item.badgeCount ? (
                  <span className="nav-badge-alert" title={item.badgeTitle}>
                    {item.badgeCount}
                  </span>
                ) : null}
              </NavLink>
            ))}
          </div>

          <div className="nav-group nav-areas-group">
            <p className="nav-label">Áreas</p>
            {areaCategories.map((category) => {
              const hasActiveChild = category.items.some((item) => isRouteActive(location.pathname, item))
              const isOpen = openCategoryId === category.id

              if (category.items.length === 1) {
                const onlyItem = category.items[0]
                return (
                  <NavLink
                    key={category.id}
                    to={onlyItem.to}
                    end={onlyItem.end}
                    className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
                  >
                    <NavIcon>{onlyItem.icon}</NavIcon>
                    <span className="nav-text">{onlyItem.label}</span>
                    {onlyItem.badgeCount ? (
                      <span className="nav-badge-alert" title={onlyItem.badgeTitle}>
                        {onlyItem.badgeCount}
                      </span>
                    ) : null}
                    {onlyItem.badgeText ? <span className="nav-badge-guide">{onlyItem.badgeText}</span> : null}
                  </NavLink>
                )
              }

              return (
                <div
                  key={category.id}
                  className={isOpen ? "nav-area-item is-open" : "nav-area-item"}
                  onMouseEnter={() => {
                    if (isDesktopViewport()) {
                      openFlyoutFor(category.id, category.items.length)
                    }
                  }}
                  onMouseLeave={() => {
                    if (isDesktopViewport()) {
                      scheduleCloseFlyout()
                    }
                  }}
                >
                  <button
                    ref={(el) => {
                      triggerRefs.current[category.id] = el
                    }}
                    type="button"
                    className={[
                      "nav-link",
                      "nav-area-trigger",
                      hasActiveChild ? "active" : "",
                      isOpen ? "is-open" : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    aria-expanded={isOpen}
                    aria-haspopup="menu"
                    onClick={() => {
                      if (isOpen) {
                        setOpenCategoryId(null)
                      } else {
                        openFlyoutFor(category.id, category.items.length)
                      }
                    }}
                  >
                    <NavIcon>{category.icon}</NavIcon>
                    <span className="nav-text">{category.label}</span>
                    <span className="nav-area-arrow" aria-hidden="true">
                      ▸
                    </span>
                  </button>

                  {isOpen ? (
                    <div className="nav-accordion-mobile" role="menu" aria-label={category.label}>
                      {category.items.map((item) => (
                        <NavLink
                          key={item.to}
                          to={item.to}
                          end={item.end}
                          className={({ isActive }) =>
                            isActive ? "nav-accordion-link active" : "nav-accordion-link"
                          }
                        >
                          <NavIcon>{item.icon}</NavIcon>
                          <span className="nav-accordion-copy">
                            <span className="nav-accordion-title">{item.label}</span>
                            <span className="nav-accordion-sub">{item.subtitle}</span>
                          </span>
                          {item.badgeCount ? (
                            <span className="nav-badge-alert" title={item.badgeTitle}>
                              {item.badgeCount}
                            </span>
                          ) : null}
                          {item.badgeText ? <span className="nav-badge-guide">{item.badgeText}</span> : null}
                        </NavLink>
                      ))}
                    </div>
                  ) : null}
                </div>
              )
            })}
          </div>
        </nav>

        <div className="sidebar-user">
          <p className="user-name">{user?.full_name}</p>
          <p className="user-role">{user?.role?.name ?? "Sin rol"}</p>
          <InstallPwaButton />
          <button type="button" className="button button-quiet" onClick={logout}>
            Cerrar sesión
          </button>
        </div>
      </aside>

      {activeFlyoutCategory ? (
        <div
          className={
            activeFlyoutCategory.items.length > 6
              ? "nav-flyout nav-flyout-wide"
              : "nav-flyout"
          }
          style={{
            top: `${flyoutCoords.top}px`,
            left: `${flyoutCoords.left}px`,
            maxHeight: `${flyoutCoords.maxHeight}px`,
          }}
          role="menu"
          aria-label={activeFlyoutCategory.label}
          onMouseEnter={cancelCloseTimer}
          onMouseLeave={scheduleCloseFlyout}
          onClick={(e) => {
            if ((e.target as HTMLElement).closest("a")) {
              setOpenCategoryId(null)
            }
          }}
        >
          <div className="nav-flyout-head">
            <span className="nav-flyout-head-title">{activeFlyoutCategory.label}</span>
            <span className="nav-flyout-head-count">{activeFlyoutCategory.items.length} módulos</span>
          </div>
          <div className="nav-flyout-grid">
            {activeFlyoutCategory.items.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                role="menuitem"
                className={({ isActive }) =>
                  isActive ? "nav-flyout-item active" : "nav-flyout-item"
                }
              >
                <span className="nav-flyout-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    {item.icon}
                  </svg>
                </span>
                <span className="nav-flyout-copy">
                  <span className="nav-flyout-title">
                    <span>{item.label}</span>
                    {item.badgeCount ? (
                      <span className="nav-badge-alert" title={item.badgeTitle}>
                        {item.badgeCount}
                      </span>
                    ) : null}
                    {item.badgeText ? <span className="nav-badge-guide">{item.badgeText}</span> : null}
                  </span>
                  <span className="nav-flyout-sub">{item.subtitle}</span>
                </span>
              </NavLink>
            ))}
          </div>
        </div>
      ) : null}

      <div className="shell-main">
        <header className="mobile-topbar">
          <button
            type="button"
            className="mobile-menu-btn"
            aria-expanded={menuOpen}
            aria-controls="modulos"
            aria-label="Abrir menú"
            onClick={() => setMenuOpen(true)}
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
              <line x1="3" y1="6" x2="21" y2="6" />
              <line x1="3" y1="12" x2="21" y2="12" />
              <line x1="3" y1="18" x2="21" y2="18" />
            </svg>
            <span>Menú</span>
          </button>
          <div className="mobile-topbar-brand">
            <img
              src="/logos/deposito-olanchito.jpg"
              alt="Depósito Olanchito"
              className="mobile-topbar-logo"
            />
            <span className="mobile-topbar-title">Depósito Olanchito</span>
          </div>
          <div className="mobile-topbar-actions">
            <ThemeToggleButton theme={theme} onToggle={toggleTheme} compact />
            <AlertsBell compact />
            <ConnectivityBadge state={connectivity} compact />
          </div>
        </header>
        <div className="desktop-topbar">
          <div className="desktop-topbar-user">
            <span>{user?.full_name}</span>
            <span className="muted">· {user?.role?.name ?? "Sin rol"}</span>
          </div>
          <div className="desktop-topbar-actions">
            <ThemeToggleButton theme={theme} onToggle={toggleTheme} />
            <AlertsBell />
          </div>
        </div>
        <main className="content">
          <RouteErrorBoundary>
            <Outlet />
          </RouteErrorBoundary>
        </main>
      </div>
      <ConnectivityToast state={connectivity} />
      <ConnectivityBadge state={connectivity} />
      <GerenciaApprovalGate />
    </div>
  )
}
