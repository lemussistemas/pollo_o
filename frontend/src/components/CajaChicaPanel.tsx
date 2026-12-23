import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { useAuth } from "../auth/useAuth.ts"
import { BANCOS_HONDURAS } from "../constants/bancos.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"
import { Modal } from "./Modal.tsx"

type FondoCajaChica = {
  id: number
  nombre: string
  responsable_id: number
  responsable_nombre: string
  monto_fijo: string
  saldo_actual: string
  cuenta_contable_id: number | null
  cuenta_contable_codigo: string
  cuenta_contable_nombre: string
  activo: boolean
  egresos_pendientes_count: number
  egresos_pendientes_total: string
  tiene_reposicion_pendiente: boolean
}

type EgresoCajaChica = {
  id: number
  fondo_id: number
  fondo_nombre: string
  fecha: string
  concepto: string
  monto: string
  comprobante_ref: string
  categoria_gasto: string
  categoria_gasto_label: string
  registrado_por_nombre: string
  repuesto: boolean
  reposicion_codigo: string | null
}

type ReposicionCajaChica = {
  id: number
  codigo: string
  fondo_id: number
  fondo_nombre: string
  fecha: string
  monto_repuesto: string
  banco_origen: string
  banco_origen_label: string
  estado: "pendiente" | "aprobada" | "rechazada"
  estado_label: string
  solicitado_por_id: number | null
  solicitado_por_nombre: string
  aprobado_por_nombre: string | null
  partida_contable_id: number | null
  partida_numero: string | null
  egresos_count: number
  observacion: string
}

type CajaChicaPayload = {
  fondos: FondoCajaChica[]
  egresos: EgresoCajaChica[]
  reposiciones: ReposicionCajaChica[]
  categorias: { code: string; label: string }[]
  bancos: { code: string; label: string }[]
  usuarios: { id: number; username: string; nombre: string }[]
  cuentas_contables: { id: number; codigo: string; nombre: string }[]
}

function money(val: string | number | null | undefined) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

