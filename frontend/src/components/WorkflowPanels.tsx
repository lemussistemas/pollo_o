import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { SearchableSelect } from "./SearchableSelect.tsx"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

export type SolicitudLinea = {
  id: number
  producto_id: number
  producto_codigo: string
  producto_nombre: string
  unidad: string
  cantidad_solicitada: string
  cantidad_aprobada: string | null
  cantidad_preparada: string | null
  observacion: string
}

export type SolicitudItem = {
  id: number
  codigo: string
  vendedor_nombre: string
  vehiculo_id: number
  vehiculo_nombre: string
  ruta_solicitada: string
  ruta_solicitada_label: string
  ruta_aprobada: string
  ruta_aprobada_label: string
  modalidad_jornada: string
  modalidad_label: string
  fecha_solicitada: string
  observaciones: string
  estado: string
  estado_label: string
  instrucciones_gerencia: string
  aprobado_por_nombre: string
  aprobado_en: string | null
  chequeado_por_nombre: string
  chequeado_en: string | null
  notas_bodega: string
  carga_id: number | null
  creado_en: string
  lineas: SolicitudLinea[]
}

type StockProducto = {
  id: number
  codigo: string
  nombre: string
  unidad: string
  categoria_nombre: string
  stock_disponible: string
}

type SolicitudesPayload = {
  solicitudes: SolicitudItem[]
  vehiculos: { id: number; codigo: string; nombre: string; ruta_predeterminada: string; vendedor_nombre: string }[]
  stock_bodega: StockProducto[]
  modalidades: { value: string; label: string }[]
  puede_aprobar: boolean
  puede_chequear_bodega: boolean
  puede_solicitar: boolean
}

type EncargoItem = {
  id: number
  codigo: string
  asunto: string
  descripcion: string
  vendedor_id: number
  vendedor_nombre: string
  vehiculo_id: number | null
  vehiculo_nombre: string
  ruta_destino: string
  fecha_prevista: string
  instrucciones: string
  observaciones: string
  estado: string
  estado_label: string
  resultado_vendedor: string
  asignado_por_nombre: string
  recibido_en: string | null
  completado_en: string | null
  creado_en: string
  lineas: { id: number; producto_id: number; producto_nombre: string; unidad: string; cantidad: string }[]
}

type EncargosPayload = {
  encargos: EncargoItem[]
  vendedores: { id: number; nombre: string; username: string }[]
  vehiculos: { id: number; nombre: string; vendedor_id: number | null }[]
  puede_crear: boolean
  puede_actualizar: boolean
}

