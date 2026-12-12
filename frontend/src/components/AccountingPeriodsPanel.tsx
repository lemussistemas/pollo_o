import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"

type Periodo = {
  id: number
  anio: number
  mes: number
  mes_nombre: string
  etiqueta: string
  estado: "abierto" | "cerrado"
  estado_label: string
  total_facturas: number
  total_ventas: string
  total_efectivo: string
  total_transferencia: string
  total_credito: string
  total_notas_credito: string
  notas: string
  cerrado_por: string
  cerrado_en: string | null
  reabierto_por: string
  reabierto_en: string | null
}

type BitacoraItem = {
  id: number
  fecha_hora: string
  usuario: string
  modulo: string
  accion: string
  referencia: string
  detalle: string
  datos_anteriores: Record<string, unknown> | null
  datos_nuevos: Record<string, unknown> | null
}

function formatAuditValues(data: Record<string, unknown> | null) {
  if (!data || typeof data !== "object") return null
  const entries = Object.entries(data).filter(([, value]) => value !== undefined)
  if (entries.length === 0) return null
  return entries.map(([key, value]) => ({
    key: key.replaceAll("_", " "),
    value:
      value === null
        ? "—"
        : typeof value === "object"
          ? JSON.stringify(value)
          : String(value),
  }))
}

const MESES = [
  { val: 1, label: "Enero" },
  { val: 2, label: "Febrero" },
  { val: 3, label: "Marzo" },
  { val: 4, label: "Abril" },
  { val: 5, label: "Mayo" },
  { val: 6, label: "Junio" },
  { val: 7, label: "Julio" },
  { val: 8, label: "Agosto" },
  { val: 9, label: "Septiembre" },
  { val: 10, label: "Octubre" },
  { val: 11, label: "Noviembre" },
  { val: 12, label: "Diciembre" },
]