export function CajaChicaPanel() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code || ""
  const isGerenciaOrContabilidad = roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador"
  const canOperate = can("caja.operar", "operate") || isGerenciaOrContabilidad

  const [data, setData] = useState<CajaChicaPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  // Filtros de egresos
  const [filtroFondo, setFiltroFondo] = useState("")
  const [filtroRepuesto, setFiltroRepuesto] = useState<"todos" | "pendientes" | "repuestos">("todos")

  // Modal nuevo fondo
  const [showFondoModal, setShowFondoModal] = useState(false)
  const [fondoNombre, setFondoNombre] = useState("")
  const [fondoResponsableId, setFondoResponsableId] = useState("")
  const [fondoMontoFijo, setFondoMontoFijo] = useState("")
  const [fondoCuentaId, setFondoCuentaId] = useState("")

  // Modal egreso
  const [egresoFondo, setEgresoFondo] = useState<FondoCajaChica | null>(null)
  const [egresoFecha, setEgresoFecha] = useState(() => getLocalDateISO())
  const [egresoConcepto, setEgresoConcepto] = useState("")
  const [egresoMonto, setEgresoMonto] = useState("")
  const [egresoComprobante, setEgresoComprobante] = useState("")
  const [egresoCategoria, setEgresoCategoria] = useState("otros")

  // Modal reposición
  const [repFondo, setRepFondo] = useState<FondoCajaChica | null>(null)
  const [repBancoOrigen, setRepBancoOrigen] = useState("")
  const [repObservacion, setRepObservacion] = useState("")

  const loadData = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api<CajaChicaPayload>("/api/caja/caja-chica/")
      setData(res)
      if (!fondoResponsableId && res.usuarios.length > 0) {
        setFondoResponsableId(String(user?.id || res.usuarios[0].id))
      }
      if (!fondoCuentaId && res.cuentas_contables.length > 0) {
        const cajaChicaCta = res.cuentas_contables.find((c) => c.codigo === "1101.03") || res.cuentas_contables[0]
        setFondoCuentaId(String(cajaChicaCta.id))
      }
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo cargar Caja Chica.")
    } finally {
      setLoading(false)
    }
  }, [fondoCuentaId, fondoResponsableId, user?.id])

  useEffect(() => {
    void loadData()
  }, [loadData])

  const fondos = data?.fondos ?? []
  const reposiciones = data?.reposiciones ?? []

  const egresosFiltrados = useMemo(() => {
    const list = data?.egresos ?? []
    return list.filter((e) => {
      if (filtroFondo && String(e.fondo_id) !== filtroFondo) return false
      if (filtroRepuesto === "pendientes" && e.repuesto) return false
      if (filtroRepuesto === "repuestos" && !e.repuesto) return false
      return true
    })
  }, [data?.egresos, filtroFondo, filtroRepuesto])

  const kpis = useMemo(() => {
    const activos = fondos.filter((f) => f.activo)
    const saldoTotal = activos.reduce((acc, f) => acc + Number(f.saldo_actual || 0), 0)
    const porReponer = activos.reduce((acc, f) => acc + Number(f.egresos_pendientes_total || 0), 0)
    const repPendientes = reposiciones.filter((r) => r.estado === "pendiente").length
    return {
      activos: activos.length,
      saldoTotal,
      porReponer,
      repPendientes,
    }
  }, [fondos, reposiciones])

  async function onCreateFondo(e: FormEvent) {
    e.preventDefault()
    if (!fondoNombre.trim()) {
      setError("Ingresa el nombre del fondo de caja chica.")
      return
    }
    if (!fondoResponsableId) {
      setError("Selecciona el responsable del fondo.")
      return
    }
    if (!fondoMontoFijo.trim() || Number(fondoMontoFijo) <= 0) {
      setError("Ingresa un monto fijo mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/caja/caja-chica/fondos/", {
        method: "POST",
        body: JSON.stringify({
          nombre: fondoNombre.trim(),
          responsable_id: Number(fondoResponsableId),
          monto_fijo: fondoMontoFijo,
          cuenta_contable_id: fondoCuentaId ? Number(fondoCuentaId) : null,
        }),
      })
      setSuccess("Fondo de caja chica creado correctamente.")
      setShowFondoModal(false)
      setFondoNombre("")
      setFondoMontoFijo("")
      await loadData()
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo crear el fondo.")
    } finally {
      setSaving(false)
    }
  }

  async function onCreateEgreso(e: FormEvent) {
    e.preventDefault()
    if (!egresoFondo) return
    if (!egresoFecha) {
      setError("Selecciona la fecha del egreso.")
      return
    }
    if (!egresoConcepto.trim()) {
      setError("Ingresa el concepto del egreso.")
      return
    }
    const montoNum = Number(egresoMonto || 0)
    if (!egresoMonto.trim() || !Number.isFinite(montoNum) || montoNum <= 0) {
      setError("Ingresa un monto de egreso mayor a cero.")
      return
    }
    if (montoNum > Number(egresoFondo.saldo_actual)) {
      setError(`El egreso (${money(montoNum)}) excede el saldo disponible (${money(egresoFondo.saldo_actual)}).`)
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/caja/caja-chica/egresos/", {
        method: "POST",
        body: JSON.stringify({
          fondo_id: egresoFondo.id,
          fecha: egresoFecha,
          concepto: egresoConcepto.trim(),
          monto: egresoMonto,
          comprobante_ref: egresoComprobante.trim(),
          categoria_gasto: egresoCategoria,
        }),
      })
      setSuccess("Egreso de caja chica registrado y descontado del fondo.")
      setEgresoFondo(null)
      setEgresoConcepto("")
      setEgresoMonto("")
      setEgresoComprobante("")
      await loadData()
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo registrar el egreso.")
    } finally {
      setSaving(false)
    }
  }

  async function onSolicitarReposicion(e: FormEvent) {
    e.preventDefault()
    if (!repFondo) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/caja/caja-chica/reposiciones/", {
        method: "POST",
        body: JSON.stringify({
          fondo_id: repFondo.id,
          banco_origen: repBancoOrigen,
          observacion: repObservacion.trim(),
        }),
      })
      setSuccess("Solicitud de reposición enviada para aprobación de Gerencia/Contabilidad.")
      setRepFondo(null)
      setRepBancoOrigen("")
      setRepObservacion("")
      await loadData()
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo solicitar la reposición.")
    } finally {
      setSaving(false)
    }
  }

  async function onAprobarReposicion(rep: ReposicionCajaChica) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ partida_numero?: string | null }>(`/api/caja/caja-chica/reposiciones/${rep.id}/aprobar/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setSuccess(
        `Reposición ${rep.codigo} aprobada. Saldo restaurado al fondo fijo${res.partida_numero ? ` y partida ${res.partida_numero} contabilizada` : ""}.`,
      )
      await loadData()
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo aprobar la reposición.")
    } finally {
      setSaving(false)
    }
  }

  async function onRechazarReposicion(rep: ReposicionCajaChica) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/caja/caja-chica/reposiciones/${rep.id}/rechazar/`, {
        method: "POST",
        body: JSON.stringify({ observacion: "Rechazada desde panel de tesorería" }),
      })
      setSuccess(`Reposición ${rep.codigo} rechazada.`)
      await loadData()
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo rechazar la reposición.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="stack">
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <section className="kpi-strip">
        <div className="kpi-box">
          <p className="kpi-label">Fondos activos</p>
          <p className="kpi-value">{kpis.activos}</p>
        </div>
        <div className="kpi-box">
          <p className="kpi-label">Saldo disponible total</p>
          <p className="kpi-value">{money(kpis.saldoTotal)}</p>
        </div>
        <div className="kpi-box kpi-gold">
          <p className="kpi-label">Egresos por reponer</p>
          <p className="kpi-value">{money(kpis.porReponer)}</p>
        </div>
        <div className="kpi-box">
          <p className="kpi-label">Reposiciones pendientes</p>
          <p className="kpi-value">{kpis.repPendientes}</p>
        </div>
      </section>

      <section className="panel">
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h2>Fondos de Caja Chica</h2>
            <p className="perm-help">Fondos fijos asignados por responsable, control de saldo y reposiciones.</p>
          </div>
          {isGerenciaOrContabilidad ? (
            <button type="button" className="button" onClick={() => setShowFondoModal(true)}>
              + Nuevo fondo
            </button>
          ) : null}
        </div>

        {loading && fondos.length === 0 ? (
          <p className="perm-help">Cargando fondos de caja chica...</p>
        ) : fondos.length === 0 ? (
          <p className="perm-help">No hay fondos de caja chica registrados.</p>
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(270px, 1fr))", gap: "0.85rem" }}>
            {fondos.map((f) => {
              const fijo = Number(f.monto_fijo || 0)
              const saldo = Number(f.saldo_actual || 0)
              const pct = fijo > 0 ? Math.max(0, Math.min(100, (saldo / fijo) * 100)) : 0
              const canOperateThis = canOperate || f.responsable_id === user?.id
              return (
                <div
                  key={f.id}
                  style={{
                    border: "1px solid #d5e0ef",
                    borderRadius: "10px",
                    padding: "0.9rem",
                    background: "#ffffff",
                    display: "grid",
                    gap: "0.55rem",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "0.5rem", flexWrap: "wrap" }}>
                    <div>
                      <strong style={{ fontSize: "1rem" }}>{f.nombre}</strong>
                      <div className="perm-help">
                        Responsable: <strong>{f.responsable_nombre}</strong>
                      </div>
                      {f.cuenta_contable_codigo ? (
                        <div className="perm-help">
                          Cuenta: {f.cuenta_contable_codigo} · {f.cuenta_contable_nombre}
                        </div>
                      ) : null}
                    </div>
                    <span className={f.activo ? "badge-pill badge-ok" : "badge-pill"}>
                      {f.activo ? "Activo" : "Inactivo"}
                    </span>
                  </div>

                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.85rem", marginBottom: "0.25rem" }}>
                      <span>
                        Saldo: <strong>{money(f.saldo_actual)}</strong>
                      </span>
                      <span className="perm-help">Fijo: {money(f.monto_fijo)}</span>
                    </div>
                    <div style={{ height: "8px", borderRadius: "999px", background: "#e2e8f0", overflow: "hidden" }}>
                      <div
                        style={{
                          width: `${pct}%`,
                          height: "100%",
                          background: pct < 25 ? "#dc2626" : pct < 55 ? "#d97706" : "#16a34a",
                        }}
                      />
                    </div>
                    <div className="perm-help" style={{ marginTop: "0.25rem" }}>
                      Pendiente por reponer: <strong>{money(f.egresos_pendientes_total)}</strong> ({f.egresos_pendientes_count} egresos)
                    </div>
                  </div>

                  {canOperateThis && f.activo ? (
                    <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => {
                          setEgresoFondo(f)
                          setEgresoMonto("")
                          setEgresoConcepto("")
                          setEgresoComprobante("")
                        }}
                      >
                        - Registrar egreso
                      </button>
                      <button
                        type="button"
                        className="button"
                        disabled={f.egresos_pendientes_count === 0 || f.tiene_reposicion_pendiente}
                        onClick={() => {
                          setRepFondo(f)
                          setRepBancoOrigen("")
                          setRepObservacion("")
                        }}
                      >
                        {f.tiene_reposicion_pendiente ? "Reposición pendiente" : "Solicitar reposición"}
                      </button>
                    </div>
                  ) : null}
                </div>
              )
            })}
          </div>
        )}
      </section>

      <section className="panel">
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h2>Reposiciones de Caja Chica</h2>
            <p className="perm-help">Aprobación segregada (anti auto-aprobación) con generación automática de partida contable.</p>
          </div>
        </div>
        {reposiciones.length === 0 ? (
          <p className="perm-help">Aún no hay reposiciones registradas.</p>
        ) : (
          <div style={{ display: "grid", gap: "0.65rem" }}>
            {reposiciones.map((r) => (
              <div
                key={r.id}
                style={{
                  border: "1px solid #e2e8f0",
                  borderRadius: "8px",
                  padding: "0.75rem 0.9rem",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "0.75rem",
                  flexWrap: "wrap",
                  background: "#fff",
                }}
              >
                <div style={{ minWidth: "220px", flex: "1 1 260px" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                    <strong>{r.codigo}</strong>
                    <span>· {r.fondo_nombre}</span>
                    <span
                      className={
                        r.estado === "aprobada"
                          ? "badge-pill badge-ok"
                          : r.estado === "pendiente"
                            ? "badge-pill badge-warn"
                            : "badge-pill badge-danger"
                      }
                    >
                      {r.estado_label}
                    </span>
                    {r.partida_numero ? <span className="badge-pill badge-info">Partida {r.partida_numero}</span> : null}
                  </div>
                  <div className="perm-help">
                    Fecha: {fmtDate(r.fecha)} · Origen: <strong>{r.banco_origen_label}</strong> · Solicitado por: {r.solicitado_por_nombre}
                    {r.aprobado_por_nombre ? ` · Resuelto por: ${r.aprobado_por_nombre}` : ""}
                  </div>
                  {r.observacion ? <div className="perm-help">Obs: {r.observacion}</div> : null}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                  <strong style={{ fontSize: "1rem" }}>{money(r.monto_repuesto)}</strong>
                  {r.estado === "pendiente" && isGerenciaOrContabilidad ? (
                    <>
                      <button
                        type="button"
                        className="button"
                        disabled={saving || r.solicitado_por_id === user?.id}
                        title={
                          r.solicitado_por_id === user?.id
                            ? "Segregación: otro usuario de Gerencia/Contabilidad debe aprobar esta reposición"
                            : "Aprobar reposición y generar partida contable"
                        }
                        onClick={() => void onAprobarReposicion(r)}
                      >
                        Aprobar y contabilizar
                      </button>
                      <button
                        type="button"
                        className="button button-quiet"
                        disabled={saving}
                        onClick={() => void onRechazarReposicion(r)}
                      >
                        Rechazar
                      </button>
                    </>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="panel">
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h2>Historial de Egresos</h2>
            <p className="perm-help">Comprobantes menores pagados desde los fondos de caja chica.</p>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <select value={filtroFondo} onChange={(e) => setFiltroFondo(e.target.value)} aria-label="Filtrar por fondo">
              <option value="">Todos los fondos</option>
              {fondos.map((f) => (
                <option key={f.id} value={String(f.id)}>
                  {f.nombre}
                </option>
              ))}
            </select>
            <select
              value={filtroRepuesto}
              onChange={(e) => setFiltroRepuesto(e.target.value as "todos" | "pendientes" | "repuestos")}
              aria-label="Filtrar por estado"
            >
              <option value="todos">Todos los estados</option>
              <option value="pendientes">Pendientes de reponer</option>
              <option value="repuestos">Ya repuestos</option>
            </select>
          </div>
        </div>

        {egresosFiltrados.length === 0 ? (
          <p className="perm-help">No hay egresos para los filtros seleccionados.</p>
        ) : (
          <div style={{ display: "grid", gap: "0.5rem" }}>
            {egresosFiltrados.map((eg) => (
              <div
                key={eg.id}
                style={{
                  border: "1px solid #e2e8f0",
                  borderRadius: "8px",
                  padding: "0.65rem 0.85rem",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "0.75rem",
                  flexWrap: "wrap",
                  background: "#fff",
                }}
              >
                <div style={{ minWidth: "200px", flex: "1 1 240px" }}>
                  <div>
                    <strong>{eg.concepto}</strong>{" "}
                    <span className="badge-pill">{eg.categoria_gasto_label}</span>
                  </div>
                  <div className="perm-help">
                    {fmtDate(eg.fecha)} · {eg.fondo_nombre} · Ref: {eg.comprobante_ref || "S/N"} · Por: {eg.registrado_por_nombre}
                  </div>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                  <strong>{money(eg.monto)}</strong>
                  {eg.repuesto ? (
                    <span className="badge-pill badge-ok">Repuesto {eg.reposicion_codigo || ""}</span>
                  ) : (
                    <span className="badge-pill badge-warn">Pendiente</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <Modal open={showFondoModal} onClose={() => setShowFondoModal(false)} title="Nuevo fondo de caja chica" maxWidthClass="max-w-md">
        <form onSubmit={onCreateFondo} noValidate className="stack">
          <div className="field">
            <label>Nombre del fondo</label>
            <input
              type="text"
              required
              placeholder="Ej. Caja Chica Administración"
              value={fondoNombre}
              onChange={(e) => setFondoNombre(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Responsable</label>
            <select value={fondoResponsableId} onChange={(e) => setFondoResponsableId(e.target.value)} required>
              {(data?.usuarios ?? []).map((u) => (
                <option key={u.id} value={String(u.id)}>
                  {u.nombre} ({u.username})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Monto fijo (L)</label>
            <input
              type="text"
              inputMode="decimal"
              required
              placeholder="0.00"
              value={fondoMontoFijo}
              onChange={(e) => setFondoMontoFijo(sanitizeMoneyInput(e.target.value))}
              onBlur={() => setFondoMontoFijo(formatMoneyBlur(fondoMontoFijo))}
            />
          </div>
          <div className="field">
            <label>Cuenta contable</label>
            <select value={fondoCuentaId} onChange={(e) => setFondoCuentaId(e.target.value)}>
              {(data?.cuentas_contables ?? []).map((c) => (
                <option key={c.id} value={String(c.id)}>
                  {c.codigo} · {c.nombre}
                </option>
              ))}
            </select>
          </div>
          <div className="modal-actions">
            <button type="button" className="button button-quiet" onClick={() => setShowFondoModal(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving}>
              {saving ? "Guardando..." : "Crear fondo"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(egresoFondo)}
        onClose={() => setEgresoFondo(null)}
        title={egresoFondo ? `Registrar egreso · ${egresoFondo.nombre}` : "Registrar egreso"}
        maxWidthClass="max-w-md"
      >
        <form onSubmit={onCreateEgreso} noValidate className="stack">
          {egresoFondo ? (
            <p className="perm-help">
              Saldo disponible: <strong>{money(egresoFondo.saldo_actual)}</strong>
            </p>
          ) : null}
          <div className="field">
            <label>Fecha</label>
            <input type="date" required value={egresoFecha} onChange={(e) => setEgresoFecha(e.target.value)} />
          </div>
          <div className="field">
            <label>Categoría de gasto</label>
            <select value={egresoCategoria} onChange={(e) => setEgresoCategoria(e.target.value)}>
              {(data?.categorias ?? []).map((c) => (
                <option key={c.code} value={c.code}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Concepto</label>
            <input
              type="text"
              required
              placeholder="Ej. Compra de combustible / papelería"
              value={egresoConcepto}
              onChange={(e) => setEgresoConcepto(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Monto (L)</label>
            <input
              type="text"
              inputMode="decimal"
              required
              placeholder="0.00"
              value={egresoMonto}
              onChange={(e) => setEgresoMonto(sanitizeMoneyInput(e.target.value))}
              onBlur={() => setEgresoMonto(formatMoneyBlur(egresoMonto))}
            />
          </div>
          <div className="field">
            <label>Comprobante / Referencia</label>
            <input
              type="text"
              placeholder="Factura, recibo o vale"
              value={egresoComprobante}
              onChange={(e) => setEgresoComprobante(e.target.value)}
            />
          </div>
          <div className="modal-actions">
            <button type="button" className="button button-quiet" onClick={() => setEgresoFondo(null)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving}>
              {saving ? "Registrando..." : "Guardar egreso"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(repFondo)}
        onClose={() => setRepFondo(null)}
        title={repFondo ? `Solicitar reposición · ${repFondo.nombre}` : "Solicitar reposición"}
        maxWidthClass="max-w-md"
      >
        <form onSubmit={onSolicitarReposicion} noValidate className="stack">
          {repFondo ? (
            <p className="perm-help">
              Se repondrán <strong>{repFondo.egresos_pendientes_count} egresos</strong> por un total de{" "}
              <strong>{money(repFondo.egresos_pendientes_total)}</strong> para restaurar el fondo a{" "}
              <strong>{money(repFondo.monto_fijo)}</strong>.
            </p>
          ) : null}
          <div className="field">
            <label>Origen de fondos para reposición</label>
            <select value={repBancoOrigen} onChange={(e) => setRepBancoOrigen(e.target.value)}>
              <option value="">Caja General (1101.01)</option>
              {BANCOS_HONDURAS.map((b) => (
                <option key={b.code} value={b.code}>
                  {b.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Observación</label>
            <textarea
              rows={2}
              placeholder="Detalle opcional para Gerencia/Contabilidad"
              value={repObservacion}
              onChange={(e) => setRepObservacion(e.target.value)}
            />
          </div>
          <div className="modal-actions">
            <button type="button" className="button button-quiet" onClick={() => setRepFondo(null)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving}>
              {saving ? "Enviando..." : "Solicitar reposición"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
