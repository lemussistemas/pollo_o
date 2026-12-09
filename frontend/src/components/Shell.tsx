import { useEffect, useState } from "react"
import { NavLink, Outlet, useLocation } from "react-router-dom"

import { useAuth } from "../auth/useAuth.ts"
import { GerenciaApprovalGate } from "./GerenciaApprovalGate.tsx"

export function Shell() {
  const { user, logout, can } = useAuth()
  const location = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)

  useEffect(() => {
    setMenuOpen(false)
  }, [location.pathname])
  const seesUsers = can("usuarios.ver") || can("usuarios.gestionar")
  const seesClients = can("clientes.ver")
  const seesEquipment = seesClients || can("inventario.ingreso")
  const seesBooks = can("contabilidad.libros")
  const seesReports = can("reportes.operacion") || can("reportes.finanzas") || seesBooks
  const seesProducts = can("productos.ver")
  const seesWarehouse = can("inventario.ingreso")
  const seesLoads = can("distribucion.carga")
  const seesDispatch = can("distribucion.despacho")
  const seesReturn = can("distribucion.retorno")
  const seesInvoices = can("facturacion.pdv")
  const seesRoute = can("facturacion.ruta")
  const roleCode = user?.role?.code || ""
  const seesDailySummary = roleCode === "gerencia" || roleCode === "contador"

  return (
    <div className="shell">
      <aside className={menuOpen ? "sidebar nav-open" : "sidebar"}>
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
            className="menu-toggle"
            aria-expanded={menuOpen}
            aria-controls="modulos"
            onClick={() => setMenuOpen((open) => !open)}
          >
            {menuOpen ? "Cerrar" : "Menú"}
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
        <nav id="modulos" className="nav" aria-label="Módulos">
          <div className="nav-group">
            <p className="nav-label">Operación</p>
            <NavLink to="/" end className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
              El día
            </NavLink>
            {seesRoute ? (
              <NavLink to="/ruta" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                En ruta
              </NavLink>
            ) : null}
            {seesInvoices ? (
              <NavLink to="/facturas" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Facturas
              </NavLink>
            ) : null}
            {seesReturn ? (
              <NavLink to="/regreso" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Regreso
              </NavLink>
            ) : null}
            {seesDispatch ? (
              <NavLink to="/despacho" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Despacho
              </NavLink>
            ) : null}
            {seesLoads ? (
              <NavLink to="/carga" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Carga
              </NavLink>
            ) : null}
            {seesWarehouse ? (
              <>
                <NavLink to="/bodega" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Bodega
                </NavLink>
                <NavLink to="/compras" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Compras y CxP
                </NavLink>
              </>
            ) : null}
            {seesInvoices || seesBooks ? (
              <NavLink to="/caja" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Caja y CxC
              </NavLink>
            ) : null}
          </div>
          {seesProducts || seesEquipment || seesClients ? (
            <div className="nav-group">
              <p className="nav-label">Comercial</p>
              {seesProducts ? (
                <NavLink to="/productos" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Productos
                </NavLink>
              ) : null}
              {seesEquipment ? (
                <NavLink to="/equipo" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Equipo
                </NavLink>
              ) : null}
              {seesClients ? (
                <NavLink to="/clientes" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Clientes
                </NavLink>
              ) : null}
            </div>
          ) : null}
          {seesBooks || seesReports || seesDailySummary ? (
            <div className="nav-group">
              <p className="nav-label">Contabilidad</p>
              {seesDailySummary ? (
                <NavLink to="/cierre-dia" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Cierre y Resumen del Día
                </NavLink>
              ) : null}
              {seesBooks ? (
                <NavLink to="/libros" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Libros
                </NavLink>
              ) : null}
              {seesReports ? (
                <NavLink to="/reportes" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                  Reportes
                </NavLink>
              ) : null}
            </div>
          ) : null}
          <div className="nav-group">
            <p className="nav-label">Acceso</p>
            <NavLink to="/roles" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
              Roles
            </NavLink>
            {seesUsers ? (
              <NavLink to="/usuarios" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Usuarios
              </NavLink>
            ) : null}
          </div>
        </nav>
        <div className="sidebar-user">
          <p className="user-name">{user?.full_name}</p>
          <p className="user-role">{user?.role?.name ?? "Sin rol"}</p>
          <button type="button" className="button button-quiet" onClick={logout}>
            Cerrar sesión
          </button>
        </div>
      </aside>
      <main className="content">
        <Outlet />
      </main>
      <GerenciaApprovalGate />
    </div>
  )
}
