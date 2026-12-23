import type { AnularCompensarPayload } from "../components/AnularCompensarModal.tsx"
import { useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api, resolveError } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"
import { InvoiceSheet } from "../components/InvoiceSheet.tsx"
import type { Documento } from "../components/InvoiceSheet.tsx"
import { SearchableSelect } from "../components/SearchableSelect.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"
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

type ClienteRuta = {
  id: number
  nombre: string
  zona?: string
  zona_nombre?: string
  credito_habilitado: boolean
  limite_credito: string | null
  credito_usado: string
  es_top_cliente?: boolean
  etiqueta_prioridad?: string
  monto_promedio?: string
  monto_ultimos_dias?: string
  volumen_ultimos_dias?: string
  compras_ultimos_dias?: number
  ranking_zona?: number | null
  dias_ventana?: number
}

type Dia = {
  vehiculos: Vehiculo[]
  clientes: ClienteRuta[]
  zonas?: { code: string; name: string }[]
  zona_configurada?: string
  zona_activa?: string
  dias_ventana?: number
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
  const [zonaFilter, setZonaFilter] = useState("")
  const [diasVentana, setDiasVentana] = useState("45")
  const [savingZona, setSavingZona] = useState(false)
  const [clienteId, setClienteId] = useState("")
  const [dia, setDia] = useState<Dia | null>(null)
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const [efectivo, setEfectivo] = useState("")
  const [transferencia, setTransferencia] = useState("")
  const [llevaCai, setLlevaCai] = useState(false)
  const [error, setError] = useState<ErrorAlertValue>(null)
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)
  const [saving, setSaving] = useState(false)
  const submittingRef = useRef(false)
  const draftClientUuidRef = useRef<string>(crypto.randomUUID())

  useEffect(() => {
    if (!can("facturacion.ruta")) return
    let cancel = false
    const params = new URLSearchParams()
    if (vehicleId) params.set("vehiculo", vehicleId)
    if (day) params.set("fecha", day)
    if (clienteId) params.set("cliente", clienteId)
    if (zonaFilter) params.set("zona", zonaFilter)
    if (diasVentana) params.set("dias_ventana", diasVentana)
    const query = params.toString()
    api<Dia>(`/api/facturacion/ruta/${query ? `?${query}` : ""}`)
      .then((data) => {
        if (cancel) return
        setDia(data)
        setVehicleId((current) => current || (data.vehiculos[0] ? String(data.vehiculos[0].id) : ""))
        if (!zonaFilter && data.zona_configurada) {
          setZonaFilter(data.zona_configurada)
        }
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(resolveError(cause, "No se pudo leer la ruta."))
      })
    return () => {
      cancel = true
    }
  }, [can, vehicleId, day, clienteId, zonaFilter, diasVentana, revision])

  async function guardarZonaPredeterminada() {
    setSavingZona(true)
    setError(null)
    setNotice("")
    if (!clienteId) {
      setError("Selecciona un cliente antes de facturar.")
      return
    }
    try {
      const zonaToSave = zonaFilter === "all" ? "" : zonaFilter
      await api("/api/distribucion/mi-ruta/", {
        method: "PUT",
        body: JSON.stringify({
          zona_codigo: zonaToSave,
          dias_ventana: Number(diasVentana) || 45,
        }),
      })
      setNotice(
        zonaToSave
          ? "Zona predeterminada guardada para tu ruta."
          : "Configuración guardada: mostrando todas las zonas."
      )
      setRevision((r) => r + 1)
    } catch (cause) {
      setError(resolveError(cause, "No se pudo guardar la zona."))
    } finally {
      setSavingZona(false)
    }
  }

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

  async function sendRouteInvoice(payloadBody: Record<string, unknown>) {
    const saved = await api<Dia>("/api/facturacion/ruta/", {
      method: "POST",
      body: JSON.stringify(payloadBody),
    })
    setDia(saved)
    setAmounts({})
    draftClientUuidRef.current = crypto.randomUUID()
    setEfectivo("")
    setTransferencia("")
    setLlevaCai(false)
    const issued = saved.facturas.find((item) => item.id === saved.factura_id)
    setNotice(issued ? `Quedó ${issued.codigo} por ${lempiras(issued.total)}.` : "La factura quedó registrada.")
    setRevision((current) => current + 1)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (submittingRef.current) return
    setError(null)
    setNotice("")
    if (!clienteId) {
      setError("Selecciona un cliente antes de facturar.")
      return
    }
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
    submittingRef.current = true
    setSaving(true)
    const payloadBody: Record<string, unknown> = {
      client_uuid: draftClientUuidRef.current,
      cliente_id: Number(clienteId),
      fecha: day || dia?.carga?.fecha || hoy(),
      lleva_cai: llevaCai,
      lineas: elegidas,
      pagos,
    }
    try {
      await sendRouteInvoice(payloadBody)
    } catch (cause) {
      if (
        cause instanceof ApiError &&
        cause.status === 409 &&
        typeof cause.payload === "object" &&
        cause.payload !== null &&
        (cause.payload as { code?: unknown }).code === "POSIBLE_DUPLICADO"
      ) {
        const msg =
          (cause.payload as { detail?: string }).detail ||
          "Ya existe una factura reciente por el mismo monto para este cliente. ¿Deseas emitirla de todos modos?"
        if (window.confirm(msg)) {
          try {
            await sendRouteInvoice({ ...payloadBody, confirmar_duplicado: true })
            return
          } catch (retryCause) {
            setError(resolveError(retryCause, "No se pudo facturar."))
            return
          }
        }
        return
      }
      setError(resolveError(cause, "No se pudo facturar."))
    } finally {
      submittingRef.current = false
      setSaving(false)
    }
  }

  async function anular(facturaId: number, payload: AnularCompensarPayload) {
    setError(null)
    setNotice("")
    if (!clienteId) {
      setError("Selecciona un cliente antes de facturar.")
      return
    }
    try {
      const saved = await api<Dia>(`/api/facturacion/ruta/${facturaId}/anular/`, {
        method: "POST",
        body: JSON.stringify(payload),
      })
      setDia(saved)
      setNotice("La factura quedó anulada y el producto volvió al vehículo.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(resolveError(cause, "No se pudo anular."))
    }
  }

  async function abonar(facturaId: number, forma: string, monto: string, referencia: string) {
    setError(null)
    setNotice("")
    if (!clienteId) {
      setError("Selecciona un cliente antes de facturar.")
      return
    }
    try {
      const saved = await api<Dia>(`/api/facturacion/ruta/${facturaId}/abonos/`, {
        method: "POST",
        body: JSON.stringify({ forma, monto, referencia }),
      })
      setDia(saved)
      setNotice("El abono quedó aplicado.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(resolveError(cause, "No se pudo abonar."))
    }
  }

  async function acreditar(facturaId: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) {
    setError(null)
    setNotice("")
    if (!clienteId) {
      setError("Selecciona un cliente antes de facturar.")
      return
    }
    try {
      const saved = await api<Dia>(`/api/facturacion/facturas/${facturaId}/notas/`, {
        method: "POST",
        body: JSON.stringify({ motivo, fecha: day, lineas }),
      })
      setDia(saved)
      setNotice("La nota de crédito quedó registrada.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(resolveError(cause, "No se pudo emitir la nota."))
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
      <ErrorAlert error={error} onDismiss={() => setError(null)} />
      {notice ? <p className="ok">{notice}</p> : null}
      <form className="filters" noValidate onSubmit={(event) => event.preventDefault()}>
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
          Zona de ruta
          <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <select
              value={zonaFilter || "all"}
              onChange={(event) => {
                setZonaFilter(event.target.value)
                setClienteId("")
              }}
            >
              <option value="all">Todas las zonas</option>
              {(dia?.zonas ?? []).map((z) => (
                <option key={z.code} value={z.code}>
                  {z.name}
                </option>
              ))}
            </select>
            {canSell ? (
              <button
                type="button"
                className="button button-quiet"
                disabled={savingZona}
                onClick={guardarZonaPredeterminada}
                title="Guardar como zona predeterminada para mi ruta"
              >
                {savingZona ? "Guardando..." : "Fijar zona"}
              </button>
            ) : null}
          </div>
        </label>
        <label>
          Prioridad (últimos días)
          <select value={diasVentana} onChange={(event) => setDiasVentana(event.target.value)}>
            <option value="30">30 días</option>
            <option value="45">45 días</option>
            <option value="60">60 días</option>
          </select>
        </label>
        <label>
          Cliente (ordenado por volumen/monto)
          <SearchableSelect
            value={clienteId}
            onChange={setClienteId}
            placeholder="Elige un cliente…"
            searchPlaceholder="Buscar cliente por nombre…"
            options={(dia?.clientes ?? []).map((item) => ({
              value: String(item.id),
              label: `${item.es_top_cliente ? "★ TOP · " : item.etiqueta_prioridad ? `${item.etiqueta_prioridad} · ` : ""}${item.nombre}`,
              sublabel: Number(item.monto_promedio || 0) > 0 ? `Prom: ${lempiras(item.monto_promedio || 0)}` : undefined,
            }))}
          />
        </label>
      </form>
      {(dia?.clientes ?? []).some((c) => Number(c.monto_ultimos_dias || 0) > 0) ? (
        <section className="panel" style={{ marginBottom: "1rem", padding: "0.75rem 1rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem", flexWrap: "wrap", gap: "0.5rem" }}>
            <strong style={{ fontSize: "0.92rem" }}>
              Clientes prioritarios {dia?.zona_activa ? `· Zona ${(dia?.zonas ?? []).find((z) => z.code === dia.zona_activa)?.name || dia.zona_activa}` : ""} (últimos {dia?.dias_ventana || diasVentana} días)
            </strong>
            <span className="muted" style={{ fontSize: "0.8rem" }}>Haz clic para seleccionar</span>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            {(dia?.clientes ?? [])
              .filter((c) => Number(c.monto_ultimos_dias || 0) > 0)
              .slice(0, 8)
              .map((c) => {
                const selected = String(c.id) === clienteId
                return (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setClienteId(String(c.id))}
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "0.45rem",
                      padding: "0.4rem 0.7rem",
                      borderRadius: "8px",
                      border: selected ? "2px solid #0f766e" : c.es_top_cliente ? "1px solid #f59e0b" : "1px solid #cbd5e1",
                      background: selected ? "#f0fdfa" : c.es_top_cliente ? "#fffbeb" : "#fff",
                      cursor: "pointer",
                      fontSize: "0.84rem",
                      textAlign: "left",
                    }}
                  >
                    {c.es_top_cliente ? (
                      <span style={{ background: "#f59e0b", color: "#fff", fontWeight: 700, fontSize: "0.72rem", padding: "0.1rem 0.4rem", borderRadius: "999px" }}>
                        Top cliente
                      </span>
                    ) : c.etiqueta_prioridad ? (
                      <span style={{ background: "#e0f2fe", color: "#0369a1", fontWeight: 600, fontSize: "0.72rem", padding: "0.1rem 0.4rem", borderRadius: "999px" }}>
                        {c.etiqueta_prioridad}
                      </span>
                    ) : null}
                    <span style={{ fontWeight: 600 }}>{c.nombre}</span>
                    <span className="muted" style={{ fontSize: "0.78rem" }}>
                      Prom: {lempiras(c.monto_promedio || 0)} · {c.compras_ultimos_dias || 0} comp.
                    </span>
                  </button>
                )
              })}
          </div>
        </section>
      ) : null}
      <div className={canSell && dia?.carga && !dia.regreso ? "users-layout" : "users-layout single"}>
        <section>
          <TableFullscreenContainer title={dia?.carga ? `${dia.carga.vehiculo_nombre} · Carga` : "En ruta"}>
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
                          <SmartNumberInput
                            className="count-input"
                            decimals={line.unidad === "libra" ? 3 : 0}
                            min={0}
                            max={Number(line.pendiente)}
                            aria-label={`Cantidad ${line.producto_nombre}`}
                            value={amounts[String(line.id)] ?? ""}
                            onChange={(val) =>
                              setAmounts((current) => ({ ...current, [String(line.id)]: val }))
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
          </TableFullscreenContainer>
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
          <form className="user-form" onSubmit={save} noValidate>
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
              <SmartNumberInput decimals={2} min={0} value={efectivo} onChange={setEfectivo} placeholder="0.00" />
            </label>
            <label>
              Transferencia
              <SmartNumberInput
                decimals={2}
                min={0}
                value={transferencia}
                onChange={setTransferencia}
                placeholder="0.00"
              />
            </label>
            <button type="submit" className="button" disabled={saving || !clienteId || total <= 0}>
              {saving ? "Facturando..." : "Facturar"}
            </button>
          </form>
        ) : null}
      </div>
    </div>
  )
}
