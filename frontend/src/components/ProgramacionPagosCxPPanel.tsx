import { useCallback, useEffect, useState } from "react"

import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

type CompraPendiente = {
  id: number
  codigo: string
  proveedor_nombre: string
  numero_factura: string
  fecha: string
  fecha_vencimiento: string | null
  saldo_pendiente: string
  vencida: boolean
}

type ProgramacionLinea = {
  id: number
  compra_id: number
  compra_codigo: string
  numero_factura: string
  proveedor_nombre: string
  saldo_actual: string
  monto_programado: string
  pago_generado_id: number | null
}

type ProgramacionItem = {
  id: number
  codigo: string
  fecha_programada: string
  forma_pago: string
  forma_pago_label: string
  banco: string
  estado: "pendiente_aprobacion" | "aprobado" | "ejecutado" | "rechazado"
  estado_label: string
  monto_total: string
  nota: string
  comentario_gerencia: string
  referencia_ejecucion: string
  creado_por_nombre: string
  aprobado_por_nombre: string
  ejecutado_por_nombre: string
  lineas: ProgramacionLinea[]
}

function money(val: string | number) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

export function ProgramacionPagosCxPPanel({
  facturasPendientes,
  canManage,
  onExecuted,
}: {
  facturasPendientes: CompraPendiente[]
  canManage: boolean
  onExecuted?: () => void
}) {
  const [programaciones, setProgramaciones] = useState<ProgramacionItem[]>([])
  const [puedeAprobar, setPuedeAprobar] = useState(false)
  const [seleccion, setSeleccion] = useState<Record<number, { checked: boolean; monto: string }>>({})
  const [fechaProg, setFechaProg] = useState(() => getLocalDateISO())
  const [formaPago, setFormaPago] = useState("transferencia")
  const [banco, setBanco] = useState("atlantida")
  const [nota, setNota] = useState("")
  const [comentarioDecidir, setComentarioDecidir] = useState<Record<number, string>>({})
  const [referenciaEjec, setReferenciaEjec] = useState<Record<number, string>>({})
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  const cargar = useCallback(async () => {
    try {
      const res = await api<{ puede_aprobar: boolean; programaciones: ProgramacionItem[] }>("/api/cxp/programaciones/")
      setPuedeAprobar(Boolean(res.puede_aprobar))
      setProgramaciones(res.programaciones || [])
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar las programaciones de pago.")
    }
  }, [])

  useEffect(() => {
    void cargar()
  }, [cargar])

  function toggleCompra(c: CompraPendiente) {
    setSeleccion((prev) => {
      const cur = prev[c.id]
      if (cur?.checked) {
        return { ...prev, [c.id]: { checked: false, monto: cur.monto } }
      }
      return { ...prev, [c.id]: { checked: true, monto: cur?.monto || c.saldo_pendiente } }
    })
  }

  const totalSeleccionado = facturasPendientes.reduce((acc, c) => {
    const item = seleccion[c.id]
    if (!item?.checked) return acc
    return acc + Number(item.monto || 0)
  }, 0)

  async function onCrearProgramacion(e: React.FormEvent) {
    e.preventDefault()
    if (!fechaProg) {
      setError("Selecciona la fecha programada.")
      return
    }
    const lineas = facturasPendientes
      .filter((c) => seleccion[c.id]?.checked)
      .map((c) => ({
        compra_id: c.id,
        monto_programado: seleccion[c.id]?.monto || c.saldo_pendiente,
      }))
    if (lineas.length === 0) {
      setError("Selecciona al menos una factura pendiente para programar el pago.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ programacion: ProgramacionItem }>("/api/cxp/programaciones/", {
        method: "POST",
        body: JSON.stringify({
          fecha_programada: fechaProg,
          forma_pago: formaPago,
          banco: formaPago === "efectivo" ? "" : banco,
          nota: nota.trim(),
          lineas,
        }),
      })
      setSeleccion({})
      setNota("")
      setSuccess(`Programación ${res.programacion.codigo} creada y enviada a aprobación de Gerencia.`)
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo crear la programación.")
    } finally {
      setSaving(false)
    }
  }

  async function onDecidir(id: number, decision: "aprobar" | "rechazar") {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ programacion: ProgramacionItem }>(`/api/cxp/programaciones/${id}/decidir/`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          comentario: (comentarioDecidir[id] || "").trim(),
        }),
      })
      setSuccess(`Programación ${res.programacion.codigo} marcada como ${res.programacion.estado_label}.`)
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error al decidir la programación.")
    } finally {
      setSaving(false)
    }
  }

  async function onEjecutar(id: number) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ programacion: ProgramacionItem }>(`/api/cxp/programaciones/${id}/ejecutar/`, {
        method: "POST",
        body: JSON.stringify({
          referencia: (referenciaEjec[id] || "").trim(),
        }),
      })
      setSuccess(`Desembolso ${res.programacion.codigo} ejecutado y contabilizado en CxP.`)
      await cargar()
      if (onExecuted) onExecuted()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error al ejecutar el desembolso.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="stack">
      {error ? <p className="alert-error">{error}</p> : null}
      {success ? <p className="alert-ok">{success}</p> : null}

      {canManage ? (
        <section className="panel">
          <div className="panel-head">
            <div>
              <p className="eyebrow">Módulo 10 · Autorización previa de desembolsos</p>
              <h2>Programar lote de pagos a proveedores</h2>
            </div>
            <strong>Total seleccionado: {money(totalSeleccionado)}</strong>
          </div>
          <form className="stack" onSubmit={onCrearProgramacion} noValidate>
            <div className="filter-grid">
              <label>
                Fecha programada
                <input type="date" value={fechaProg} onChange={(e) => setFechaProg(e.target.value)} required />
              </label>
              <label>
                Forma de pago
                <select value={formaPago} onChange={(e) => setFormaPago(e.target.value)}>
                  <option value="transferencia">Transferencia</option>
                  <option value="cheque">Cheque</option>
                  <option value="deposito">Depósito</option>
                  <option value="efectivo">Efectivo</option>
                </select>
              </label>
              {formaPago !== "efectivo" ? (
                <label>
                  Banco
                  <select value={banco} onChange={(e) => setBanco(e.target.value)}>
                    <option value="atlantida">Banco Atlántida</option>
                    <option value="occidente">Banco de Occidente</option>
                    <option value="cuscatlan">Banco Cuscatlán</option>
                    <option value="davivienda">Davivienda</option>
                    <option value="bac">BAC</option>
                    <option value="otros">Otros</option>
                  </select>
                </label>
              ) : null}
              <label>
                Nota / Concepto del lote
                <input value={nota} onChange={(e) => setNota(e.target.value)} placeholder="Ej. Pagos semana 50..." />
              </label>
            </div>

            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Sel.</th>
                    <th>Compra</th>
                    <th>Proveedor</th>
                    <th>Factura</th>
                    <th>Vence</th>
                    <th className="num">Saldo</th>
                    <th className="num">Monto a programar</th>
                  </tr>
                </thead>
                <tbody>
                  {facturasPendientes.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay facturas con saldo pendiente para programar.</td>
                    </tr>
                  ) : (
                    facturasPendientes.map((c) => {
                      const sel = seleccion[c.id]
                      return (
                        <tr key={c.id}>
                          <td>
                            <input
                              type="checkbox"
                              checked={Boolean(sel?.checked)}
                              onChange={() => toggleCompra(c)}
                            />
                          </td>
                          <td className="code-mono">{c.codigo}</td>
                          <td><strong>{c.proveedor_nombre}</strong></td>
                          <td className="code-mono">{c.numero_factura}</td>
                          <td>{c.fecha_vencimiento || "—"}</td>
                          <td className="num">{money(c.saldo_pendiente)}</td>
                          <td className="num" style={{ minWidth: 130 }}>
                            <SmartNumberInput
                              decimals={2}
                              min={0.01}
                              max={c.saldo_pendiente}
                              disabled={!sel?.checked}
                              value={sel?.monto ?? c.saldo_pendiente}
                              onChange={(val) =>
                                setSeleccion((prev) => ({
                                  ...prev,
                                  [c.id]: { checked: true, monto: val },
                                }))
                              }
                              style={{ width: "100%", textAlign: "right" }}
                            />
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>

            <div>
              <button type="submit" className="button button-primary" disabled={saving || totalSeleccionado <= 0}>
                {saving ? "Enviando..." : "Enviar Programación a Gerencia"}
              </button>
            </div>
          </form>
        </section>
      ) : null}

      <section className="panel">
        <div className="panel-head">
          <h3>Lotes de programación de pagos ({programaciones.length})</h3>
          <button type="button" className="button button-quiet" onClick={() => void cargar()}>
            Actualizar
          </button>
        </div>
        <div className="stack">
          {programaciones.length === 0 ? <p className="muted">No hay programaciones registradas.</p> : null}
          {programaciones.map((p) => (
            <div
              key={p.id}
              style={{
                border: "1px solid #e2e8f0",
                borderRadius: 10,
                padding: "0.9rem",
                background: "#fff",
              }}
            >
              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "0.5rem", alignItems: "center" }}>
                <div>
                  <strong className="code-mono">{p.codigo}</strong> · Fecha programada: <strong>{p.fecha_programada}</strong> ·{" "}
                  {p.forma_pago_label} {p.banco ? `(${p.banco})` : ""}
                  <div className="muted" style={{ fontSize: "0.82rem" }}>
                    Creado por: {p.creado_por_nombre || "—"}
                    {p.aprobado_por_nombre ? ` · Decidido por: ${p.aprobado_por_nombre}` : ""}
                    {p.ejecutado_por_nombre ? ` · Ejecutado por: ${p.ejecutado_por_nombre}` : ""}
                  </div>
                </div>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  <strong>{money(p.monto_total)}</strong>
                  <span
                    className={
                      p.estado === "ejecutado"
                        ? "badge-pill badge-ok"
                        : p.estado === "aprobado"
                          ? "badge-pill badge-info"
                          : p.estado === "rechazado"
                            ? "badge-pill badge-danger"
                            : "badge-pill badge-warn"
                    }
                  >
                    {p.estado_label}
                  </span>
                </div>
              </div>

              <div className="table-scroll" style={{ marginTop: "0.6rem" }}>
                <table>
                  <thead>
                    <tr>
                      <th>Compra</th>
                      <th>Proveedor</th>
                      <th>Factura</th>
                      <th className="num">Programado</th>
                    </tr>
                  </thead>
                  <tbody>
                    {p.lineas.map((l) => (
                      <tr key={l.id}>
                        <td className="code-mono">{l.compra_codigo}</td>
                        <td>{l.proveedor_nombre}</td>
                        <td className="code-mono">{l.numero_factura}</td>
                        <td className="num"><strong>{money(l.monto_programado)}</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {p.estado === "pendiente_aprobacion" && puedeAprobar ? (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.75rem", alignItems: "center" }}>
                  <input
                    value={comentarioDecidir[p.id] ?? ""}
                    onChange={(e) => setComentarioDecidir((prev) => ({ ...prev, [p.id]: e.target.value }))}
                    placeholder="Comentario de Gerencia (opcional)..."
                    style={{ flex: "1 1 220px" }}
                  />
                  <button type="button" className="button button-primary" onClick={() => void onDecidir(p.id, "aprobar")} disabled={saving}>
                    Aprobar Lote
                  </button>
                  <button type="button" className="button button-danger" onClick={() => void onDecidir(p.id, "rechazar")} disabled={saving}>
                    Rechazar
                  </button>
                </div>
              ) : null}

              {p.estado === "aprobado" && canManage ? (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.75rem", alignItems: "center" }}>
                  <input
                    value={referenciaEjec[p.id] ?? ""}
                    onChange={(e) => setReferenciaEjec((prev) => ({ ...prev, [p.id]: e.target.value }))}
                    placeholder="Referencia bancaria / cheque..."
                    style={{ flex: "1 1 220px" }}
                  />
                  <button type="button" className="button button-primary" onClick={() => void onEjecutar(p.id)} disabled={saving}>
                    Ejecutar Desembolso y Registrar Pagos
                  </button>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