type HistorialItem = {
  id: number
  entidad: string
  entidad_id: number
  estado_anterior: string
  estado_nuevo: string
  usuario_nombre: string
  origen: string
  operacion_uuid: string
  observaciones: string
  fecha_hora: string
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtDateTime(val: string | null | undefined) {
  if (!val) return "—"
  const d = new Date(val)
  return d.toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

function fmtQty(val: string | number | null | undefined, unidad: string) {
  if (val === null || val === undefined || val === "") return "—"
  const n = Number(val)
  return `${n.toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unidad === "libra" ? "LB" : "UN"}`
}

function estadoBadgeClass(estado: string) {
  if (estado === "despachada" || estado === "completado") return "badge-pill badge-ok"
  if (estado === "aprobada" || estado === "en_ejecucion" || estado === "recibido") return "badge-pill badge-info"
  if (estado === "rechazada" || estado === "cancelado" || estado === "no_completado") return "badge-pill badge-danger"
  return "badge-pill badge-warn"
}

export function SolicitudesCargaPanel({ onUpdated }: { onUpdated: () => Promise<void> }) {
  const [data, setData] = useState<SolicitudesPayload | null>(null)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // New request form state
  const [vehiculoId, setVehiculoId] = useState("")
  const [rutaSolicitada, setRutaSolicitada] = useState("olanchito")
  const [modalidad, setModalidad] = useState("ruta_comercial")
  const [fechaSol, setFechaSol] = useState(() => getLocalDateISO())
  const [observaciones, setObservaciones] = useState("")
  const [selProdId, setSelProdId] = useState("")
  const [selCant, setSelCant] = useState("")
  const [draftLines, setDraftLines] = useState<{ producto_id: number; nombre: string; unidad: string; cantidad: string }[]>([])

  // Gerencia review modal
  const [reviewSol, setReviewSol] = useState<SolicitudItem | null>(null)
  const [revRuta, setRevRuta] = useState("olanchito")
  const [revInstrucciones, setRevInstrucciones] = useState("")
  const [revQtys, setRevQtys] = useState<Record<number, string>>({})

  // Bodega exit check modal
  const [bodegaSol, setBodegaSol] = useState<SolicitudItem | null>(null)
  const [bodegaNotas, setBodegaNotas] = useState("")
  const [bodegaQtys, setBodegaQtys] = useState<Record<number, string>>({})

  const load = useCallback(async () => {
    const res = await api<SolicitudesPayload>("/api/distribucion/solicitudes/")
    setData(res)
    if (!vehiculoId && res.vehiculos.length > 0) {
      setVehiculoId(String(res.vehiculos[0].id))
      setRutaSolicitada(res.vehiculos[0].ruta_predeterminada || "olanchito")
    }
  }, [vehiculoId])

  useEffect(() => {
    void load().catch((e: unknown) => setError(e instanceof ApiError ? e.message : "Error cargando solicitudes."))
  }, [load])

  function addDraftLine() {
    if (!selProdId || !selCant || Number(selCant) <= 0 || !data) return
    const prod = data.stock_bodega.find((p) => String(p.id) === selProdId)
    if (!prod) return
    if (draftLines.some((l) => l.producto_id === prod.id)) {
      setError("Ese producto ya está agregado a la solicitud.")
      return
    }
    setError("")
    setDraftLines((prev) => [...prev, { producto_id: prod.id, nombre: prod.nombre, unidad: prod.unidad, cantidad: selCant }])
    setSelProdId("")
    setSelCant("")
  }

  async function onCreateSolicitud(e: FormEvent) {
    e.preventDefault()
    if (!vehiculoId) {
      setError("Selecciona un vehículo para la solicitud.")
      return
    }
    if (!fechaSol) {
      setError("Selecciona la fecha solicitada.")
      return
    }
    if (draftLines.length === 0 && modalidad !== "encargo_gerencia") {
      setError("Agrega al menos un producto a la solicitud.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/distribucion/solicitudes/", {
        method: "POST",
        body: JSON.stringify({
          vehiculo_id: Number(vehiculoId),
          ruta_solicitada: rutaSolicitada,
          modalidad_jornada: modalidad,
          fecha_solicitada: fechaSol,
          observaciones,
          lineas: draftLines.map((l) => ({ producto_id: l.producto_id, cantidad: l.cantidad })),
        }),
      })
      setDraftLines([])
      setObservaciones("")
      setSuccess("Solicitud de carga enviada a Gerencia. El inventario de bodega aún no se descuenta hasta el chequeo físico de salida.")
      await Promise.all([load(), onUpdated()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo crear la solicitud.")
    } finally {
      setSaving(false)
    }
  }

  function openReviewModal(sol: SolicitudItem) {
    setReviewSol(sol)
    setRevRuta(sol.ruta_aprobada || sol.ruta_solicitada)
    setRevInstrucciones(sol.instrucciones_gerencia || "")
    const map: Record<number, string> = {}
    for (const l of sol.lineas) {
      map[l.producto_id] = String(Number(l.cantidad_aprobada ?? l.cantidad_solicitada))
    }
    setRevQtys(map)
  }

  async function submitDecision(decision: "aprobar" | "rechazar") {
    if (!reviewSol) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const lineasPayload = reviewSol.lineas.map((l) => ({
        producto_id: l.producto_id,
        cantidad_aprobada: revQtys[l.producto_id] ?? l.cantidad_solicitada,
      }))
      await api(`/api/distribucion/solicitudes/${reviewSol.id}/decidir/`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          ruta_aprobada: revRuta,
          instrucciones_gerencia: revInstrucciones,
          lineas: decision === "aprobar" ? lineasPayload : undefined,
        }),
      })
      setSuccess(
        decision === "aprobar"
          ? `Solicitud ${reviewSol.codigo} aprobada por Gerencia. Ahora pasa a preparación y chequeo físico en Bodega.`
          : `Solicitud ${reviewSol.codigo} rechazada.`,
      )
      setReviewSol(null)
      await Promise.all([load(), onUpdated()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar la decisión.")
    } finally {
      setSaving(false)
    }
  }

  function openBodegaModal(sol: SolicitudItem) {
    setBodegaSol(sol)
    setBodegaNotas("")
    const map: Record<number, string> = {}
    for (const l of sol.lineas) {
      map[l.id] = String(Number(l.cantidad_aprobada ?? l.cantidad_solicitada))
    }
    setBodegaQtys(map)
  }

  async function submitBodegaCheck(e: FormEvent) {
    e.preventDefault()
    if (!bodegaSol) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const lineas = bodegaSol.lineas.map((l) => ({
        linea_id: l.id,
        cantidad_preparada: bodegaQtys[l.id] ?? l.cantidad_aprobada ?? l.cantidad_solicitada,
      }))
      await api(`/api/distribucion/solicitudes/${bodegaSol.id}/chequear-salida/`, {
        method: "POST",
        body: JSON.stringify({ notas_bodega: bodegaNotas, lineas }),
      })
      setSuccess(`Chequeo físico de salida aprobado para ${bodegaSol.codigo}. Stock descontado de bodega y camión habilitado en ruta.`)
      setBodegaSol(null)
      await Promise.all([load(), onUpdated()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo completar el chequeo de salida.")
    } finally {
      setSaving(false)
    }
  }

  if (!data) return <p className="muted">Cargando solicitudes de carga...</p>

  const stockConExistencia = data.stock_bodega.filter((p) => Number(p.stock_disponible) > 0)

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {error ? <p className="notice" role="alert">{error}</p> : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {data.puede_solicitar ? (
        <section className="panel">
          <h2>Nueva solicitud de carga (no descuenta bodega hasta chequeo físico)</h2>
          <form onSubmit={onCreateSolicitud} noValidate style={{ display: "grid", gap: "0.75rem" }}>
            <div className="filters-row">
              <label className="field">
                <span>Vehículo</span>
                <select
                  value={vehiculoId}
                  onChange={(e) => {
                    setVehiculoId(e.target.value)
                    const v = data.vehiculos.find((x) => String(x.id) === e.target.value)
                    if (v) setRutaSolicitada(v.ruta_predeterminada || "olanchito")
                  }}
                >
                  {data.vehiculos.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.nombre} ({v.vendedor_nombre || "Sin vendedor"})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Ruta solicitada</span>
                <select value={rutaSolicitada} onChange={(e) => setRutaSolicitada(e.target.value)}>
                  <option value="olanchito">Olanchito</option>
                  <option value="valle_arriba">Valle Arriba</option>
                </select>
              </label>
              <label className="field">
                <span>Modalidad de jornada</span>
                <select value={modalidad} onChange={(e) => setModalidad(e.target.value)}>
                  {data.modalidades.map((m) => (
                    <option key={m.value} value={m.value}>{m.label}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Fecha</span>
                <input type="date" value={fechaSol} onChange={(e) => setFechaSol(e.target.value)} required />
              </label>
            </div>

            <div className="filters-row" style={{ alignItems: "flex-end" }}>
              <label className="field" style={{ flex: 2 }}>
                <span>Producto (stock actual en bodega)</span>
                <SearchableSelect
                  value={selProdId}
                  onChange={setSelProdId}
                  placeholder="Selecciona un producto..."
                  searchPlaceholder="Buscar por código o nombre…"
                  options={stockConExistencia.map((p) => ({
                    value: String(p.id),
                    label: `${p.codigo ? `[${p.codigo}] ` : ""}${p.nombre}`,
                    sublabel: `Disp: ${fmtQty(p.stock_disponible, p.unidad)}`,
                    keywords: p.codigo ?? "",
                  }))}
                />
              </label>
              <label className="field" style={{ maxWidth: 160 }}>
                <span>Cantidad</span>
                <SmartNumberInput
                  decimals={3}
                  min={0.001}
                  value={selCant}
                  onChange={setSelCant}
                  placeholder="0"
                  onEnter={addDraftLine}
                />
              </label>
              <button type="button" className="secondary" onClick={addDraftLine}>
                + Agregar producto
              </button>
            </div>

            {draftLines.length > 0 ? (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Producto</th>
                      <th>Cantidad solicitada</th>
                      <th>Acción</th>
                    </tr>
                  </thead>
                  <tbody>
                    {draftLines.map((l) => (
                      <tr key={l.producto_id}>
                        <td>{l.nombre}</td>
                        <td>{fmtQty(l.cantidad, l.unidad)}</td>
                        <td>
                          <button
                            type="button"
                            className="secondary small"
                            onClick={() => setDraftLines((prev) => prev.filter((x) => x.producto_id !== l.producto_id))}
                          >
                            Quitar
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}

            <div className="filters-row" style={{ alignItems: "flex-end" }}>
              <label className="field" style={{ flex: 1 }}>
                <span>Observaciones del vendedor</span>
                <input value={observaciones} onChange={(e) => setObservaciones(e.target.value)} placeholder="Ej. Ruta completa hacia comunidades de Valle Arriba" />
              </label>
              <button type="submit" disabled={saving || (draftLines.length === 0 && modalidad !== "encargo_gerencia")}>
                {saving ? "Enviando..." : "Enviar solicitud a Gerencia"}
              </button>
            </div>
          </form>
        </section>
      ) : null}

      <section className="panel">
        <h2>Solicitudes de carga ({data.solicitudes.length})</h2>
        {data.solicitudes.length === 0 ? (
          <p className="muted">No hay solicitudes registradas todavía.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Código</th>
                  <th>Fecha / Camión</th>
                  <th>Vendedor / Modalidad</th>
                  <th>Ruta</th>
                  <th>Productos</th>
                  <th>Estado</th>
                  <th>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {data.solicitudes.map((sol, idx) => (
                  <tr key={sol.id}>
                    <td className="muted">{idx + 1}</td>
                    <td><strong>{sol.codigo}</strong></td>
                    <td>
                      <div>{fmtDate(sol.fecha_solicitada)}</div>
                      <div className="muted" style={{ fontSize: "0.82rem" }}>{sol.vehiculo_nombre}</div>
                    </td>
                    <td>
                      <div>{sol.vendedor_nombre}</div>
                      <div className="muted" style={{ fontSize: "0.82rem" }}>{sol.modalidad_label}</div>
                    </td>
                    <td>
                      <div>{sol.ruta_aprobada_label || sol.ruta_solicitada_label}</div>
                      {sol.ruta_aprobada && sol.ruta_aprobada !== sol.ruta_solicitada ? (
                        <div className="muted" style={{ fontSize: "0.78rem" }}>Modificada por Gerencia</div>
                      ) : null}
                    </td>
                    <td>
                      {sol.lineas.map((l) => (
                        <div key={l.id} style={{ fontSize: "0.84rem" }}>
                          {l.producto_nombre}: Sol {fmtQty(l.cantidad_solicitada, l.unidad)}
                          {l.cantidad_aprobada !== null ? ` · Aprob ${fmtQty(l.cantidad_aprobada, l.unidad)}` : ""}
                          {l.cantidad_preparada !== null ? ` · Salida ${fmtQty(l.cantidad_preparada, l.unidad)}` : ""}
                        </div>
                      ))}
                      {sol.instrucciones_gerencia ? (
                        <div className="muted" style={{ fontSize: "0.8rem", marginTop: 4 }}>
                          Gerencia: {sol.instrucciones_gerencia}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <span className={estadoBadgeClass(sol.estado)}>{sol.estado_label}</span>
                    </td>
                    <td>
                      {sol.estado === "pendiente_aprobacion" && data.puede_aprobar ? (
                        <button type="button" className="small" onClick={() => openReviewModal(sol)}>
                          Revisar (Gerencia)
                        </button>
                      ) : null}
                      {sol.estado === "aprobada" && data.puede_chequear_bodega ? (
                        <button type="button" className="small" onClick={() => openBodegaModal(sol)}>
                          Chequeo salida (Bodega)
                        </button>
                      ) : null}
                      {sol.estado === "despachada" && sol.carga_id ? (
                        <span className="muted" style={{ fontSize: "0.82rem" }}>Carga #{sol.carga_id}</span>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Modal translúcido bloqueante: Revisión de Gerencia */}
      {reviewSol ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Aprobación de Gerencia</p>
                <h2>{reviewSol.codigo} · {reviewSol.vehiculo_nombre} ({reviewSol.vendedor_nombre})</h2>
              </div>
              <button type="button" className="secondary small" onClick={() => setReviewSol(null)}>
                Cerrar
              </button>
            </div>
            <div className="modal-body-blocking" style={{ display: "grid", gap: "0.85rem" }}>
              <div className="filters-row">
                <label className="field">
                  <span>Ruta autorizada por Gerencia</span>
                  <select value={revRuta} onChange={(e) => setRevRuta(e.target.value)}>
                    <option value="olanchito">Olanchito</option>
                    <option value="valle_arriba">Valle Arriba</option>
                  </select>
                </label>
                <label className="field" style={{ flex: 2 }}>
                  <span>Instrucciones de Gerencia</span>
                  <input
                    value={revInstrucciones}
                    onChange={(e) => setRevInstrucciones(e.target.value)}
                    placeholder="Ej. Priorizar clientes de Valle Arriba o motivo de ajuste"
                  />
                </label>
              </div>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Producto</th>
                      <th>Solicitado</th>
                      <th>Cantidad aprobada</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reviewSol.lineas.map((l) => (
                      <tr key={l.id}>
                        <td>{l.producto_nombre}</td>
                        <td>{fmtQty(l.cantidad_solicitada, l.unidad)}</td>
                        <td>
                          <SmartNumberInput
                            decimals={3}
                            min={0}
                            value={revQtys[l.producto_id] ?? ""}
                            onChange={(val) => setRevQtys((prev) => ({ ...prev, [l.producto_id]: val }))}
                            style={{ width: 110 }}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div style={{ display: "flex", gap: "0.6rem", justifyContent: "flex-end" }}>
                <button type="button" className="secondary" disabled={saving} onClick={() => submitDecision("rechazar")}>
                  Rechazar solicitud
                </button>
                <button type="button" disabled={saving} onClick={() => submitDecision("aprobar")}>
                  {saving ? "Guardando..." : "Aprobar para Bodega"}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal translúcido bloqueante: Chequeo físico de salida de Bodega */}
      {bodegaSol ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Chequeo físico de salida · Bodega</p>
                <h2>{bodegaSol.codigo} · {bodegaSol.vehiculo_nombre}</h2>
              </div>
              <button type="button" className="secondary small" onClick={() => setBodegaSol(null)}>
                Cerrar
              </button>
            </div>
            <form onSubmit={submitBodegaCheck} noValidate className="modal-body-blocking" style={{ display: "grid", gap: "0.85rem" }}>
              <p className="perm-help">
                Al aprobar esta salida, el inventario se descontará de Bodega, se transferirá al camión y la ruta quedará habilitada.
              </p>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Producto</th>
                      <th>Aprobado Gerencia</th>
                      <th>Cantidad física cargada</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bodegaSol.lineas.map((l) => (
                      <tr key={l.id}>
                        <td>{l.producto_nombre}</td>
                        <td>{fmtQty(l.cantidad_aprobada ?? l.cantidad_solicitada, l.unidad)}</td>
                        <td>
                          <SmartNumberInput
                            decimals={3}
                            min={0}
                            value={bodegaQtys[l.id] ?? ""}
                            onChange={(val) => setBodegaQtys((prev) => ({ ...prev, [l.id]: val }))}
                            style={{ width: 110 }}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <label className="field">
                <span>Notas de chequeo de bodega</span>
                <input
                  value={bodegaNotas}
                  onChange={(e) => setBodegaNotas(e.target.value)}
                  placeholder="Ej. Conteo físico verificado sin diferencias"
                />
              </label>
              <div style={{ display: "flex", gap: "0.6rem", justifyContent: "flex-end" }}>
                <button type="button" className="secondary" onClick={() => setBodegaSol(null)}>
                  Cancelar
                </button>
                <button type="submit" disabled={saving}>
                  {saving ? "Despachando..." : "Aprobar salida física y habilitar ruta"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  )
}

export function EncargosGerenciaPanel({ onUpdated }: { onUpdated: () => Promise<void> }) {
  const [data, setData] = useState<EncargosPayload | null>(null)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  const [asunto, setAsunto] = useState("")
  const [vendedorId, setVendedorId] = useState("")
  const [vehiculoId, setVehiculoId] = useState("")
  const [rutaDestino, setRutaDestino] = useState("")
  const [fechaPrevista, setFechaPrevista] = useState(() => getLocalDateISO())
  const [instrucciones, setInstrucciones] = useState("")
  const [resultadoMap, setResultadoMap] = useState<Record<number, string>>({})

  const load = useCallback(async () => {
    const res = await api<EncargosPayload>("/api/distribucion/encargos/")
    setData(res)
    if (!vendedorId && res.vendedores.length > 0) {
      setVendedorId(String(res.vendedores[0].id))
    }
  }, [vendedorId])

  useEffect(() => {
    void load().catch((e: unknown) => setError(e instanceof ApiError ? e.message : "Error cargando encargos."))
  }, [load])

  async function onCreate(e: FormEvent) {
    e.preventDefault()
    if (!asunto.trim()) {
      setError("Indica el asunto del encargo.")
      return
    }
    if (!vendedorId) {
      setError("Selecciona el vendedor responsable.")
      return
    }
    if (!fechaPrevista) {
      setError("Selecciona la fecha prevista del encargo.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/distribucion/encargos/", {
        method: "POST",
        body: JSON.stringify({
          asunto,
          vendedor_id: Number(vendedorId),
          vehiculo_id: vehiculoId ? Number(vehiculoId) : null,
          ruta_destino: rutaDestino,
          fecha_prevista: fechaPrevista,
          instrucciones,
        }),
      })
      setAsunto("")
      setRutaDestino("")
      setInstrucciones("")
      setSuccess("Encargo de Gerencia asignado correctamente.")
      await Promise.all([load(), onUpdated()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo crear el encargo.")
    } finally {
      setSaving(false)
    }
  }

  async function onChangeEstado(enc: EncargoItem, nuevoEstado: string) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/encargos/${enc.id}/estado/`, {
        method: "POST",
        body: JSON.stringify({
          estado: nuevoEstado,
          resultado: resultadoMap[enc.id] || "",
        }),
      })
      setSuccess(`Encargo ${enc.codigo} actualizado a "${nuevoEstado}".`)
      await Promise.all([load(), onUpdated()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar el encargo.")
    } finally {
      setSaving(false)
    }
  }

  if (!data) return <p className="muted">Cargando encargos de Gerencia...</p>

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {error ? <p className="notice" role="alert">{error}</p> : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {data.puede_crear ? (
        <section className="panel">
          <h2>Asignar nuevo encargo de Gerencia</h2>
          <form onSubmit={onCreate} noValidate style={{ display: "grid", gap: "0.75rem" }}>
            <div className="filters-row">
              <label className="field" style={{ flex: 2 }}>
                <span>Asunto del encargo</span>
                <input value={asunto} onChange={(e) => setAsunto(e.target.value)} required placeholder="Ej. Recoger pedido especial o entregar muestras" />
              </label>
              <label className="field">
                <span>Vendedor responsable</span>
                <select value={vendedorId} onChange={(e) => setVendedorId(e.target.value)} required>
                  {data.vendedores.map((u) => (
                    <option key={u.id} value={u.id}>{u.nombre}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Vehículo (opcional)</span>
                <select value={vehiculoId} onChange={(e) => setVehiculoId(e.target.value)}>
                  <option value="">Auto (vehículo asignado)</option>
                  {data.vehiculos.map((v) => (
                    <option key={v.id} value={v.id}>{v.nombre}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Fecha prevista</span>
                <input type="date" value={fechaPrevista} onChange={(e) => setFechaPrevista(e.target.value)} required />
              </label>
            </div>
            <div className="filters-row" style={{ alignItems: "flex-end" }}>
              <label className="field">
                <span>Ruta o destino</span>
                <input value={rutaDestino} onChange={(e) => setRutaDestino(e.target.value)} placeholder="Ej. Sabá / Centro Olanchito" />
              </label>
              <label className="field" style={{ flex: 2 }}>
                <span>Instrucciones</span>
                <input value={instrucciones} onChange={(e) => setInstrucciones(e.target.value)} placeholder="Indicaciones detalladas de Gerencia" />
              </label>
              <button type="submit" disabled={saving}>
                {saving ? "Asignando..." : "Crear encargo"}
              </button>
            </div>
          </form>
        </section>
      ) : null}

      <section className="panel">
        <h2>Encargos asignados ({data.encargos.length})</h2>
        {data.encargos.length === 0 ? (
          <p className="muted">No hay encargos registrados.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Código</th>
                  <th>Fecha / Asunto</th>
                  <th>Responsable / Vehículo</th>
                  <th>Destino / Instrucciones</th>
                  <th>Estado</th>
                  <th>Seguimiento / Acciones</th>
                </tr>
              </thead>
              <tbody>
                {data.encargos.map((enc, idx) => (
                  <tr key={enc.id}>
                    <td className="muted">{idx + 1}</td>
                    <td><strong>{enc.codigo}</strong></td>
                    <td>
                      <div>{fmtDate(enc.fecha_prevista)}</div>
                      <div><strong>{enc.asunto}</strong></div>
                    </td>
                    <td>
                      <div>{enc.vendedor_nombre}</div>
                      <div className="muted" style={{ fontSize: "0.82rem" }}>{enc.vehiculo_nombre || "Sin vehículo"}</div>
                    </td>
                    <td>
                      <div>{enc.ruta_destino || "—"}</div>
                      <div className="muted" style={{ fontSize: "0.82rem" }}>{enc.instrucciones || enc.descripcion || "—"}</div>
                      {enc.resultado_vendedor ? (
                        <div style={{ fontSize: "0.82rem", marginTop: 4 }}>
                          <strong>Resultado:</strong> {enc.resultado_vendedor}
                        </div>
                      ) : null}
                    </td>
                    <td>
                      <span className={estadoBadgeClass(enc.estado)}>{enc.estado_label}</span>
                    </td>
                    <td>
                      {["pendiente", "recibido", "en_ejecucion"].includes(enc.estado) && data.puede_actualizar ? (
                        <div style={{ display: "grid", gap: "0.35rem" }}>
                          <input
                            placeholder="Nota / resultado del vendedor"
                            value={resultadoMap[enc.id] || ""}
                            onChange={(e) => setResultadoMap((prev) => ({ ...prev, [enc.id]: e.target.value }))}
                            style={{ fontSize: "0.82rem", padding: "0.25rem 0.4rem" }}
                          />
                          <div style={{ display: "flex", gap: "0.3rem", flexWrap: "wrap" }}>
                            {enc.estado === "pendiente" ? (
                              <button type="button" className="secondary small" disabled={saving} onClick={() => onChangeEstado(enc, "recibido")}>
                                Recibido
                              </button>
                            ) : null}
                            {["pendiente", "recibido"].includes(enc.estado) ? (
                              <button type="button" className="secondary small" disabled={saving} onClick={() => onChangeEstado(enc, "en_ejecucion")}>
                                En ejecución
                              </button>
                            ) : null}
                            <button type="button" className="small" disabled={saving} onClick={() => onChangeEstado(enc, "completado")}>
                              Completar
                            </button>
                            <button type="button" className="secondary small" disabled={saving} onClick={() => onChangeEstado(enc, "no_completado")}>
                              No completado
                            </button>
                            {data.puede_crear ? (
                              <button type="button" className="secondary small" disabled={saving} onClick={() => onChangeEstado(enc, "cancelado")}>
                                Cancelar
                              </button>
                            ) : null}
                          </div>
                        </div>
                      ) : (
                        <span className="muted" style={{ fontSize: "0.82rem" }}>
                          {enc.completado_en ? fmtDateTime(enc.completado_en) : "Cerrado"}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

export function HistorialTransicionesPanel() {
  const [items, setItems] = useState<HistorialItem[]>([])
  const [error, setError] = useState("")

  useEffect(() => {
    void api<{ historial: HistorialItem[] }>("/api/distribucion/historial/")
      .then((res) => setItems(res.historial))
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "No se pudo cargar el historial."))
  }, [])

  return (
    <section className="panel">
      <h2>Historial de transiciones operativas ({items.length})</h2>
      <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
        Registro de auditoría de cada cambio de estado en cargas, solicitudes y encargos (web y Android).
      </p>
      {error ? <p className="notice">{error}</p> : null}
      {items.length === 0 ? (
        <p className="muted">Aún no hay transiciones registradas.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>#</th>
                <th>Fecha y hora</th>
                <th>Entidad</th>
                <th>Transición</th>
                <th>Usuario</th>
                <th>Origen</th>
                <th>Observaciones</th>
              </tr>
            </thead>
            <tbody>
              {items.map((h, idx) => (
                <tr key={h.id}>
                  <td className="muted">{idx + 1}</td>
                  <td>{fmtDateTime(h.fecha_hora)}</td>
                  <td><code>{h.entidad} #{h.entidad_id}</code></td>
                  <td>
                    <span className="muted">{h.estado_anterior || "inicio"}</span> → <strong>{h.estado_nuevo}</strong>
                  </td>
                  <td>{h.usuario_nombre || "Sistema"}</td>
                  <td><span className="badge-pill badge-info">{h.origen}</span></td>
                  <td>{h.observaciones || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
