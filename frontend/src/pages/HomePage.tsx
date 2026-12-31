import { useEffect, useState } from "react"
import { Link } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { CompanyBoard, fechaCorta, type Reporte } from "../components/CompanyBoard.tsx"
import { LiveOperationsPage } from "./LiveOperationsPage.tsx"

type AlertaSencilloGlobal = {
  turno_id: number
  punto_id: number
  punto_nombre: string
  total_alertas: number
  alertas: { denominacion: string; etiqueta: string; cantidad_actual: number; cantidad_minima: number }[]
}

type AlertaSarCai = {
  rango_id: number
  punto: string
  cai: string
  tipo: string
  severidad: "critica" | "advertencia" | string
  restantes: number
  dias_restantes: number
  mensaje: string
}

export function HomePage() {
  const { user, can } = useAuth()
  const seesCompany = can("reportes.finanzas") || can("reportes.operacion") || can("contabilidad.libros")
  const roleCode = user?.role?.code || ""
  const isGerenciaMain = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")
  const isGerenciaOrContabilidad = isGerenciaMain || roleCode === "contador"
  const [reporte, setReporte] = useState<Reporte | null>(null)
  const [nuevos, setNuevos] = useState(0)
  const [alertasCaja, setAlertasCaja] = useState<AlertaSencilloGlobal[]>([])
  const [alertasSar, setAlertasSar] = useState<AlertaSarCai[]>([])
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
    api<{ alertas_sar?: AlertaSarCai[] }>("/api/libros/resumen/")
      .then((data) => {
        if (!cancel) setAlertasSar(data.alertas_sar ?? [])
      })
      .catch(() => {})
    return () => {
      cancel = true
    }
  }, [isGerenciaOrContabilidad])

  if (isGerenciaMain) {
    return <LiveOperationsPage />
  }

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

      {alertasSar.length > 0 ? (
        <div
          role="alert"
          style={{
            border: `1px solid ${alertasSar.some((a) => a.severidad === "critica") ? "var(--alert-danger-border)" : "var(--alert-warning-border)"}`,
            background: alertasSar.some((a) => a.severidad === "critica")
              ? "var(--alert-danger-bg)"
              : "var(--alert-warning-bg)",
            color: alertasSar.some((a) => a.severidad === "critica") ? "var(--alert-danger-text)" : "var(--alert-warning-text)",
            borderRadius: "8px",
            padding: "0.75rem 1rem",
            marginBottom: "1rem",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.75rem",
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "grid", gap: "0.25rem" }}>
            <strong>Alertas SAR / CAI ({alertasSar.length})</strong>
            {alertasSar.map((a, idx) => (
              <span key={`${a.rango_id}-${a.tipo}-${idx}`}>{a.mensaje}</span>
            ))}
          </div>
          <Link to="/facturas" className="button button-quiet">
            Ir a Facturas / Rangos CAI
          </Link>
        </div>
      ) : null}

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
