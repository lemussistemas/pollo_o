import { useEffect, useState } from "react"
import { NavLink, Outlet, useLocation } from "react-router-dom"

import { useAuth } from "../auth/useAuth.ts"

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

  return (
    <div className="shell">
      <aside className={menuOpen ? "sidebar nav-open" : "sidebar"}>
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 32 24">
              <path fill="currentColor" d="M2 16h4l3-8 4 7 3-9 3 9 4-7 3 8h4v3H2v-3zm1 5h26v3H3z" />
            </svg>
          </span>
          <div className="brand-copy">
            <p className="brand-kicker">Depósito Olanchito</p>
            <p className="brand-name">
              <span className="brand-pollo">Pollo</span> <span className="brand-rey">Rey</span>
            </p>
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
              <NavLink to="/bodega" className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
                Bodega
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
          {seesBooks || seesReports ? (
            <div className="nav-group">
              <p className="nav-label">Contabilidad</p>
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
    </div>
  )
}
