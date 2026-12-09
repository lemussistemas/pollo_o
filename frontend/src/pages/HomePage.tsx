import { useEffect, useState } from "react"
import { Link } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { CompanyBoard, fechaCorta, type Reporte } from "../components/CompanyBoard.tsx"

type AlertaSencilloGlobal = {
  turno_id: number
  punto_id: number
  punto_nombre: string
  total_alertas: number
  alertas: { denominacion: string; etiqueta: string; cantidad_actual: number; cantidad_minima: number }[]
}

export function HomePage() {
  const { user, can } = useAuth()
  const seesCompany = can("reportes.finanzas") || can("reportes.operacion") || can("contabilidad.libros")
  const roleCode = user?.role?.code || ""
  const isGerenciaOrContabilidad = roleCode === "gerencia" || roleCode === "contador"
  const [reporte, setReporte] = useState<Reporte | null>(null)
  const [nuevos, setNuevos] = useState(0)
  const [alertasCaja, setAlertasCaja] = useState<AlertaSencilloGlobal[]>([])
  const [error, setError] = useState("")

  useEffect(() => {
    if (!seesCompany) return
    let cancel = false
    api<Reporte>("/api/reportes/empresa/")
      .then((data) => {
        if (!cancel) setReporte(data)
      })
      .catch((cause) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo cargar el día.")
      })
    return () => {
      cancel = true
    }
  }, [seesCompany])

  useEffect(() => {
    if (!can("clientes.ver")) return
    let cancel = false
    api<{ nuevos: number }>("/api/clientes/avisos/")
      .then((data) => {
        if (!cancel) setNuevos(data.nuevos)
      })
      .catch(() => {})
    return () => {
      cancel = true
    }
  }, [can])

  useEffect(() => {
    if (!isGerenciaOrContabilidad) return
    let cancel = false
    api<{ alertas: AlertaSencilloGlobal[] }>("/api/caja/alertas/")
      .then((data) => {
        if (!cancel) setAlertasCaja(data.alertas ?? [])
      })
      .catch(() => {})
    return () => {
      cancel = true
    }
  }, [isGerenciaOrContabilidad])

  const libro = reporte?.libro

  return (
    <div className="page report-page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Hoy</p>
          <h1>Hola, {user?.first_name || user?.username}.</h1>
          <p className="lede">
            {libro
              ? `${libro.razon_social} en ${libro.anio}${libro.hasta ? `, al ${fechaCorta(libro.hasta)}` : ""}.`
              : user?.role?.summary}
          </p>
        </div>
        <div className="role-card">
          <p className="eyebrow">Tu rol</p>
          <p className="role-card-name">{user?.role?.name}</p>
        </div>
      </header>

      {alertasCaja.length > 0 ? (
        <div className="low-change-banner" role="status" style={{ marginBottom: "1rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
            <strong>Alerta de Sencillo / Cambio Bajo en Cajas ({alertasCaja.length})</strong>
            <div style={{ display: "flex", gap: "0.45rem" }}>
              <Link to="/caja" className="button button-quiet">
                Ir a Caja y Billetes
              </Link>
              <Link to="/cierre-dia" className="button">
                Ver Cierre del Día
              </Link>
            </div>
          </div>
          <div style={{ display: "grid", gap: "0.4rem" }}>
            {alertasCaja.map((item) => (
              <div key={item.turno_id} style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                <strong>{item.punto_nombre}:</strong>
                <div className="low-change-chips">
                  {item.alertas.map((al) => (
                    <span key={al.denominacion} className="low-change-chip">
                      {al.etiqueta}: {al.cantidad_actual} (mín. {al.cantidad_minima})
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {nuevos > 0 ? (
        <p className="ok">
          Hay {nuevos} {nuevos === 1 ? "cliente nuevo" : "clientes nuevos"} esta semana.{" "}
          <Link to="/clientes?nuevos=1">Verlos</Link>
        </p>
      ) : null}

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}

      {reporte ? <CompanyBoard reporte={reporte} /> : null}
    </div>
  )
}
