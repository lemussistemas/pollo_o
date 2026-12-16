import { useCallback, useEffect, useState } from "react"
import type { ChangeEvent, FormEvent } from "react"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { BANCOS_HONDURAS } from "../constants/bancos.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"
import { Modal } from "./Modal.tsx"

type ExtractoResumenItem = {
  id: number
  banco: string
  banco_label: string
  periodo_mes: number
  periodo_anio: number
  saldo_inicial_banco: string
  saldo_final_banco: string
  estado: "abierto" | "conciliado"
  estado_label: string
  nombre_archivo: string
  total_lineas: number
  conciliadas: number
  pendientes: number
  diferencia_conciliacion: string
}

type SugerenciaCruce = {
  origen: "cliente" | "proveedor"
  pago_id: number | null
  pago_proveedor_id: number | null
  fecha: string
  documento: string
  contraparte: string
  referencia: string
  monto: string
  score: number
  motivo: string
}

type LineaExtracto = {
  id: number
  fecha: string
  descripcion: string
  referencia: string
  monto: string
  tipo: "credito" | "debito"
  tipo_label: string
  conciliado: boolean
  pago_vinculado_id: number | null
  pago_proveedor_vinculado_id: number | null
  vinculo_resumen: string | null
  nota_conciliacion: string
  conciliado_por: string | null
  sugerencias: SugerenciaCruce[]
}

type PartidaTransitoLibro = {
  origen: "cliente" | "proveedor"
  pago_id: number | null
  pago_proveedor_id: number | null
  tipo: "credito" | "debito"
  fecha: string
  documento: string
  contraparte: string
  referencia: string
  monto: string
}

type ExtractoDetalle = {
  id: number
  banco: string
  banco_label: string
  periodo_mes: number
  periodo_anio: number
  saldo_inicial_banco: string
  saldo_final_banco: string
  estado: "abierto" | "conciliado"
  estado_label: string
  nombre_archivo: string
  creado_por: string
  cerrado_por: string | null
  resumen: {
    total_lineas: number
    conciliadas: number
    pendientes: number
    total_creditos_banco: string
    total_debitos_banco: string
    saldo_calculado_banco: string
    diferencia_extracto: string
    diferencia_conciliacion: string
    en_transito_banco_count: number
    en_transito_libros_count: number
    puede_cerrar: boolean
  }
  lineas: LineaExtracto[]
  en_transito_banco: LineaExtracto[]
  en_transito_libros: PartidaTransitoLibro[]
}

type PreviewResponse = {
  nombre_archivo: string
  headers: string[]
  preview_rows: string[][]
  total_rows: number
  sugerencia_mapeo: {
    col_fecha: number | null
    col_descripcion: number | null
    col_referencia: number | null
    col_debito: number | null
    col_credito: number | null
    col_monto: number | null
    col_tipo: number | null
  }
}

function money(val: string | number | null | undefined) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