function money(val: string | number) {
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return n.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDateTime(val: string | null) {
  if (!val) return "—"
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

export function AccountingPeriodsPanel({ mode }: { mode: "periodos" | "bitacora" }) {
  const now = new Date()
  const [periodos, setPeriodos] = useState<Periodo[]>([])
  const [puedeCerrar, setPuedeCerrar] = useState(false)
  const [puedeReabrir, setPuedeReabrir] = useState(false)
  const [anio, setAnio] = useState(String(now.getFullYear()))
  const [mes, setMes] = useState(String(now.getMonth() + 1))
  const [notas, setNotas] = useState("")
  const [reopenReason, setReopenReason] = useState<Record<number, string>>({})

  const [bitacora, setBitacora] = useState<BitacoraItem[]>([])
  const [modFilter, setModFilter] = useState("")
  const [desdeFilter, setDesdeFilter] = useState("")
  const [hastaFilter, setHastaFilter] = useState("")
  const [qFilter, setQFilter] = useState("")

  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  const loadPeriodos = useCallback(async () => {
    const data = await api<{
      puede_cerrar: boolean
      puede_reabrir: boolean
      periodos: Periodo[]
    }>("/api/contabilidad/periodos/")
    setPeriodos(data.periodos)
    setPuedeCerrar(data.puede_cerrar)
    setPuedeReabrir(data.puede_reabrir)
  }, [])

  const loadBitacora = useCallback(async () => {
    const params = new URLSearchParams()
    if (modFilter) params.set("modulo", modFilter)
    if (desdeFilter) params.set("desde", desdeFilter)
    if (hastaFilter) params.set("hasta", hastaFilter)
    if (qFilter.trim()) params.set("q", qFilter.trim())
    const qs = params.toString()
    const data = await api<{ results: BitacoraItem[] }>(`/api/contabilidad/bitacora/${qs ? `?${qs}` : ""}`)
    setBitacora(data.results)
  }, [modFilter, desdeFilter, hastaFilter, qFilter])

  useEffect(() => {
    setError("")
    if (mode === "periodos") {
      void loadPeriodos().catch((e: unknown) =>
        setError(e instanceof ApiError ? e.message : "No se pudieron cargar los períodos."),
      )
    } else {
      void loadBitacora().catch((e: unknown) =>
        setError(e instanceof ApiError ? e.message : "No se pudo cargar la bitácora contable."),
      )
    }
  }, [mode, loadPeriodos, loadBitacora])

  async function onClosePeriod(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const closed = await api<Periodo>("/api/contabilidad/periodos/cerrar/", {
        method: "POST",
        body: JSON.stringify({ anio: Number(anio), mes: Number(mes), notas }),
      })
      setSuccess(`Período ${closed.etiqueta} cerrado correctamente (${closed.total_facturas} documentos).`)
      setNotas("")
      await loadPeriodos()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cerrar el período.")
    } finally {
      setSaving(false)
    }
  }

  async function onOpenPeriod() {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const opened = await api<Periodo>("/api/contabilidad/periodos/abrir/", {
        method: "POST",
        body: JSON.stringify({ anio: Number(anio), mes: Number(mes), notas }),
      })
      setSuccess(`Período ${opened.etiqueta} abierto y habilitado. Quedó registrado en la bitácora inmutable.`)
      setNotas("")
      await loadPeriodos()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo abrir el período.")
    } finally {
      setSaving(false)
    }
  }

  async function onReopenPeriod(p: Periodo) {
    const motivo = (reopenReason[p.id] || "").trim()
    if (motivo.length < 5) {
      setError("Escribe un motivo claro (mínimo 5 caracteres) para reabrir el período.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api<Periodo>(`/api/contabilidad/periodos/${p.id}/reabrir/`, {
        method: "POST",
        body: JSON.stringify({ motivo }),
      })
      setSuccess(`Período ${p.etiqueta} reabierto por Gerencia. Quedó registrado en la bitácora.`)
      await loadPeriodos()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo reabrir el período.")
    } finally {
      setSaving(false)
    }
  }

  if (mode === "periodos") {
    return (
      <div className="stack">
        {error ? (
          <p className="notice" role="alert">
            {error}
          </p>
        ) : null}
        {success ? <p className="success-banner">{success}</p> : null}

        {puedeCerrar ? (
          <section className="panel">
            <h2>Generar cierre de período (mes actual o meses anteriores)</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Al cerrar un período, el sistema consolida sus totales y bloquea cualquier modificación, anulación, abono o nota de crédito de ese mes. Las operaciones de meses anteriores también permanecen protegidas salvo reapertura autorizada por Gerencia.
            </p>
            <form className="filter-grid" onSubmit={onClosePeriod}>
              <label>
                Año
                <input
                  type="number"
                  min="2020"
                  max="2035"
                  value={anio}
                  onChange={(e) => setAnio(e.target.value)}
                  required
                />
              </label>
              <label>
                Mes
                <select value={mes} onChange={(e) => setMes(e.target.value)}>
                  {MESES.map((m) => (
                    <option key={m.val} value={m.val}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Observaciones del cierre
                <input
                  value={notas}
                  onChange={(e) => setNotas(e.target.value)}
                  placeholder="Ej. Cierre mensual verificado"
                />
              </label>
              <div className="actions" style={{ display: "flex", gap: "0.5rem", alignItems: "flex-end" }}>
                <button type="submit" className="button" disabled={saving}>
                  {saving ? "Procesando…" : "Cerrar período"}
                </button>
                {puedeReabrir ? (
                  <button
                    type="button"
                    className="button button-quiet"
                    disabled={saving}
                    onClick={() => void onOpenPeriod()}
                  >
                    Abrir período
                  </button>
                ) : null}
              </div>
            </form>
          </section>
        ) : null}

        <section className="panel">
          <h2>Períodos contables registrados ({periodos.length})</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Período</th>
                  <th>Estado</th>
                  <th className="num">Docs.</th>
                  <th className="num">Ventas</th>
                  <th className="num">Efectivo</th>
                  <th className="num">Transf.</th>
                  <th className="num">Crédito</th>
                  <th>Responsable</th>
                  {puedeReabrir ? <th>Acción (Gerencia)</th> : null}
                </tr>
              </thead>
              <tbody>
                {periodos.length === 0 ? (
                  <tr>
                    <td colSpan={puedeReabrir ? 9 : 8}>
                      Aún no se ha generado ningún cierre de período. Usa el formulario superior para cerrar el mes actual o un mes pasado.
                    </td>
                  </tr>
                ) : (
                  periodos.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <strong>{p.etiqueta}</strong>
                        {p.notas ? <div className="perm-help">{p.notas}</div> : null}
                      </td>
                      <td>
                        <span className={p.estado === "cerrado" ? "badge-pill badge-danger" : "badge-pill badge-ok"}>
                          {p.estado_label}
                        </span>
                      </td>
                      <td className="num">{p.total_facturas}</td>
                      <td className="num">
                        <strong>{money(p.total_ventas)}</strong>
                      </td>
                      <td className="num">{money(p.total_efectivo)}</td>
                      <td className="num">{money(p.total_transferencia)}</td>
                      <td className="num">{money(p.total_credito)}</td>
                      <td>
                        {p.cerrado_por ? (
                          <div>
                            <strong>{p.cerrado_por}</strong>
                            <div className="perm-help">{fmtDateTime(p.cerrado_en)}</div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      {puedeReabrir ? (
                        <td>
                          {p.estado === "cerrado" ? (
                            <div className="actions">
                              <input
                                placeholder="Motivo reapertura"
                                style={{ width: "145px" }}
                                value={reopenReason[p.id] || ""}
                                onChange={(e) => setReopenReason({ ...reopenReason, [p.id]: e.target.value })}
                              />
                              <button
                                type="button"
                                className="button button-quiet"
                                disabled={saving}
                                onClick={() => void onReopenPeriod(p)}
                              >
                                Reabrir
                              </button>
                            </div>
                          ) : (
                            <span className="perm-help">Abierto</span>
                          )}
                        </td>
                      ) : null}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    )
  }

  return (
    <div className="stack">
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      <section className="panel">
        <h2>Bitácora inmutable de auditoría y trazabilidad</h2>
        <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
          Registro inmutable de cambios críticos: edición de precios, reglas contables/fiscales, apertura y cierre de períodos, anulaciones/compensaciones, ajustes de inventario, mermas y respaldos de base de datos.
        </p>
        <div className="filter-grid" style={{ marginBottom: "0.75rem" }}>
          <label>
            Módulo
            <select value={modFilter} onChange={(e) => setModFilter(e.target.value)}>
              <option value="">Todos</option>
              <option value="contabilidad">Contabilidad / Reglas</option>
              <option value="productos">Productos / Precios</option>
              <option value="facturacion">Facturación / Anulaciones</option>
              <option value="bodega">Bodega / Ajustes</option>
              <option value="compras">Compras</option>
              <option value="caja">Caja</option>
              <option value="respaldos">Respaldos BD</option>
            </select>
          </label>
          <label>
            Desde
            <input type="date" value={desdeFilter} onChange={(e) => setDesdeFilter(e.target.value)} />
          </label>
          <label>
            Hasta
            <input type="date" value={hastaFilter} onChange={(e) => setHastaFilter(e.target.value)} />
          </label>
          <label>
            Buscar referencia, acción o detalle
            <input
              value={qFilter}
              onChange={(e) => setQFilter(e.target.value)}
              placeholder="Ej. FAC-00001, precio, CAI, ajuste…"
            />
          </label>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Fecha y hora</th>
                <th>Usuario</th>
                <th>Módulo</th>
                <th>Acción</th>
                <th>Referencia</th>
                <th>Detalle</th>
                <th>Valor anterior</th>
                <th>Valor nuevo</th>
              </tr>
            </thead>
            <tbody>
              {bitacora.length === 0 ? (
                <tr>
                  <td colSpan={8}>No hay registros en la bitácora todavía.</td>
                </tr>
              ) : (
                bitacora.map((b) => {
                  const prevEntries = formatAuditValues(b.datos_anteriores)
                  const nextEntries = formatAuditValues(b.datos_nuevos)
                  return (
                    <tr key={b.id}>
                      <td style={{ whiteSpace: "nowrap" }}>{fmtDateTime(b.fecha_hora)}</td>
                      <td>
                        <strong>{b.usuario}</strong>
                      </td>
                      <td>{b.modulo}</td>
                      <td>
                        <span
                          className={
                            b.accion === "intento_bloqueado" ||
                            b.accion === "factura_anulada" ||
                            b.accion === "comprobante_eliminado" ||
                            b.accion === "merma_autorizada"
                              ? "badge-pill badge-danger"
                              : b.accion === "cierre_periodo" ||
                                  b.accion === "reapertura_periodo" ||
                                  b.accion === "apertura_periodo" ||
                                  b.accion.includes("precio") ||
                                  b.accion.includes("regla")
                                ? "badge-pill badge-warn"
                                : "badge-pill badge-info"
                          }
                        >
                          {b.accion}
                        </span>
                      </td>
                      <td className="code-mono">{b.referencia || "—"}</td>
                      <td>{b.detalle}</td>
                      <td>
                        {prevEntries ? (
                          <div style={{ display: "flex", flexDirection: "column", gap: "0.15rem", fontSize: "0.82rem" }}>
                            {prevEntries.map((item) => (
                              <span key={item.key}>
                                <strong>{item.key}:</strong> {item.value}
                              </span>
                            ))}
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {nextEntries ? (
                          <div style={{ display: "flex", flexDirection: "column", gap: "0.15rem", fontSize: "0.82rem" }}>
                            {nextEntries.map((item) => (
                              <span key={item.key}>
                                <strong>{item.key}:</strong> {item.value}
                              </span>
                            ))}
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
