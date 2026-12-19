import { useEffect, useState } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { CategorySalesReport } from "../components/CategorySalesReport.tsx"
import { CompanyBoard, fechaCorta, type Reporte } from "../components/CompanyBoard.tsx"
import { EquipmentBoard } from "./EquipmentPage.tsx"

export function ReportsPage() {
  const { can } = useAuth()
  const allowed = can("reportes.finanzas") || can("reportes.operacion", "own") || can("contabilidad.libros")
  const [anio, setAnio] = useState("")
  const [reporte, setReporte] = useState<Reporte | null>(null)
  const [error, setError] = useState("")
  const [section, setSection] = useState<"categorias" | "empresa" | "equipo">("categorias")
  const seesEquipment = can("clientes.ver") || can("inventario.ingreso")

  useEffect(() => {
    if (!allowed) return
    let cancel = false
    const query = anio ? `?anio=${anio}` : ""
    api<Reporte>(`/api/reportes/empresa/${query}`)
      .then((data) => {
        if (!cancel) setReporte(data)
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo leer el reporte.")
      })
    return () => {
      cancel = true
    }
  }, [allowed, anio])

  if (!allowed) return <Navigate to="/" replace />

  const libro = reporte?.libro

  return (
    <div className="page report-page">
      <nav className="account-tabs" aria-label="Reportes">
        <button
          type="button"
          className={section === "categorias" ? "active" : ""}
          onClick={() => setSection("categorias")}
        >
          Ventas por categoría
        </button>
        <button type="button" className={section === "empresa" ? "active" : ""} onClick={() => setSection("empresa")}>
          Empresa
        </button>
        {seesEquipment ? (
          <button type="button" className={section === "equipo" ? "active" : ""} onClick={() => setSection("equipo")}>
            Equipo
          </button>
        ) : null}
      </nav>
      {section === "categorias" ? (
        <CategorySalesReport />
      ) : section === "equipo" && seesEquipment ? (
        <EquipmentBoard />
      ) : (
        <>
          <header className="page-head">
            <div>
              <p className="eyebrow">Reportes</p>
              <h1>{libro ? libro.razon_social : "Cómo va la ruta"}</h1>
              <p className="lede">
                {libro
                  ? `Ventas vigentes de ${libro.anio}${libro.hasta ? `, al ${fechaCorta(libro.hasta)}` : ""}.`
                  : "Tus facturas vigentes, lo cobrado y lo que sigue pendiente."}
              </p>
            </div>
            {libro && libro.anios.length > 1 ? (
              <label>
                Año
                <select value={anio || String(libro.anio ?? "")} onChange={(event) => setAnio(event.target.value)}>
                  {libro.anios.map((year) => (
                    <option key={year} value={year}>
                      {year}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </header>
          {error ? (
            <p className="notice" role="alert">
              {error}
            </p>
          ) : null}
          {reporte ? <CompanyBoard reporte={reporte} /> : null}
        </>
      )}
    </div>
  )
}
