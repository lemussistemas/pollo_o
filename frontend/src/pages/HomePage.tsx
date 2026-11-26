import { useEffect, useState } from "react"
import { Link } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { CompanyBoard, fechaCorta, type Reporte } from "../components/CompanyBoard.tsx"

export function HomePage() {
  const { user, can } = useAuth()
  const seesCompany = can("reportes.finanzas") || can("reportes.operacion") || can("contabilidad.libros")
  const [reporte, setReporte] = useState<Reporte | null>(null)
  const [nuevos, setNuevos] = useState(0)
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
