import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"

import {
  ApiError,
  actualizarPresupuesto,
  clonarPresupuestoVersion,
  crearPresupuesto,
  fetchComparativoPresupuesto,
  fetchFlujoCajaProyectado,
  fetchPresupuestoDetalle,
  fetchPresupuestos,
  guardarLineasPresupuesto,
} from "../api.ts"
import type {
  CuentaContablePresupuestoOpt,
  FlujoCajaProyectadoResponse,
  PresupuestoAnualItem,
  PresupuestoComparativoResponse,
} from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"
import { downloadExcel } from "../export.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"

const moneyFmt = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function formatMoney(val: string | number | null | undefined): string {
  const num = Number(val ?? 0)
  return Number.isFinite(num) ? moneyFmt.format(num) : "L 0.00"
}

const MESES_CORTOS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
const MESES_LARGOS = [
  "Enero",
  "Febrero",
  "Marzo",
  "Abril",
  "Mayo",
  "Junio",
  "Julio",
  "Agosto",
  "Septiembre",
  "Octubre",
  "Noviembre",
  "Diciembre",
]

type TabKey = "matriz" | "comparativo" | "flujo"

export function PresupuestosPage() {
  const { user } = useAuth()
  const roleCode = user?.role?.code ?? ""
  const isGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")

  const [tab, setTab] = useState<TabKey>("matriz")
  const [presupuestos, setPresupuestos] = useState<PresupuestoAnualItem[]>([])
  const [cuentas, setCuentas] = useState<CuentaContablePresupuestoOpt[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [detalle, setDetalle] = useState<PresupuestoAnualItem | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [feedback, setFeedback] = useState("")

  // Matriz editable: key `${cuentaId}-${mes}` -> string
  const [matrizValues, setMatrizValues] = useState<Record<string, string>>({})
  const [cuentasEnMatriz, setCuentasEnMatriz] = useState<number[]>([])
  const [cuentaAgregar, setCuentaAgregar] = useState("")
  const [savingMatriz, setSavingMatriz] = useState(false)

  // Modal nuevo presupuesto
  const [nuevoModalOpen, setNuevoModalOpen] = useState(false)
  const [nuevoAnio, setNuevoAnio] = useState(String(new Date().getFullYear()))
  const [nuevoNombre, setNuevoNombre] = useState("")
  const [nuevoNotas, setNuevoNotas] = useState("")
  const [creating, setCreating] = useState(false)

  // Comparativo
  const [compMesDesde, setCompMesDesde] = useState("1")
  const [compMesHasta, setCompMesHasta] = useState("12")
  const [compTipo, setCompTipo] = useState("")
  const [comparativo, setComparativo] = useState<PresupuestoComparativoResponse | null>(null)

  // Flujo Proyectado
  const now = new Date()
  const [flujoAnio, setFlujoAnio] = useState(String(now.getFullYear()))
  const [flujoMes, setFlujoMes] = useState(String(now.getMonth() + 1))
  const [flujoPresupId, setFlujoPresupId] = useState("")
  const [flujoData, setFlujoData] = useState<FlujoCajaProyectadoResponse | null>(null)

  const cargarLista = useCallback(async (preferId?: number) => {
    setLoading(true)
    setError("")
    try {
      const data = await fetchPresupuestos()
      setPresupuestos(data.presupuestos)
      setCuentas(data.cuentas_contables)
      setSelectedId((prev) => {
        if (preferId) return preferId
        if (prev && data.presupuestos.some((p) => p.id === prev)) return prev
        return data.presupuestos[0]?.id ?? null
      })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar los presupuestos.")
    } finally {
      setLoading(false)
    }
  }, [])

  const cargarDetalle = useCallback(async (id: number) => {
    setError("")
    try {
      const data = await fetchPresupuestoDetalle(id)
      setDetalle(data)
      const values: Record<string, string> = {}
      const cuentasSet = new Set<number>()
      for (const l of data.lineas ?? []) {
        cuentasSet.add(l.cuenta_contable)
        values[`${l.cuenta_contable}-${l.mes}`] = l.monto_presupuestado
      }
      setMatrizValues(values)
      setCuentasEnMatriz(Array.from(cuentasSet))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el detalle del presupuesto.")
    }
  }, [])

  const cargarComparativo = useCallback(async () => {
    if (!selectedId) return
    setError("")
    try {
      const data = await fetchComparativoPresupuesto(selectedId, {
        mes_desde: Number(compMesDesde) || 1,
        mes_hasta: Number(compMesHasta) || 12,
        tipo_cuenta: compTipo || undefined,
      })
      setComparativo(data)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo calcular el comparativo.")
    }
  }, [selectedId, compMesDesde, compMesHasta, compTipo])

  const cargarFlujo = useCallback(async () => {
    setError("")
    try {
      const data = await fetchFlujoCajaProyectado({
        anio: Number(flujoAnio) || new Date().getFullYear(),
        mes: Number(flujoMes) || 1,
        presupuesto_id: flujoPresupId ? Number(flujoPresupId) : undefined,
      })
      setFlujoData(data)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el flujo de caja proyectado.")
    }
  }, [flujoAnio, flujoMes, flujoPresupId])

  useEffect(() => {
    void cargarLista()
  }, [cargarLista])

  useEffect(() => {
    if (selectedId) {
      void cargarDetalle(selectedId)
    } else {
      setDetalle(null)
    }
  }, [selectedId, cargarDetalle])

  useEffect(() => {
    if (tab === "comparativo" && selectedId) {
      void cargarComparativo()
    }
  }, [tab, selectedId, cargarComparativo])

  useEffect(() => {
    if (tab === "flujo") {
      void cargarFlujo()
    }
  }, [tab, cargarFlujo])

  const cuentasMap = useMemo(() => {
    const map = new Map<number, CuentaContablePresupuestoOpt>()
    for (const c of cuentas) map.set(c.id, c)
    return map
  }, [cuentas])

  const cuentasDisponiblesAgregar = useMemo(() => {
    const usadas = new Set(cuentasEnMatriz)
    return cuentas.filter((c) => !usadas.has(c.id))
  }, [cuentas, cuentasEnMatriz])

  const totalesPorMesMatriz = useMemo(() => {
    const totals = Array.from({ length: 12 }, () => 0)
    for (const cid of cuentasEnMatriz) {
      for (let m = 1; m <= 12; m += 1) {
        const val = Number(matrizValues[`${cid}-${m}`] || 0)
        if (Number.isFinite(val)) totals[m - 1] += val
      }
    }
    return totals
  }, [cuentasEnMatriz, matrizValues])

  const granTotalMatriz = useMemo(
    () => totalesPorMesMatriz.reduce((acc, v) => acc + v, 0),
    [totalesPorMesMatriz]
  )

  async function handleCrearPresupuesto(e: FormEvent) {
    e.preventDefault()
    if (!nuevoNombre.trim()) {
      setError("Ingrese un nombre para el presupuesto.")
      return
    }
    setCreating(true)
    setError("")
    try {
      const creado = await crearPresupuesto({
        anio: Number(nuevoAnio) || new Date().getFullYear(),
        nombre: nuevoNombre.trim(),
        notas: nuevoNotas.trim(),
      })
      setNuevoModalOpen(false)
      setNuevoNombre("")
      setNuevoNotas("")
      setFeedback(`Presupuesto "${creado.nombre}" creado en borrador.`)
      await cargarLista(creado.id)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo crear el presupuesto.")
    } finally {
      setCreating(false)
    }
  }

  function handleAgregarCuentaMatriz() {
    const cid = Number(cuentaAgregar)
    if (!cid || cuentasEnMatriz.includes(cid)) return
    setCuentasEnMatriz((prev) => [...prev, cid])
    setCuentaAgregar("")
  }

  async function handleGuardarMatriz() {
    if (!detalle) return
    setSavingMatriz(true)
    setError("")
    try {
      const payload: Array<{ cuenta_contable: number; mes: number; monto_presupuestado: string }> = []
      for (const cid of cuentasEnMatriz) {
        for (let m = 1; m <= 12; m += 1) {
          const raw = (matrizValues[`${cid}-${m}`] ?? "").trim()
          const num = raw ? Number(raw) : 0
          payload.push({
            cuenta_contable: cid,
            mes: m,
            monto_presupuestado: Number.isFinite(num) && num >= 0 ? num.toFixed(2) : "0.00",
          })
        }
      }
      const actualizado = await guardarLineasPresupuesto(detalle.id, payload)
      setDetalle(actualizado)
      setFeedback("Matriz presupuestaria guardada correctamente.")
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar la matriz.")
    } finally {
      setSavingMatriz(false)
    }
  }

  async function handleCambiarEstado(estado: "aprobado" | "cerrado") {
    if (!detalle) return
    setError("")
    try {
      const actualizado = await actualizarPresupuesto(detalle.id, { estado })
      setDetalle(actualizado)
      setFeedback(`Presupuesto actualizado a ${actualizado.estado_label}.`)
      await cargarLista(actualizado.id)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cambiar el estado.")
    }
  }

  async function handleClonar() {
    if (!detalle) return
    setError("")
    try {
      const clon = await clonarPresupuestoVersion(detalle.id)
      setFeedback(`Nueva versión v${clon.version} clonada en estado Borrador.`)
      await cargarLista(clon.id)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo clonar el presupuesto.")
    }
  }

  async function handleExportarComparativoExcel() {
    if (!comparativo) return
    const filasResumen: (string | number | null)[][] = [
      ["Código", "Cuenta Contable", "Tipo", "Presupuestado", "Real", "Variación (L)", "Variación (%)", "Semáforo"],
      ...comparativo.por_cuenta.map((c) => [
        c.cuenta_codigo,
        c.cuenta_nombre,
        c.tipo,
        Number(c.presupuestado),
        Number(c.real),
        Number(c.variacion_monto),
        Number(c.variacion_porcentaje),
        c.semaforo.toUpperCase(),
      ]),
      [
        "",
        "TOTAL GENERAL",
        "",
        Number(comparativo.totales.presupuestado),
        Number(comparativo.totales.real),
        Number(comparativo.totales.variacion_monto),
        Number(comparativo.totales.variacion_porcentaje),
        `${comparativo.totales.ejecucion_porcentaje}%`,
      ],
    ]

    const filasMensual: (string | number | null)[][] = [
      ["Mes", "Presupuestado", "Real", "Variación (L)", "Variación (%)"],
      ...comparativo.por_mes.map((m) => [
        m.mes_nombre,
        Number(m.presupuestado),
        Number(m.real),
        Number(m.variacion_monto),
        Number(m.variacion_porcentaje),
      ]),
    ]

    await downloadExcel(
      `presupuesto_${comparativo.presupuesto.anio}_v${comparativo.presupuesto.version}_comparativo.xlsx`,
      [
        { nombre: "Por Cuenta", filas: filasResumen, columnasMonto: [3, 4, 5] },
        { nombre: "Por Mes", filas: filasMensual, columnasMonto: [1, 2, 3] },
      ],
      {
        titulo: `Comparativo Real vs. Presupuestado — ${comparativo.presupuesto.nombre} (v${comparativo.presupuesto.version})`,
        subtitulo: `Año ${comparativo.presupuesto.anio} · Meses ${comparativo.filtros.mes_desde} a ${comparativo.filtros.mes_hasta}`,
      }
    )
  }

  const maxBarComparativo = useMemo(() => {
    if (!comparativo) return 1
    let maxVal = 1
    for (const m of comparativo.por_mes) {
      maxVal = Math.max(maxVal, Math.abs(Number(m.presupuestado)), Math.abs(Number(m.real)))
    }
    return maxVal
  }, [comparativo])

  return (
    <div className="page-stack">
      <header
        className="page-header"
        style={{ display: "flex", flexWrap: "wrap", gap: "1rem", justifyContent: "space-between", alignItems: "center" }}
      >
        <div>
          <h1>Presupuestos y Ejecución</h1>
          <p className="subtitle">
            Control presupuestario anual por cuenta contable, versiones, comparativo real y flujo de caja proyectado.
          </p>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
          <button type="button" className="btn-primary" onClick={() => setNuevoModalOpen(true)}>
            + Nuevo Presupuesto
          </button>
        </div>
      </header>

      {error ? (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      ) : null}
      {feedback ? (
        <div className="alert alert-ok" role="status">
          {feedback}
        </div>
      ) : null}

      <section className="panel">
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "center" }}>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <span>Presupuesto:</span>
              <select
                value={selectedId ?? ""}
                onChange={(e) => setSelectedId(e.target.value ? Number(e.target.value) : null)}
              >
                {presupuestos.length === 0 ? <option value="">Sin presupuestos</option> : null}
                {presupuestos.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.anio} · {p.nombre} (v{p.version}) — {p.estado_label}
                  </option>
                ))}
              </select>
            </label>
            {detalle ? (
              <span
                className={`badge-pill ${
                  detalle.estado === "aprobado"
                    ? "badge-ok"
                    : detalle.estado === "cerrado"
                      ? "badge-muted"
                      : "badge-warn"
                }`}
              >
                v{detalle.version} · {detalle.estado_label}
              </span>
            ) : null}
          </div>

          {detalle ? (
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
              {detalle.estado === "borrador" && isGerencia ? (
                <button type="button" className="btn-primary" onClick={() => void handleCambiarEstado("aprobado")}>
                  Aprobar Versión
                </button>
              ) : null}
              {detalle.estado === "aprobado" && isGerencia ? (
                <button type="button" className="btn-secondary" onClick={() => void handleCambiarEstado("cerrado")}>
                  Cerrar Presupuesto
                </button>
              ) : null}
              <button type="button" className="btn-secondary" onClick={() => void handleClonar()}>
                Clonar a Nueva Versión
              </button>
            </div>
          ) : null}
        </div>
      </section>

      <nav className="tab-bar" aria-label="Vistas de presupuestos">
        <button
          type="button"
          className={`tab-btn ${tab === "matriz" ? "active" : ""}`}
          onClick={() => setTab("matriz")}
        >
          Matriz Presupuestaria
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "comparativo" ? "active" : ""}`}
          onClick={() => setTab("comparativo")}
        >
          Real vs. Presupuestado
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "flujo" ? "active" : ""}`}
          onClick={() => setTab("flujo")}
        >
          Flujo de Caja Proyectado
        </button>
      </nav>

      {loading && !detalle && presupuestos.length === 0 ? <p className="boot">Cargando presupuestos…</p> : null}

      {tab === "matriz" ? (
        <section className="panel">
          {!detalle ? (
            <p className="muted">Cree un presupuesto anual para comenzar a capturar montos por cuenta y mes.</p>
          ) : (
            <div className="page-stack">
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", justifyContent: "space-between", alignItems: "center" }}>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center" }}>
                  <select
                    value={cuentaAgregar}
                    onChange={(e) => setCuentaAgregar(e.target.value)}
                    disabled={detalle.estado !== "borrador"}
                    aria-label="Seleccionar cuenta contable"
                  >
                    <option value="">+ Agregar cuenta contable…</option>
                    {cuentasDisponiblesAgregar.map((c) => (
                      <option key={c.id} value={String(c.id)}>
                        {c.codigo} · {c.nombre} ({c.tipo})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={handleAgregarCuentaMatriz}
                    disabled={detalle.estado !== "borrador" || !cuentaAgregar}
                  >
                    Agregar Fila
                  </button>
                </div>

                {detalle.estado === "borrador" ? (
                  <button
                    type="button"
                    className="btn-primary"
                    onClick={() => void handleGuardarMatriz()}
                    disabled={savingMatriz}
                  >
                    {savingMatriz ? "Guardando…" : "Guardar Matriz"}
                  </button>
                ) : (
                  <span className="muted" style={{ fontSize: "0.85rem" }}>
                    Versión en estado {detalle.estado_label}. Clónala para editar montos.
                  </span>
                )}
              </div>

              {cuentasEnMatriz.length === 0 ? (
                <p className="muted">Agregue cuentas contables arriba para configurar el presupuesto mensual.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th style={{ minWidth: "210px" }}>Cuenta Contable</th>
                        {MESES_CORTOS.map((m) => (
                          <th key={m} className="money" style={{ minWidth: "95px" }}>
                            {m}
                          </th>
                        ))}
                        <th className="money" style={{ minWidth: "115px" }}>
                          Total Anual
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {cuentasEnMatriz.map((cid) => {
                        const cuenta = cuentasMap.get(cid)
                        let totalFila = 0
                        for (let m = 1; m <= 12; m += 1) {
                          const v = Number(matrizValues[`${cid}-${m}`] || 0)
                          if (Number.isFinite(v)) totalFila += v
                        }
                        return (
                          <tr key={cid}>
                            <td>
                              <strong>{cuenta?.codigo ?? cid}</strong>
                              <div className="muted" style={{ fontSize: "0.8rem" }}>
                                {cuenta?.nombre ?? ""}
                              </div>
                            </td>
                            {MESES_CORTOS.map((_, idx) => {
                              const mesNum = idx + 1
                              const key = `${cid}-${mesNum}`
                              return (
                                <td key={key} className="money">
                                  {detalle.estado === "borrador" ? (
                                    <input
                                      type="text"
                                      inputMode="decimal"
                                      style={{ width: "86px", textAlign: "right" }}
                                      placeholder="0.00"
                                      value={matrizValues[key] ?? ""}
                                      onChange={(e) =>
                                        setMatrizValues((prev) => ({
                                          ...prev,
                                          [key]: sanitizeMoneyInput(e.target.value),
                                        }))
                                      }
                                      onBlur={() =>
                                        setMatrizValues((prev) => ({
                                          ...prev,
                                          [key]: formatMoneyBlur(prev[key] ?? ""),
                                        }))
                                      }
                                    />
                                  ) : (
                                    formatMoney(matrizValues[key] || 0)
                                  )}
                                </td>
                              )
                            })}
                            <td className="money">
                              <strong>{formatMoney(totalFila)}</strong>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                    <tfoot>
                      <tr>
                        <th>Total Mensual</th>
                        {totalesPorMesMatriz.map((t, idx) => (
                          <th key={idx} className="money">
                            {formatMoney(t)}
                          </th>
                        ))}
                        <th className="money">{formatMoney(granTotalMatriz)}</th>
                      </tr>
                    </tfoot>
                  </table>
                </div>
              )}
            </div>
          )}
        </section>
      ) : null}

      {tab === "comparativo" ? (
        <div className="page-stack">
          <section className="panel">
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", justifyContent: "space-between", alignItems: "flex-end" }}>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
                <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                  <span>Mes desde</span>
                  <select value={compMesDesde} onChange={(e) => setCompMesDesde(e.target.value)}>
                    {MESES_LARGOS.map((nom, idx) => (
                      <option key={nom} value={String(idx + 1)}>
                        {nom}
                      </option>
                    ))}
                  </select>
                </label>
                <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                  <span>Mes hasta</span>
                  <select value={compMesHasta} onChange={(e) => setCompMesHasta(e.target.value)}>
                    {MESES_LARGOS.map((nom, idx) => (
                      <option key={nom} value={String(idx + 1)}>
                        {nom}
                      </option>
                    ))}
                  </select>
                </label>
                <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                  <span>Tipo de cuenta</span>
                  <select value={compTipo} onChange={(e) => setCompTipo(e.target.value)}>
                    <option value="">Todas</option>
                    <option value="ingresos">Ingresos</option>
                    <option value="costos">Costos</option>
                    <option value="gastos">Gastos</option>
                    <option value="activo">Activo</option>
                    <option value="pasivo">Pasivo</option>
                  </select>
                </label>
              </div>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void handleExportarComparativoExcel()}
                disabled={!comparativo}
              >
                Exportar a Excel
              </button>
            </div>
          </section>

          {comparativo ? (
            <>
              <section className="kpi-strip">
                <div className="kpi-box">
                  <span className="kpi-label">Presupuestado</span>
                  <strong className="kpi-value">{formatMoney(comparativo.totales.presupuestado)}</strong>
                </div>
                <div className="kpi-box">
                  <span className="kpi-label">Real Contabilizado</span>
                  <strong className="kpi-value">{formatMoney(comparativo.totales.real)}</strong>
                </div>
                <div className="kpi-box kpi-gold">
                  <span className="kpi-label">Variación</span>
                  <strong className="kpi-value">{formatMoney(comparativo.totales.variacion_monto)}</strong>
                </div>
                <div className="kpi-box">
                  <span className="kpi-label">% Ejecución</span>
                  <strong className="kpi-value">{comparativo.totales.ejecucion_porcentaje}%</strong>
                </div>
              </section>

              <section className="panel">
                <h2>Comparativo Mensual (Presupuestado vs. Real)</h2>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
                  {comparativo.por_mes.map((m) => {
                    const pVal = Math.max(0, Number(m.presupuestado))
                    const rVal = Math.max(0, Number(m.real))
                    const pPct = Math.min(100, (pVal / maxBarComparativo) * 100)
                    const rPct = Math.min(100, (rVal / maxBarComparativo) * 100)
                    return (
                      <div key={m.mes} style={{ display: "grid", gridTemplateColumns: "90px 1fr", gap: "0.75rem", alignItems: "center" }}>
                        <strong style={{ fontSize: "0.85rem" }}>{m.mes_nombre}</strong>
                        <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                            <div
                              style={{
                                width: `${pPct}%`,
                                minWidth: pVal > 0 ? "6px" : "0px",
                                height: "10px",
                                borderRadius: "4px",
                                background: "#94a3b8",
                              }}
                            />
                            <span className="muted" style={{ fontSize: "0.78rem" }}>
                              Presup: {formatMoney(m.presupuestado)}
                            </span>
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                            <div
                              style={{
                                width: `${rPct}%`,
                                minWidth: rVal > 0 ? "6px" : "0px",
                                height: "10px",
                                borderRadius: "4px",
                                background: "#0f4c81",
                              }}
                            />
                            <span style={{ fontSize: "0.78rem", fontWeight: 600 }}>
                              Real: {formatMoney(m.real)}
                            </span>
                          </div>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </section>

              <section className="panel">
                <h2>Ejecución por Cuenta Contable</h2>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Cuenta</th>
                        <th>Tipo</th>
                        <th className="money">Presupuestado</th>
                        <th className="money">Real</th>
                        <th className="money">Variación</th>
                        <th className="money">Var. %</th>
                        <th>Semáforo</th>
                      </tr>
                    </thead>
                    <tbody>
                      {comparativo.por_cuenta.map((c) => (
                        <tr key={c.cuenta_id}>
                          <td>
                            <strong>{c.cuenta_codigo}</strong> · {c.cuenta_nombre}
                          </td>
                          <td>{c.tipo}</td>
                          <td className="money">{formatMoney(c.presupuestado)}</td>
                          <td className="money">{formatMoney(c.real)}</td>
                          <td className="money">{formatMoney(c.variacion_monto)}</td>
                          <td className="money">{c.variacion_porcentaje}%</td>
                          <td>
                            <span
                              className={`badge-pill ${
                                c.semaforo === "verde"
                                  ? "badge-ok"
                                  : c.semaforo === "amarillo"
                                    ? "badge-warn"
                                    : "badge-danger"
                              }`}
                            >
                              {c.semaforo === "verde"
                                ? "En meta"
                                : c.semaforo === "amarillo"
                                  ? "Atención"
                                  : "Desviado"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          ) : null}
        </div>
      ) : null}

      {tab === "flujo" ? (
        <div className="page-stack">
          <section className="panel">
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "flex-end" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <span>Año</span>
                <input
                  type="number"
                  min={2000}
                  max={2100}
                  value={flujoAnio}
                  onChange={(e) => setFlujoAnio(e.target.value)}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <span>Mes</span>
                <select value={flujoMes} onChange={(e) => setFlujoMes(e.target.value)}>
                  {MESES_LARGOS.map((nom, idx) => (
                    <option key={nom} value={String(idx + 1)}>
                      {nom}
                    </option>
                  ))}
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <span>Presupuesto base (opcional)</span>
                <select value={flujoPresupId} onChange={(e) => setFlujoPresupId(e.target.value)}>
                  <option value="">Automático (último aprobado del año)</option>
                  {presupuestos.map((p) => (
                    <option key={p.id} value={String(p.id)}>
                      {p.anio} · {p.nombre} (v{p.version})
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </section>

          {flujoData ? (
            <>
              <section className="kpi-strip">
                <div className="kpi-box">
                  <span className="kpi-label">Entradas CxC por Vencer</span>
                  <strong className="kpi-value">{formatMoney(flujoData.totales.entradas_cxc_total)}</strong>
                </div>
                <div className="kpi-box kpi-gold">
                  <span className="kpi-label">Salidas CxP Programadas</span>
                  <strong className="kpi-value">{formatMoney(flujoData.totales.salidas_cxp_programadas_total)}</strong>
                </div>
                <div className="kpi-box kpi-gold">
                  <span className="kpi-label">Gastos Presupuestados</span>
                  <strong className="kpi-value">{formatMoney(flujoData.totales.gastos_presupuestados_total)}</strong>
                </div>
                <div className={`kpi-box ${Number(flujoData.totales.flujo_neto_proyectado) < 0 ? "kpi-red" : ""}`}>
                  <span className="kpi-label">Flujo Neto Proyectado</span>
                  <strong className="kpi-value">{formatMoney(flujoData.totales.flujo_neto_proyectado)}</strong>
                </div>
              </section>

              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: "1rem" }}>
                <section className="panel">
                  <h2>CxC Próximas a Vencer ({flujoData.cxc_detalle.length})</h2>
                  {flujoData.cxc_detalle.length === 0 ? (
                    <p className="muted">Sin facturas de crédito por vencer en {flujoData.mes_nombre}.</p>
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Factura</th>
                            <th>Cliente</th>
                            <th>Vence</th>
                            <th className="money">Saldo</th>
                          </tr>
                        </thead>
                        <tbody>
                          {flujoData.cxc_detalle.map((c) => (
                            <tr key={c.factura_id}>
                              <td>{c.codigo}</td>
                              <td>{c.cliente_nombre}</td>
                              <td>{c.fecha_vencimiento}</td>
                              <td className="money">{formatMoney(c.saldo_pendiente)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                <section className="panel">
                  <h2>CxP Programadas ({flujoData.cxp_detalle.length})</h2>
                  {flujoData.cxp_detalle.length === 0 ? (
                    <p className="muted">Sin pagos CxP programados en {flujoData.mes_nombre}.</p>
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Código</th>
                            <th>Fecha</th>
                            <th>Estado</th>
                            <th className="money">Monto</th>
                          </tr>
                        </thead>
                        <tbody>
                          {flujoData.cxp_detalle.map((p) => (
                            <tr key={p.programacion_id}>
                              <td>{p.codigo}</td>
                              <td>{p.fecha_programada}</td>
                              <td>{p.estado_label}</td>
                              <td className="money">{formatMoney(p.monto_total)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                <section className="panel">
                  <h2>Gastos Presupuestados ({flujoData.gastos_detalle.length})</h2>
                  {flujoData.gastos_detalle.length === 0 ? (
                    <p className="muted">Sin gastos presupuestados para {flujoData.mes_nombre}.</p>
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Cuenta</th>
                            <th>Tipo</th>
                            <th className="money">Presupuesto</th>
                          </tr>
                        </thead>
                        <tbody>
                          {flujoData.gastos_detalle.map((g) => (
                            <tr key={g.cuenta_id}>
                              <td>
                                <strong>{g.cuenta_codigo}</strong> · {g.cuenta_nombre}
                              </td>
                              <td>{g.tipo}</td>
                              <td className="money">{formatMoney(g.monto_presupuestado)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
              </div>
            </>
          ) : null}
        </div>
      ) : null}

      <Modal open={nuevoModalOpen} onClose={() => setNuevoModalOpen(false)} title="Nuevo Presupuesto Anual">
        <form onSubmit={handleCrearPresupuesto} className="page-stack">
          <label>
            Año
            <input
              type="number"
              min={2000}
              max={2100}
              required
              value={nuevoAnio}
              onChange={(e) => setNuevoAnio(e.target.value)}
            />
          </label>
          <label>
            Nombre
            <input
              type="text"
              required
              value={nuevoNombre}
              onChange={(e) => setNuevoNombre(e.target.value)}
              placeholder="Ej. Presupuesto Operativo 2026"
            />
          </label>
          <label>
            Notas
            <textarea
              rows={3}
              value={nuevoNotas}
              onChange={(e) => setNuevoNotas(e.target.value)}
              placeholder="Supuestos o comentarios de la versión…"
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setNuevoModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary" disabled={creating}>
              {creating ? "Creando…" : "Crear Presupuesto"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
