import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import type { Vehiculo } from "../types.ts"

type Linea = {
  id: number
  producto_nombre: string
  unidad: string
  lote: string
  fecha_vencimiento: string | null
  cantidad: string
  despachado: string
  vendido: string
  pendiente: string
  regresado: string | null
  danado: string | null
}

type Dia = {
  vehiculos: Vehiculo[]
  carga: { id: number; vehiculo_nombre: string; fecha: string; lineas: Linea[] } | null
  retorno: { id: number; nota: string } | null
}

function hoy() {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, "0")
  const day = String(now.getDate()).padStart(2, "0")
  return `${now.getFullYear()}-${month}-${day}`
}

function fecha(value: string | null) {
  if (!value) return ""
  const [year, month, day] = value.slice(0, 10).split("-")
  return `${day}/${month}/${year}`
}

function cantidad(value: string, unidad: string) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return value
  return `${amount.toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unidad === "libra" ? "lb" : "und"}`
}

function limpio(value: string) {
  const amount = Number(value)
  return Number.isNaN(amount) ? value : String(amount)
}

export function ReturnPage() {
  const { can } = useAuth()
  const canClose = can("distribucion.retorno", "operate")
  const [day, setDay] = useState(hoy)
  const [vehicleId, setVehicleId] = useState("")
  const [dia, setDia] = useState<Dia | null>(null)
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (!can("distribucion.retorno")) return
    let cancel = false
    const params = new URLSearchParams()
    if (vehicleId) params.set("vehiculo", vehicleId)
    if (day) params.set("fecha", day)
    const query = params.toString()
    api<Dia>(`/api/distribucion/retornos/${query ? `?${query}` : ""}`)
      .then((data) => {
        if (cancel) return
        setDia(data)
        setVehicleId((current) => current || (data.vehiculos[0] ? String(data.vehiculos[0].id) : ""))
        if (data.carga && !data.retorno) {
          const next: Record<string, string> = {}
          for (const line of data.carga.lineas) next[String(line.id)] = limpio(line.pendiente)
          setAmounts(next)
        }
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo leer el regreso.")
      })
    return () => {
      cancel = true
    }
  }, [can, vehicleId, day, revision])

  if (!can("distribucion.retorno")) return <Navigate to="/" replace />

  const carga = dia?.carga ?? null
  const cerrado = Boolean(dia?.retorno)
  const lineas = carga?.lineas ?? []

  function danadoDe(line: Linea) {
    if (cerrado) return line.danado
    const typed = Number(amounts[String(line.id)] ?? "")
    const pending = Number(line.pendiente)
    if (Number.isNaN(typed) || Number.isNaN(pending)) return null
    return String(pending - typed)
  }

  const invalido = lineas.some((line) => {
    const typed = Number(amounts[String(line.id)] ?? "")
    const pending = Number(line.pendiente)
    return Number.isNaN(typed) || typed < 0 || typed > pending
  })

  async function close(event: FormEvent) {
    event.preventDefault()
    if (!carga || cerrado) return
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>("/api/distribucion/retornos/", {
        method: "POST",
        body: JSON.stringify({
          carga_id: carga.id,
          lineas: lineas.map((line) => ({
            linea_id: line.id,
            regresado: amounts[String(line.id)] ?? "0",
          })),
        }),
      })
      setDia(saved)
      setNotice("El camión cuadró. Lo que regresó en buen estado volvió a bodega y lo dañado salió del inventario.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cerrar el regreso.")
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Distribución</p>
          <h1>Regreso a bodega</h1>
          <p className="lede">
            Se cuenta lo que sigue en el vehículo. Lo que llega en buen estado entra otra vez a bodega. Lo que viene
            dañado sale del inventario. Cargado, despachado, regresado y dañado tienen que cuadrar.
          </p>
        </div>
      </header>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? <p className="ok">{notice}</p> : null}
      <form className="filters">
        <label>
          Vehículo
          <select value={vehicleId} onChange={(event) => setVehicleId(event.target.value)}>
            {(dia?.vehiculos ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.nombre}
              </option>
            ))}
          </select>
        </label>
        <label>
          Fecha
          <input type="date" value={day} onChange={(event) => setDay(event.target.value)} />
        </label>
      </form>
      <form onSubmit={close}>
        <div className="table-wrap">
          <table>
            <caption>{carga ? carga.vehiculo_nombre : "Sin carga"}</caption>
            <thead>
              <tr>
                <th>Producto</th>
                <th className="money">Cargado</th>
                <th className="money">Despachado</th>
                <th className="money">Vendido</th>
                <th className="money">En el vehículo</th>
                <th className="money">Regresó</th>
                <th className="money">Dañado</th>
              </tr>
            </thead>
            <tbody>
              {lineas.map((line) => {
                const damaged = danadoDe(line)
                const bad = damaged !== null && Number(damaged) < 0
                return (
                  <tr key={line.id}>
                    <td>
                      {line.producto_nombre}
                      <span className="perm-help">
                        {line.lote || "Sin lote"}
                        {line.fecha_vencimiento ? ` · vence ${fecha(line.fecha_vencimiento)}` : ""}
                      </span>
                    </td>
                    <td className="money">{cantidad(line.cantidad, line.unidad)}</td>
                    <td className="money">{cantidad(line.despachado, line.unidad)}</td>
                    <td className="money">{cantidad(line.vendido, line.unidad)}</td>
                    <td className="money">{cantidad(line.pendiente, line.unidad)}</td>
                    <td className="money">
                      {cerrado || !canClose ? (
                        cantidad(line.regresado ?? "0", line.unidad)
                      ) : (
                        <input
                          className="count-input"
                          inputMode="decimal"
                          aria-label={`Regresó ${line.producto_nombre}`}
                          value={amounts[String(line.id)] ?? ""}
                          onChange={(event) =>
                            setAmounts((current) => ({ ...current, [String(line.id)]: event.target.value }))
                          }
                        />
                      )}
                    </td>
                    <td className="money">{bad || damaged === null ? "—" : cantidad(damaged, line.unidad)}</td>
                  </tr>
                )
              })}
              {!carga ? (
                <tr>
                  <td colSpan={7}>Este vehículo no tiene carga en esa fecha.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {canClose && carga && !cerrado ? (
          <p className="form-actions">
            <button type="submit" className="button" disabled={lineas.length === 0 || invalido}>
              Cerrar el regreso
            </button>
          </p>
        ) : null}
        {cerrado ? <p className="ok">Esta carga ya regresó y quedó cuadrada.</p> : null}
      </form>
    </div>
  )
}
