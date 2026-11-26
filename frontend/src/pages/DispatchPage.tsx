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
  pendiente: string
}

type Dia = {
  vehiculos: Vehiculo[]
  puntos: { id: number; code: string; name: string }[]
  carga: { id: number; vehiculo_nombre: string; fecha: string; lineas: Linea[] } | null
  despachos: {
    id: number
    punto: { id: number; name: string }
    lineas: { id: number; producto_nombre: string; lote: string; unidad: string; cantidad: string }[]
  }[]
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

export function DispatchPage() {
  const { can } = useAuth()
  const canSend = can("distribucion.despacho", "operate")
  const [day, setDay] = useState(hoy)
  const [vehicleId, setVehicleId] = useState("")
  const [dia, setDia] = useState<Dia | null>(null)
  const [puntoId, setPuntoId] = useState("")
  const [lineaId, setLineaId] = useState("")
  const [amount, setAmount] = useState("")
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (!can("distribucion.despacho")) return
    let cancel = false
    const params = new URLSearchParams()
    if (vehicleId) params.set("vehiculo", vehicleId)
    if (day) params.set("fecha", day)
    const query = params.toString()
    api<Dia>(`/api/distribucion/despachos/${query ? `?${query}` : ""}`)
      .then((data) => {
        if (cancel) return
        setDia(data)
        setVehicleId((current) => current || (data.vehiculos[0] ? String(data.vehiculos[0].id) : ""))
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo leer el despacho.")
      })
    return () => {
      cancel = true
    }
  }, [can, vehicleId, day, revision])

  if (!can("distribucion.despacho")) return <Navigate to="/" replace />

  const pendientes = (dia?.carga?.lineas ?? []).filter((line) => Number(line.pendiente) > 0)

  async function send(event: FormEvent) {
    event.preventDefault()
    if (!dia?.carga) return
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>("/api/distribucion/despachos/", {
        method: "POST",
        body: JSON.stringify({
          carga_id: dia.carga.id,
          punto_id: Number(puntoId),
          linea_id: Number(lineaId),
          cantidad: amount,
        }),
      })
      setDia(saved)
      setAmount("")
      setNotice("El producto quedó despachado a ese punto.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo despachar.")
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Distribución</p>
          <h1>Despacho a puntos</h1>
          <p className="lede">
            La carga del vehículo se reparte entre Ruta foránea, Pulperías, Bodegas, Sala de ventas y OPL. Solo se
            puede enviar lo que todavía va en el vehículo.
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
      <div className={canSend && dia?.carga ? "users-layout" : "users-layout single"}>
        <section>
          <div className="table-wrap">
            <table>
              <caption>{dia?.carga ? dia.carga.vehiculo_nombre : "Sin carga"}</caption>
              <thead>
                <tr>
                  <th>Producto</th>
                  <th>Lote</th>
                  <th className="money">Cargado</th>
                  <th className="money">Pendiente</th>
                </tr>
              </thead>
              <tbody>
                {(dia?.carga?.lineas ?? []).map((line) => (
                  <tr key={line.id}>
                    <td>
                      {line.producto_nombre}
                      <span className="perm-help">{line.lote || "Sin lote"}{line.fecha_vencimiento ? ` · vence ${fecha(line.fecha_vencimiento)}` : ""}</span>
                    </td>
                    <td>{line.lote || "—"}</td>
                    <td className="money">{cantidad(line.cantidad, line.unidad)}</td>
                    <td className="money">{cantidad(line.pendiente, line.unidad)}</td>
                  </tr>
                ))}
                {!dia?.carga ? (
                  <tr>
                    <td colSpan={4}>Este vehículo no tiene carga en esa fecha.</td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          {(dia?.despachos ?? []).map((item) => (
            <div key={item.id} className="table-wrap stack-table">
              <table>
                <caption>{item.punto.name}</caption>
                <tbody>
                  {item.lineas.map((line) => (
                    <tr key={line.id}>
                      <td>
                        {line.producto_nombre}
                        {line.lote ? <span className="perm-help">{line.lote}</span> : null}
                      </td>
                      <td className="money">{cantidad(line.cantidad, line.unidad)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </section>
        {canSend && dia?.carga ? (
          <form className="user-form" onSubmit={send}>
            <h2>Enviar a un punto</h2>
            <label>
              Punto
              <select required value={puntoId} onChange={(event) => setPuntoId(event.target.value)}>
                <option value="">Elige un punto</option>
                {(dia.puntos ?? []).map((point) => (
                  <option key={point.id} value={point.id}>
                    {point.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              En el vehículo
              <select required value={lineaId} onChange={(event) => setLineaId(event.target.value)}>
                <option value="">Elige un producto</option>
                {pendientes.map((line) => (
                  <option key={line.id} value={line.id}>
                    {line.producto_nombre}
                    {line.lote ? ` · ${line.lote}` : ""} · pendiente {cantidad(line.pendiente, line.unidad)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Cantidad
              <input required inputMode="decimal" value={amount} onChange={(event) => setAmount(event.target.value)} placeholder="0" />
            </label>
            <button type="submit" className="button" disabled={pendientes.length === 0}>
              Despachar
            </button>
          </form>
        ) : null}
      </div>
    </div>
  )
}
