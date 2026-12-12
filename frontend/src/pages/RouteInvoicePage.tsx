import type { AnularCompensarPayload } from "../components/AnularCompensarModal.tsx"
import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { InvoiceSheet } from "../components/InvoiceSheet.tsx"
import type { Documento } from "../components/InvoiceSheet.tsx"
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
  precio: string | null
}

type Dia = {
  vehiculos: Vehiculo[]
  clientes: {
    id: number
    nombre: string
    credito_habilitado: boolean
    limite_credito: string | null
    credito_usado: string
  }[]
  carga: { id: number; vehiculo_nombre: string; fecha: string; lineas: Linea[] } | null
  facturas: Documento[]
  facturas_recientes?: Documento[]
  cargas_recientes?: {
    id: number
    vehiculo_id: number
    vehiculo_nombre: string
    fecha: string
    estado: string
    tiene_retorno: boolean
  }[]
  regreso: boolean
  empresa: string
  factura_id?: number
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

function lempiras(value: string | number) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return String(value)
  return amount.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function cantidad(value: string, unidad: string) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return value
  return `${amount.toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unidad === "libra" ? "lb" : "und"}`
}

export function RouteInvoicePage() {
  const { can } = useAuth()
  const canSell = can("facturacion.ruta", "own")
  // Por defecto vacío para mostrar siempre la última carga y facturas recientes sin bloquear por fecha
  const [day, setDay] = useState("")
  const [vehicleId, setVehicleId] = useState("")
  const [clienteId, setClienteId] = useState("")
  const [dia, setDia] = useState<Dia | null>(null)
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const [efectivo, setEfectivo] = useState("")
  const [transferencia, setTransferencia] = useState("")
  const [llevaCai, setLlevaCai] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (!can("facturacion.ruta")) return
    let cancel = false
    const params = new URLSearchParams()
    if (vehicleId) params.set("vehiculo", vehicleId)
    if (day) params.set("fecha", day)
    if (clienteId) params.set("cliente", clienteId)
    const query = params.toString()
    api<Dia>(`/api/facturacion/ruta/${query ? `?${query}` : ""}`)
      .then((data) => {
        if (cancel) return
        setDia(data)
        setVehicleId((current) => current || (data.vehiculos[0] ? String(data.vehiculos[0].id) : ""))
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo leer la ruta.")
      })
    return () => {
      cancel = true
    }
  }, [can, vehicleId, day, clienteId, revision])

  if (!can("facturacion.ruta")) return <Navigate to="/" replace />

  const cliente = (dia?.clientes ?? []).find((item) => String(item.id) === clienteId) ?? null
  const lineas = dia?.carga?.lineas ?? []
  const total = lineas.reduce((sum, line) => {
    const qty = Number(amounts[String(line.id)] || "0")
    const price = Number(line.precio ?? "NaN")
    if (!qty || Number.isNaN(price)) return sum
    return sum + Math.round(qty * price * 100) / 100
  }, 0)
  const pagado = (Number(efectivo) || 0) + (Number(transferencia) || 0)
  const saldo = Math.round((total - pagado) * 100) / 100
  const disponible = cliente?.credito_habilitado
    ? Math.round((Number(cliente.limite_credito ?? "0") - Number(cliente.credito_usado ?? "0")) * 100) / 100
    : 0

  async function save(event: FormEvent) {
    event.preventDefault()
    setError("")
    setNotice("")
    const elegidas = lineas
      .filter((line) => Number(amounts[String(line.id)] || "0") > 0)
      .map((line) => ({ carga_linea_id: line.id, cantidad: amounts[String(line.id)] }))
    if (elegidas.length === 0) {
      setError("Indica una cantidad.")
      return
    }
    const pagos = []
    if (Number(efectivo) > 0) pagos.push({ forma: "efectivo", monto: efectivo })
    if (Number(transferencia) > 0) pagos.push({ forma: "transferencia", monto: transferencia })
    try {
      const saved = await api<Dia>("/api/facturacion/ruta/", {
        method: "POST",
        body: JSON.stringify({
          cliente_id: Number(clienteId),
          fecha: day || dia?.carga?.fecha || hoy(),
          lleva_cai: llevaCai,
          lineas: elegidas,
          pagos,
        }),
      })
      setDia(saved)
      setAmounts({})
      setEfectivo("")
      setTransferencia("")
      setLlevaCai(false)
      const issued = saved.facturas.find((item) => item.id === saved.factura_id)
      setNotice(issued ? `Quedó ${issued.codigo} por ${lempiras(issued.total)}.` : "La factura quedó registrada.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo facturar.")
    }
  }

  async function anular(facturaId: number, payload: AnularCompensarPayload) {
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>(`/api/facturacion/ruta/${facturaId}/anular/`, {
        method: "POST",
        body: JSON.stringify(payload),
      })
      setDia(saved)
      setNotice("La factura quedó anulada y el producto volvió al vehículo.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo anular.")
    }
  }

  async function abonar(facturaId: number, forma: string, monto: string, referencia: string) {
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>(`/api/facturacion/ruta/${facturaId}/abonos/`, {
        method: "POST",
        body: JSON.stringify({ forma, monto, referencia }),
      })
      setDia(saved)
      setNotice("El abono quedó aplicado.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo abonar.")
    }
  }

  async function acreditar(facturaId: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) {
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>(`/api/facturacion/facturas/${facturaId}/notas/`, {
        method: "POST",
        body: JSON.stringify({ motivo, fecha: day, lineas }),
      })
      setDia(saved)
      setNotice("La nota de crédito quedó registrada.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo emitir la nota.")
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Facturación</p>
          <h1>Factura en ruta</h1>
          <p className="lede">
            El vendedor cobra desde el camión, al precio del cliente. Solo puede vender lo que sigue en el vehículo.
            Esa cantidad ya no se cuenta en el regreso.
          </p>
        </div>
      </header>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? <p className="ok">{notice}</p> : null}
      <form className="filters" onSubmit={(event) => event.preventDefault()}>
        <label>
          Vehículo
          <select
            value={vehicleId}
            onChange={(event) => {
              setVehicleId(event.target.value)
              setClienteId("")
              setAmounts({})
            }}
          >
            {(dia?.vehiculos ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.nombre}
              </option>
            ))}
          </select>
        </label>
        <label>
          Fecha (opcional · vacío = más reciente)
          <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <input type="date" value={day} onChange={(event) => setDay(event.target.value)} />
            {day ? (
              <button type="button" className="button button-quiet" onClick={() => setDay("")}>
                Todas
              </button>
            ) : null}
          </div>
        </label>
        <label>
          Cliente
          <select value={clienteId} onChange={(event) => setClienteId(event.target.value)}>
            <option value="">Elige un cliente</option>
            {(dia?.clientes ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.nombre}
              </option>
            ))}
          </select>
        </label>
      </form>
      <div className={canSell && dia?.carga && !dia.regreso ? "users-layout" : "users-layout single"}>
        <section>
          <div className="table-wrap">
            <table>
              <caption>
                {dia?.carga
                  ? `${dia.carga.vehiculo_nombre} · Carga del ${fecha(dia.carga.fecha)}`
                  : "Sin carga activa"}
              </caption>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Producto</th>
                  <th className="money">En el vehículo</th>
                  <th className="money">Precio</th>
                  {canSell && !dia?.regreso ? <th className="money">Cantidad</th> : null}
                </tr>
              </thead>
              <tbody>
                {lineas.map((line, idx) => (
                  <tr key={line.id}>
                    <td className="muted">{idx + 1}</td>
                    <td>
                      {line.producto_nombre}
                      <span className="perm-help">
                        {line.lote || "Sin lote"}
                        {line.fecha_vencimiento ? ` · vence ${fecha(line.fecha_vencimiento)}` : ""}
                        {` · vendido ${cantidad(line.vendido, line.unidad)}`}
                      </span>
                    </td>
                    <td className="money">{cantidad(line.pendiente, line.unidad)}</td>
                    <td className="money">{line.precio === null ? "—" : lempiras(line.precio)}</td>
                    {canSell && !dia?.regreso ? (
                      <td className="money">
                        {Number(line.pendiente) > 0 ? (
                          <input
                            className="count-input"
                            inputMode="decimal"
                            aria-label={`Cantidad ${line.producto_nombre}`}
                            value={amounts[String(line.id)] ?? ""}
                            onChange={(event) =>
                              setAmounts((current) => ({ ...current, [String(line.id)]: event.target.value }))
                            }
                          />
                        ) : (
                          "—"
                        )}
                      </td>
                    ) : null}
                  </tr>
                ))}
                {!dia?.carga ? (
                  <tr>
                    <td colSpan={canSell && !dia?.regreso ? 4 : 3}>Este vehículo no tiene carga en esa fecha.</td>
                  </tr>
                ) : null}
                {dia?.regreso ? (
                  <tr>
                    <td colSpan={3}>Esta carga ya regresó.</td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          {(day ? (dia?.facturas ?? []) : (dia?.facturas_recientes ?? dia?.facturas ?? [])).map((factura) => (
            <InvoiceSheet
              key={factura.id}
              factura={factura}
              empresa={dia?.empresa || "Distribuidora Pollo Rey"}
              canAct={canSell && !dia?.regreso}
              onAnular={anular}
              onAbono={abonar}
              onNota={acreditar}
            />
          ))}
        </section>
        {canSell && dia?.carga && !dia.regreso ? (
          <form className="user-form" onSubmit={save}>
            <h2>Cobrar en ruta</h2>
            <div style={{ padding: "0.6rem 0.75rem", borderRadius: 6, border: "1px solid var(--border)", marginBottom: "0.5rem" }}>
              <p style={{ fontWeight: 700, fontSize: "0.88rem", marginBottom: "0.3rem" }}>¿La factura llevará CAI?</p>
              <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", marginBottom: "0.25rem" }}>
                <input type="radio" name="lleva_cai_ruta" checked={!llevaCai} onChange={() => setLlevaCai(false)} />
                <span>NO – Comprobante interno (por defecto)</span>
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
                <input type="radio" name="lleva_cai_ruta" checked={llevaCai} onChange={() => setLlevaCai(true)} />
                <span>SÍ – Factura fiscal con CAI</span>
              </label>
            </div>
            <p className="perm-help">
              Total {lempiras(total)}. Pago {lempiras(pagado)}. Saldo {lempiras(saldo)}.
              {cliente?.credito_habilitado
                ? ` Crédito disponible ${lempiras(disponible)}.`
                : " Este cliente no tiene crédito: el pago tiene que cubrir el total."}
            </p>
            <label>
              Efectivo
              <input inputMode="decimal" value={efectivo} onChange={(event) => setEfectivo(event.target.value)} placeholder="0.00" />
            </label>
            <label>
              Transferencia
              <input
                inputMode="decimal"
                value={transferencia}
                onChange={(event) => setTransferencia(event.target.value)}
                placeholder="0.00"
              />
            </label>
            <button type="submit" className="button" disabled={!clienteId || total <= 0}>
              Facturar
            </button>
          </form>
        ) : null}
      </div>
    </div>
  )
}