const MESES = [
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

export function ConciliacionBancariaPanel() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code || ""
  const canOperate = can("caja.operar", "operate") || roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador"

  const [extractos, setExtractos] = useState<ExtractoResumenItem[]>([])
  const [selected, setSelected] = useState<ExtractoDetalle | null>(null)
  const [subTab, setSubTab] = useState<"movimientos" | "transito">("movimientos")
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  // Modal importar extracto
  const [showImport, setShowImport] = useState(false)
  const [impBanco, setImpBanco] = useState<string>(BANCOS_HONDURAS[0].code)
  const [impMes, setImpMes] = useState(() => String(new Date().getMonth() + 1))
  const [impAnio, setImpAnio] = useState(() => String(new Date().getFullYear()))
  const [impSaldoIni, setImpSaldoIni] = useState("0.00")
  const [impSaldoFin, setImpSaldoFin] = useState("0.00")
  const [impFile, setImpFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<PreviewResponse | null>(null)
  const [colFecha, setColFecha] = useState("")
  const [colDesc, setColDesc] = useState("")
  const [colRef, setColRef] = useState("")
  const [colDebito, setColDebito] = useState("")
  const [colCredito, setColCredito] = useState("")
  const [colMonto, setColMonto] = useState("")
  const [colTipo, setColTipo] = useState("")

  // Modal conciliación manual
  const [manualLine, setManualLine] = useState<LineaExtracto | null>(null)
  const [manualNota, setManualNota] = useState("")
  const [manualLibroKey, setManualLibroKey] = useState("")

  const loadList = useCallback(async (selectId?: number) => {
    setLoading(true)
    try {
      const res = await api<{ extractos: ExtractoResumenItem[] }>("/api/caja/conciliacion/extractos/")
      setExtractos(res.extractos)
      const targetId = selectId ?? (res.extractos.length > 0 ? res.extractos[0].id : null)
      if (targetId) {
        const det = await api<ExtractoDetalle>(`/api/caja/conciliacion/extractos/${targetId}/`)
        setSelected(det)
      } else {
        setSelected(null)
      }
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudieron cargar las conciliaciones bancarias.")
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadList()
  }, [loadList])

  async function selectExtracto(id: number) {
    setError("")
    try {
      const det = await api<ExtractoDetalle>(`/api/caja/conciliacion/extractos/${id}/`)
      setSelected(det)
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el extracto.")
    }
  }

  async function onPickFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] || null
    setImpFile(file)
    setPreview(null)
    if (!file) return
    setError("")
    const fd = new FormData()
    fd.append("file", file)
    try {
      const prev = await api<PreviewResponse>("/api/caja/conciliacion/previsualizar/", {
        method: "POST",
        body: fd,
      })
      setPreview(prev)
      const m = prev.sugerencia_mapeo
      setColFecha(m.col_fecha !== null ? String(m.col_fecha) : "")
      setColDesc(m.col_descripcion !== null ? String(m.col_descripcion) : "")
      setColRef(m.col_referencia !== null ? String(m.col_referencia) : "")
      setColDebito(m.col_debito !== null ? String(m.col_debito) : "")
      setColCredito(m.col_credito !== null ? String(m.col_credito) : "")
      setColMonto(m.col_monto !== null ? String(m.col_monto) : "")
      setColTipo(m.col_tipo !== null ? String(m.col_tipo) : "")
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "No se pudo leer el archivo seleccionado.")
    }
  }

  async function onImportSubmit(e: FormEvent) {
    e.preventDefault()
    if (!impFile) {
      setError("Seleccione un archivo Excel (.xlsx) o CSV.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const fd = new FormData()
      fd.append("file", impFile)
      fd.append("banco", impBanco)
      fd.append("periodo_mes", impMes)
      fd.append("periodo_anio", impAnio)
      fd.append("saldo_inicial_banco", impSaldoIni || "0.00")
      fd.append("saldo_final_banco", impSaldoFin || "0.00")
      if (colFecha !== "") fd.append("col_fecha", colFecha)
      if (colDesc !== "") fd.append("col_descripcion", colDesc)
      if (colRef !== "") fd.append("col_referencia", colRef)
      if (colDebito !== "") fd.append("col_debito", colDebito)
      if (colCredito !== "") fd.append("col_credito", colCredito)
      if (colMonto !== "") fd.append("col_monto", colMonto)
      if (colTipo !== "") fd.append("col_tipo", colTipo)

      const created = await api<ExtractoDetalle>("/api/caja/conciliacion/extractos/", {
        method: "POST",
        body: fd,
      })
      setSuccess(`Extracto importado con ${created.resumen.total_lineas} movimientos.`)
      setShowImport(false)
      setImpFile(null)
      setPreview(null)
      await loadList(created.id)
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "No se pudo importar el extracto.")
    } finally {
      setSaving(false)
    }
  }

  async function onAutoConciliar() {
    if (!selected) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ conciliadas_auto: number; extracto: ExtractoDetalle }>(
        `/api/caja/conciliacion/extractos/${selected.id}/auto-conciliar/`,
        { method: "POST", body: JSON.stringify({}) },
      )
      setSelected(res.extracto)
      setSuccess(`Auto-conciliación completada: ${res.conciliadas_auto} cruce(s) vinculado(s).`)
      await loadList(selected.id)
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "Error en auto-conciliación.")
    } finally {
      setSaving(false)
    }
  }

  async function onVincularSugerencia(lineaId: number, sug: SugerenciaCruce) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const det = await api<ExtractoDetalle>(`/api/caja/conciliacion/lineas/${lineaId}/conciliar/`, {
        method: "POST",
        body: JSON.stringify({
          accion: "conciliar",
          pago_id: sug.pago_id,
          pago_proveedor_id: sug.pago_proveedor_id,
          nota_conciliacion: sug.motivo,
        }),
      })
      setSelected(det)
      setSuccess("Movimiento conciliado correctamente.")
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "No se pudo conciliar el movimiento.")
    } finally {
      setSaving(false)
    }
  }

  async function onManualConciliar(e: FormEvent) {
    e.preventDefault()
    if (!manualLine) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      let pagoId: number | null = null
      let pagoProvId: number | null = null
      if (manualLibroKey.startsWith("cliente:")) {
        pagoId = Number(manualLibroKey.split(":")[1])
      } else if (manualLibroKey.startsWith("proveedor:")) {
        pagoProvId = Number(manualLibroKey.split(":")[1])
      }
      const det = await api<ExtractoDetalle>(`/api/caja/conciliacion/lineas/${manualLine.id}/conciliar/`, {
        method: "POST",
        body: JSON.stringify({
          accion: "conciliar",
          pago_id: pagoId,
          pago_proveedor_id: pagoProvId,
          nota_conciliacion: manualNota.trim() || "Conciliación manual",
        }),
      })
      setSelected(det)
      setManualLine(null)
      setManualNota("")
      setManualLibroKey("")
      setSuccess("Línea conciliada manualmente.")
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "No se pudo conciliar manualmente.")
    } finally {
      setSaving(false)
    }
  }

  async function onDesconciliar(lineaId: number) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const det = await api<ExtractoDetalle>(`/api/caja/conciliacion/lineas/${lineaId}/conciliar/`, {
        method: "POST",
        body: JSON.stringify({ accion: "desconciliar" }),
      })
      setSelected(det)
      setSuccess("Conciliación revertida.")
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "No se pudo revertir la conciliación.")
    } finally {
      setSaving(false)
    }
  }

  async function onCerrarConciliacion() {
    if (!selected) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const det = await api<ExtractoDetalle>(`/api/caja/conciliacion/extractos/${selected.id}/cerrar/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setSelected(det)
      setSuccess("Conciliación bancaria cerrada exitosamente con diferencia L 0.00.")
      await loadList(det.id)
    } catch (err: unknown) {
      setError(err instanceof ApiError ? err.message : "No se pudo cerrar la conciliación.")
    } finally {
      setSaving(false)
    }
  }

  const colOptions = (preview?.headers ?? []).map((h, i) => ({ value: String(i), label: `${i + 1}: ${h}` }))

  return (
    <div className="stack">
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <section className="panel">
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h2>Extractos Bancarios Importados</h2>
            <p className="perm-help">Importa estados de cuenta (Excel/CSV), cruza transferencias y cierra con diferencia 0.00.</p>
          </div>
          {canOperate ? (
            <button type="button" className="button" onClick={() => setShowImport(true)}>
              + Importar extracto (Excel/CSV)
            </button>
          ) : null}
        </div>

        {loading && extractos.length === 0 ? (
          <p className="perm-help">Cargando extractos bancarios...</p>
        ) : extractos.length === 0 ? (
          <p className="perm-help">No hay extractos bancarios importados todavía.</p>
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: "0.65rem" }}>
            {extractos.map((ex) => {
              const isSel = selected?.id === ex.id
              return (
                <button
                  key={ex.id}
                  type="button"
                  onClick={() => void selectExtracto(ex.id)}
                  style={{
                    textAlign: "left",
                    padding: "0.75rem",
                    borderRadius: "8px",
                    border: isSel ? "2px solid #0f766e" : "1px solid #d5e0ef",
                    background: isSel ? "#f0fdfa" : "#fff",
                    cursor: "pointer",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
                    <strong>{ex.banco_label}</strong>
                    <span className={ex.estado === "conciliado" ? "badge-pill badge-ok" : "badge-pill badge-warn"}>
                      {ex.estado_label}
                    </span>
                  </div>
                  <div className="perm-help">
                    Periodo: {MESES[(ex.periodo_mes - 1) % 12]} {ex.periodo_anio}
                  </div>
                  <div className="perm-help">
                    {ex.conciliadas}/{ex.total_lineas} conciliadas · Dif: <strong>{money(ex.diferencia_conciliacion)}</strong>
                  </div>
                </button>
              )
            })}
          </div>
        )}
      </section>

      {selected ? (
        <>
          <section className="kpi-strip">
            <div className="kpi-box">
              <p className="kpi-label">Saldo inicial banco</p>
              <p className="kpi-value">{money(selected.saldo_inicial_banco)}</p>
            </div>
            <div className="kpi-box">
              <p className="kpi-label">Créditos / Débitos</p>
              <p className="kpi-value" style={{ fontSize: "0.95rem" }}>
                +{money(selected.resumen.total_creditos_banco)} / -{money(selected.resumen.total_debitos_banco)}
              </p>
            </div>
            <div className="kpi-box">
              <p className="kpi-label">Saldo final banco</p>
              <p className="kpi-value">{money(selected.saldo_final_banco)}</p>
            </div>
            <div className="kpi-box">
              <p className="kpi-label">Diferencia conciliación</p>
              <p
                className="kpi-value"
                style={{
                  color: Number(selected.resumen.diferencia_conciliacion) === 0 ? "#15803d" : "#b45309",
                }}
              >
                {money(selected.resumen.diferencia_conciliacion)}
              </p>
            </div>
          </section>

          <section className="panel">
            <div className="page-head" style={{ marginBottom: "0.75rem" }}>
              <div>
                <h2>
                  {selected.banco_label} · {MESES[(selected.periodo_mes - 1) % 12]} {selected.periodo_anio}
                </h2>
                <p className="perm-help">
                  {selected.resumen.conciliadas} de {selected.resumen.total_lineas} líneas conciliadas ·{" "}
                  En tránsito banco: {selected.resumen.en_transito_banco_count} · En tránsito libros:{" "}
                  {selected.resumen.en_transito_libros_count}
                </p>
              </div>
              {selected.estado === "abierto" && canOperate ? (
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="button button-quiet"
                    disabled={saving || selected.resumen.pendientes === 0}
                    onClick={() => void onAutoConciliar()}
                  >
                    Auto-conciliar sugerencias
                  </button>
                  <button
                    type="button"
                    className="button"
                    disabled={saving || !selected.resumen.puede_cerrar}
                    title={
                      selected.resumen.puede_cerrar
                        ? "Cerrar conciliación con diferencia 0.00"
                        : "Concilia todas las líneas y verifica que la diferencia sea 0.00 para cerrar"
                    }
                    onClick={() => void onCerrarConciliacion()}
                  >
                    Cerrar conciliación
                  </button>
                </div>
              ) : (
                <span className="badge-pill badge-ok">Conciliación cerrada</span>
              )}
            </div>

            <div className="tabs-bar" style={{ marginBottom: "0.9rem", flexWrap: "wrap" }}>
              <button
                type="button"
                className={subTab === "movimientos" ? "tab-btn tab-active" : "tab-btn"}
                onClick={() => setSubTab("movimientos")}
              >
                Movimientos del extracto ({selected.lineas.length})
              </button>
              <button
                type="button"
                className={subTab === "transito" ? "tab-btn tab-active" : "tab-btn"}
                onClick={() => setSubTab("transito")}
              >
                Partidas en tránsito ({selected.resumen.en_transito_banco_count + selected.resumen.en_transito_libros_count})
              </button>
            </div>

            {subTab === "movimientos" ? (
              <div style={{ display: "grid", gap: "0.65rem" }}>
                {selected.lineas.map((l) => (
                  <div
                    key={l.id}
                    style={{
                      border: l.conciliado ? "1px solid #bbf7d0" : "1px solid #e2e8f0",
                      background: l.conciliado ? "#f0fdf4" : "#fff",
                      borderRadius: "8px",
                      padding: "0.75rem 0.9rem",
                      display: "grid",
                      gap: "0.45rem",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                      <div>
                        <strong>{l.descripcion}</strong>{" "}
                        <span className={l.tipo === "credito" ? "badge-pill badge-ok" : "badge-pill badge-warn"}>
                          {l.tipo === "credito" ? "Crédito" : "Débito"}
                        </span>{" "}
                        <span className={l.conciliado ? "badge-pill badge-ok" : "badge-pill"}>
                          {l.conciliado ? "Conciliado" : "Pendiente"}
                        </span>
                        <div className="perm-help">
                          {fmtDate(l.fecha)} · Ref: {l.referencia || "S/N"}
                        </div>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong style={{ fontSize: "1rem" }}>{money(l.monto)}</strong>
                        {selected.estado === "abierto" && canOperate ? (
                          l.conciliado ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onDesconciliar(l.id)}
                            >
                              Desconciliar
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => {
                                setManualLine(l)
                                setManualNota("")
                                setManualLibroKey("")
                              }}
                            >
                              Conciliar manual
                            </button>
                          )
                        ) : null}
                      </div>
                    </div>

                    {l.conciliado && (l.vinculo_resumen || l.nota_conciliacion) ? (
                      <div className="perm-help">
                        {l.vinculo_resumen ? <strong>{l.vinculo_resumen}</strong> : null}
                        {l.vinculo_resumen && l.nota_conciliacion ? " · " : ""}
                        {l.nota_conciliacion}
                      </div>
                    ) : null}

                    {!l.conciliado && l.sugerencias.length > 0 && selected.estado === "abierto" && canOperate ? (
                      <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", alignItems: "center" }}>
                        <span className="perm-help">Sugerencias:</span>
                        {l.sugerencias.map((s, idx) => (
                          <button
                            key={idx}
                            type="button"
                            className="button button-quiet"
                            disabled={saving}
                            style={{ fontSize: "0.8rem", padding: "0.25rem 0.55rem" }}
                            onClick={() => void onVincularSugerencia(l.id, s)}
                          >
                            Vincular {s.documento} ({s.contraparte}) · {s.motivo}
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            ) : (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: "1rem" }}>
                <div>
                  <h3 style={{ marginBottom: "0.5rem" }}>En Banco, no conciliado en Libros ({selected.en_transito_banco.length})</h3>
                  {selected.en_transito_banco.length === 0 ? (
                    <p className="perm-help">Sin partidas pendientes del banco.</p>
                  ) : (
                    <div style={{ display: "grid", gap: "0.45rem" }}>
                      {selected.en_transito_banco.map((b) => (
                        <div key={b.id} style={{ border: "1px solid #e2e8f0", borderRadius: "6px", padding: "0.55rem 0.75rem" }}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                            <strong>{b.descripcion}</strong>
                            <strong>{money(b.monto)}</strong>
                          </div>
                          <div className="perm-help">
                            {fmtDate(b.fecha)} · {b.tipo === "credito" ? "Crédito" : "Débito"} · Ref: {b.referencia || "S/N"}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div>
                  <h3 style={{ marginBottom: "0.5rem" }}>En Libros, no reflejado en Banco ({selected.en_transito_libros.length})</h3>
                  {selected.en_transito_libros.length === 0 ? (
                    <p className="perm-help">Sin partidas en tránsito en libros.</p>
                  ) : (
                    <div style={{ display: "grid", gap: "0.45rem" }}>
                      {selected.en_transito_libros.map((lb, idx) => (
                        <div key={idx} style={{ border: "1px solid #e2e8f0", borderRadius: "6px", padding: "0.55rem 0.75rem" }}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                            <strong>
                              {lb.documento} · {lb.contraparte}
                            </strong>
                            <strong>{money(lb.monto)}</strong>
                          </div>
                          <div className="perm-help">
                            {fmtDate(lb.fecha)} · {lb.tipo === "credito" ? "Cobro cliente" : "Pago proveedor"} · Ref:{" "}
                            {lb.referencia || "S/N"}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </section>
        </>
      ) : null}

      <Modal open={showImport} onClose={() => setShowImport(false)} title="Importar extracto bancario (Excel / CSV)" maxWidthClass="max-w-3xl">
        <form onSubmit={onImportSubmit} className="stack">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: "0.65rem" }}>
            <div className="field">
              <label>Banco</label>
              <select value={impBanco} onChange={(e) => setImpBanco(e.target.value)}>
                {BANCOS_HONDURAS.map((b) => (
                  <option key={b.code} value={b.code}>
                    {b.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>Mes</label>
              <select value={impMes} onChange={(e) => setImpMes(e.target.value)}>
                {MESES.map((m, idx) => (
                  <option key={idx + 1} value={String(idx + 1)}>
                    {m}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>Año</label>
              <input type="number" min={2000} max={2100} value={impAnio} onChange={(e) => setImpAnio(e.target.value)} required />
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "0.65rem" }}>
            <div className="field">
              <label>Saldo inicial banco (L)</label>
              <input
                type="text"
                inputMode="decimal"
                value={impSaldoIni}
                onChange={(e) => setImpSaldoIni(sanitizeMoneyInput(e.target.value))}
                onBlur={() => setImpSaldoIni(formatMoneyBlur(impSaldoIni))}
              />
            </div>
            <div className="field">
              <label>Saldo final banco (L)</label>
              <input
                type="text"
                inputMode="decimal"
                value={impSaldoFin}
                onChange={(e) => setImpSaldoFin(sanitizeMoneyInput(e.target.value))}
                onBlur={() => setImpSaldoFin(formatMoneyBlur(impSaldoFin))}
              />
            </div>
          </div>

          <div className="field">
            <label>Archivo de estado de cuenta (.xlsx o .csv)</label>
            <input type="file" accept=".xlsx,.xlsm,.csv,.txt" onChange={(e) => void onPickFile(e)} required />
          </div>

          {preview ? (
            <div className="stack" style={{ border: "1px solid #d5e0ef", borderRadius: "8px", padding: "0.75rem", background: "#f8fafc" }}>
              <strong>Mapeo de columnas ({preview.total_rows} filas detectadas)</strong>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: "0.5rem" }}>
                <div className="field">
                  <label>Fecha *</label>
                  <select value={colFecha} onChange={(e) => setColFecha(e.target.value)} required>
                    <option value="">— Seleccionar —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Descripción</label>
                  <select value={colDesc} onChange={(e) => setColDesc(e.target.value)}>
                    <option value="">— Opcional —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Referencia</label>
                  <select value={colRef} onChange={(e) => setColRef(e.target.value)}>
                    <option value="">— Opcional —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Débito</label>
                  <select value={colDebito} onChange={(e) => setColDebito(e.target.value)}>
                    <option value="">— Opcional —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Crédito</label>
                  <select value={colCredito} onChange={(e) => setColCredito(e.target.value)}>
                    <option value="">— Opcional —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Monto único</label>
                  <select value={colMonto} onChange={(e) => setColMonto(e.target.value)}>
                    <option value="">— Si no hay Déb/Créd —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label>Tipo (Déb/Créd)</label>
                  <select value={colTipo} onChange={(e) => setColTipo(e.target.value)}>
                    <option value="">— Opcional —</option>
                    {colOptions.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {preview.preview_rows.length > 0 ? (
                <div style={{ display: "grid", gap: "0.3rem", fontSize: "0.8rem" }}>
                  <span className="perm-help">Vista previa (primeras filas):</span>
                  {preview.preview_rows.slice(0, 3).map((row, rIdx) => (
                    <div key={rIdx} style={{ background: "#fff", padding: "0.35rem 0.5rem", borderRadius: "4px", border: "1px solid #e2e8f0" }}>
                      {row.join(" | ")}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}

          <div className="modal-actions">
            <button type="button" className="button button-quiet" onClick={() => setShowImport(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving || !impFile}>
              {saving ? "Importando..." : "Importar extracto"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(manualLine)}
        onClose={() => setManualLine(null)}
        title="Conciliación manual de movimiento"
        maxWidthClass="max-w-md"
      >
        <form onSubmit={onManualConciliar} className="stack">
          {manualLine ? (
            <p className="perm-help">
              <strong>{manualLine.descripcion}</strong> · {fmtDate(manualLine.fecha)} ·{" "}
              <strong>{money(manualLine.monto)}</strong> ({manualLine.tipo === "credito" ? "Crédito" : "Débito"})
            </p>
          ) : null}
          {selected && manualLine ? (
            <div className="field">
              <label>Vincular a pago en libros (opcional)</label>
              <select value={manualLibroKey} onChange={(e) => setManualLibroKey(e.target.value)}>
                <option value="">Sin vínculo (comisión bancaria / ajuste / cargo directo)</option>
                {selected.en_transito_libros
                  .filter((lb) => lb.tipo === manualLine.tipo)
                  .map((lb, idx) => (
                    <option
                      key={idx}
                      value={lb.pago_id ? `cliente:${lb.pago_id}` : `proveedor:${lb.pago_proveedor_id}`}
                    >
                      {lb.documento} · {lb.contraparte} · {money(lb.monto)} ({fmtDate(lb.fecha)})
                    </option>
                  ))}
              </select>
            </div>
          ) : null}
          <div className="field">
            <label>Nota / Justificación</label>
            <input
              type="text"
              placeholder="Ej. Comisión bancaria mensual o transferencia verificada"
              value={manualNota}
              onChange={(e) => setManualNota(e.target.value)}
            />
          </div>
          <div className="modal-actions">
            <button type="button" className="button button-quiet" onClick={() => setManualLine(null)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving}>
              {saving ? "Guardando..." : "Marcar conciliado"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
