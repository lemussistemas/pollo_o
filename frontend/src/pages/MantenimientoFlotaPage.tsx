import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"

import {
  ApiError,
  actualizarOrdenMantenimiento,
  crearOrdenMantenimiento,
  crearPlanMantenimiento,
  eliminarPlanMantenimiento,
  fetchMantenimientoResumen,
  fetchReporteCostosMantenimiento,
  registrarKilometrajeFlota,
} from "../api.ts"
import type {
  MantenimientoResumenResponse,
  OrdenMantenimientoItem,
  PlanMantenimientoItem,
  ReporteCostosMantenimientoResponse,
  VehiculoMantenimientoResumen,
} from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { getLocalDateISO } from "../date.ts"
import { Modal } from "../components/Modal.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"

const moneyFmt = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function formatMoney(val: string | number | null | undefined): string {
  const num = Number(val ?? 0)
  return Number.isFinite(num) ? moneyFmt.format(num) : "L 0.00"
}

function todayIso(): string {
  return getLocalDateISO()
}

type TabKey = "flota" | "ordenes" | "costos"

export function MantenimientoFlotaPage() {
  const { user } = useAuth()
  const roleCode = user?.role?.code ?? ""
  const isGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")

  const [tab, setTab] = useState<TabKey>("flota")
  const [resumen, setResumen] = useState<MantenimientoResumenResponse | null>(null)
  const [reporte, setReporte] = useState<ReporteCostosMantenimientoResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [feedback, setFeedback] = useState("")

  // Filtros de órdenes
  const [filtroVehiculo, setFiltroVehiculo] = useState<string>("")
  const [filtroEstado, setFiltroEstado] = useState<string>("")

  // Filtros de reporte de costos
  const [filtroMes, setFiltroMes] = useState<string>("")
  const [filtroDesde, setFiltroDesde] = useState<string>("")
  const [filtroHasta, setFiltroHasta] = useState<string>("")

  // Modal Kilometraje
  const [kmModalVehiculo, setKmModalVehiculo] = useState<VehiculoMantenimientoResumen | null>(null)
  const [kmValor, setKmValor] = useState("")
  const [kmOrigen, setKmOrigen] = useState<"manual" | "ruta">("manual")
  const [kmFecha, setKmFecha] = useState(todayIso())
  const [kmObs, setKmObs] = useState("")
  const [savingKm, setSavingKm] = useState(false)

  // Modal Plan Preventivo
  const [planModalOpen, setPlanModalOpen] = useState(false)
  const [planVehiculo, setPlanVehiculo] = useState("")
  const [planServicio, setPlanServicio] = useState("")
  const [planCadaKm, setPlanCadaKm] = useState("")
  const [planCadaDias, setPlanCadaDias] = useState("")
  const [planUltimoKm, setPlanUltimoKm] = useState("")
  const [planUltimaFecha, setPlanUltimaFecha] = useState(todayIso())
  const [planAlertaKm, setPlanAlertaKm] = useState("500")
  const [planAlertaDias, setPlanAlertaDias] = useState("7")
  const [savingPlan, setSavingPlan] = useState(false)

  // Modal Orden de Mantenimiento
  const [ordenModalOpen, setOrdenModalOpen] = useState(false)
  const [ordenVehiculo, setOrdenVehiculo] = useState("")
  const [ordenTipo, setOrdenTipo] = useState<"preventivo" | "correctivo">("correctivo")
  const [ordenPlanId, setOrdenPlanId] = useState("")
  const [ordenTallerId, setOrdenTallerId] = useState("")
  const [ordenCompraId, setOrdenCompraId] = useState("")
  const [ordenFechaIngreso, setOrdenFechaIngreso] = useState(todayIso())
  const [ordenKmIngreso, setOrdenKmIngreso] = useState("")
  const [ordenManoObra, setOrdenManoObra] = useState("")
  const [ordenRepuestos, setOrdenRepuestos] = useState("")
  const [ordenDesc, setOrdenDesc] = useState("")
  const [savingOrden, setSavingOrden] = useState(false)

  const cargarResumen = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const data = await fetchMantenimientoResumen()
      setResumen(data)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el módulo de mantenimiento.")
    } finally {
      setLoading(false)
    }
  }, [])

  const cargarCostos = useCallback(async () => {
    try {
      const data = await fetchReporteCostosMantenimiento({
        mes: filtroMes || undefined,
        fecha_desde: filtroDesde || undefined,
        fecha_hasta: filtroHasta || undefined,
      })
      setReporte(data)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el reporte de costos.")
    }
  }, [filtroMes, filtroDesde, filtroHasta])

  useEffect(() => {
    void cargarResumen()
  }, [cargarResumen])

  useEffect(() => {
    if (tab === "costos") {
      void cargarCostos()
    }
  }, [tab, cargarCostos])

  const kpis = useMemo(() => {
    const vehiculos = resumen?.vehiculos ?? []
    const alertas = resumen?.alertas ?? []
    const ordenes = resumen?.ordenes ?? []
    return {
      totalVehiculos: vehiculos.length,
      enMantenimiento: vehiculos.filter((v) => v.en_mantenimiento).length,
      vencidas: alertas.filter((a) => a.estado_alerta === "vencido").length,
      proximas: alertas.filter((a) => a.estado_alerta === "proximo").length,
      ordenesAbiertas: ordenes.filter((o) => o.estado === "abierta" || o.estado === "en_proceso").length,
    }
  }, [resumen])

  const ordenesFiltradas = useMemo(() => {
    const list = resumen?.ordenes ?? []
    return list.filter((o) => {
      if (filtroVehiculo && String(o.vehiculo) !== filtroVehiculo) return false
      if (filtroEstado && o.estado !== filtroEstado) return false
      return true
    })
  }, [resumen, filtroVehiculo, filtroEstado])

  const { sortedItems: sortedPlanes, sortConfig: planSort, requestSort: sortPlan } = useSortableData(
    resumen?.planes ?? [],
    {
      vehiculo: (p) => `${p.vehiculo_codigo} ${p.vehiculo_nombre}`,
      estado: (p) => (p.activo ? "Activo" : "Inactivo"),
    },
  )

  const { sortedItems: sortedOrdenes, sortConfig: ordSort, requestSort: sortOrd } = useSortableData(
    ordenesFiltradas,
    {
      vehiculo: (o) => `${o.vehiculo_codigo} ${o.vehiculo_nombre}`,
      taller: (o) => o.taller_nombre || "",
      estado: (o) => o.estado_label || o.estado,
    },
  )

  const { sortedItems: sortedReporteVeh, sortConfig: repSort, requestSort: sortRep } = useSortableData(
    reporte?.vehiculos ?? [],
    {
      vehiculo: (r) => `${r.vehiculo_codigo} ${r.vehiculo_nombre}`,
    },
  )

  const planesDelVehiculoSeleccionado = useMemo(() => {
    if (!ordenVehiculo) return []
    return (resumen?.planes ?? []).filter((p) => String(p.vehiculo) === ordenVehiculo && p.activo)
  }, [resumen, ordenVehiculo])

  function abrirModalKm(v: VehiculoMantenimientoResumen) {
    setKmModalVehiculo(v)
    setKmValor(String(v.kilometraje_actual || 0))
    setKmOrigen("manual")
    setKmFecha(todayIso())
    setKmObs("")
    setError("")
  }

  async function handleGuardarKm(e: FormEvent) {
    e.preventDefault()
    if (!kmModalVehiculo) return
    const kmNum = Number(kmValor)
    if (!Number.isFinite(kmNum) || kmNum < 0) {
      setError("Ingrese un kilometraje válido.")
      return
    }
    setSavingKm(true)
    setError("")
    try {
      await registrarKilometrajeFlota({
        vehiculo: kmModalVehiculo.id,
        kilometraje: Math.round(kmNum),
        origen: kmOrigen,
        fecha: kmFecha || undefined,
        observaciones: kmObs.trim(),
      })
      setFeedback(`Kilometraje actualizado para ${kmModalVehiculo.nombre}.`)
      setKmModalVehiculo(null)
      await cargarResumen()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo registrar el kilometraje.")
    } finally {
      setSavingKm(false)
    }
  }

  function abrirModalPlan(vehiculoId?: number) {
    const defaultV = vehiculoId ?? resumen?.vehiculos[0]?.id ?? ""
    const vObj = resumen?.vehiculos.find((x) => x.id === Number(defaultV))
    setPlanVehiculo(defaultV ? String(defaultV) : "")
    setPlanServicio("")
    setPlanCadaKm("5000")
    setPlanCadaDias("90")
    setPlanUltimoKm(vObj ? String(vObj.kilometraje_actual) : "0")
    setPlanUltimaFecha(todayIso())
    setPlanAlertaKm("500")
    setPlanAlertaDias("7")
    setPlanModalOpen(true)
    setError("")
  }

  async function handleCrearPlan(e: FormEvent) {
    e.preventDefault()
    if (!planVehiculo || !planServicio.trim()) {
      setError("Seleccione un vehículo y escriba el nombre del servicio.")
      return
    }
    setSavingPlan(true)
    setError("")
    try {
      await crearPlanMantenimiento({
        vehiculo: Number(planVehiculo),
        nombre_servicio: planServicio.trim(),
        cada_km: planCadaKm ? Number(planCadaKm) : null,
        cada_dias: planCadaDias ? Number(planCadaDias) : null,
        ultimo_km: planUltimoKm ? Number(planUltimoKm) : 0,
        ultima_fecha: planUltimaFecha || undefined,
        alerta_km_previo: planAlertaKm ? Number(planAlertaKm) : 500,
        alerta_dias_previo: planAlertaDias ? Number(planAlertaDias) : 7,
      })
      setFeedback("Plan de mantenimiento preventivo creado.")
      setPlanModalOpen(false)
      await cargarResumen()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo crear el plan preventivo.")
    } finally {
      setSavingPlan(false)
    }
  }

  async function handleEliminarPlan(plan: PlanMantenimientoItem) {
    if (!window.confirm(`¿Eliminar el plan "${plan.nombre_servicio}" de ${plan.vehiculo_nombre}?`)) return
    setError("")
    try {
      await eliminarPlanMantenimiento(plan.id)
      setFeedback("Plan preventivo eliminado.")
      await cargarResumen()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo eliminar el plan.")
    }
  }

  function abrirModalOrden(opts?: { vehiculoId?: number; plan?: PlanMantenimientoItem }) {
    const vid = opts?.plan?.vehiculo ?? opts?.vehiculoId ?? resumen?.vehiculos[0]?.id ?? ""
    const vObj = resumen?.vehiculos.find((x) => x.id === Number(vid))
    setOrdenVehiculo(vid ? String(vid) : "")
    setOrdenTipo(opts?.plan ? "preventivo" : "correctivo")
    setOrdenPlanId(opts?.plan ? String(opts.plan.id) : "")
    setOrdenTallerId("")
    setOrdenCompraId("")
    setOrdenFechaIngreso(todayIso())
    setOrdenKmIngreso(vObj ? String(vObj.kilometraje_actual) : "0")
    setOrdenManoObra("")
    setOrdenRepuestos("")
    setOrdenDesc(opts?.plan ? `Servicio preventivo: ${opts.plan.nombre_servicio}` : "")
    setOrdenModalOpen(true)
    setError("")
  }

  async function handleCrearOrden(e: FormEvent) {
    e.preventDefault()
    if (!ordenVehiculo || !ordenDesc.trim()) {
      setError("Seleccione un vehículo y describa el mantenimiento.")
      return
    }
    setSavingOrden(true)
    setError("")
    try {
      await crearOrdenMantenimiento({
        vehiculo: Number(ordenVehiculo),
        tipo: ordenTipo,
        plan_preventivo: ordenPlanId ? Number(ordenPlanId) : null,
        taller_proveedor: ordenTallerId ? Number(ordenTallerId) : null,
        compra_vinculada: ordenCompraId ? Number(ordenCompraId) : null,
        fecha_ingreso: ordenFechaIngreso || undefined,
        kilometraje_ingreso: ordenKmIngreso ? Number(ordenKmIngreso) : 0,
        costo_mano_obra: ordenManoObra || "0",
        costo_repuestos: ordenRepuestos || "0",
        descripcion: ordenDesc.trim(),
        estado: "abierta",
      })
      setFeedback("Orden de mantenimiento registrada y estado del vehículo sincronizado.")
      setOrdenModalOpen(false)
      await cargarResumen()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo crear la orden de mantenimiento.")
    } finally {
      setSavingOrden(false)
    }
  }

  async function handleCambiarEstadoOrden(
    orden: OrdenMantenimientoItem,
    nuevoEstado: "en_proceso" | "completada" | "cancelada"
  ) {
    setError("")
    try {
      await actualizarOrdenMantenimiento(orden.id, {
        estado: nuevoEstado,
        fecha_salida: nuevoEstado === "completada" ? todayIso() : undefined,
      })
      setFeedback(`Orden ${orden.codigo} actualizada a ${nuevoEstado.replace("_", " ")}.`)
      await cargarResumen()
      if (tab === "costos") await cargarCostos()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo actualizar la orden.")
    }
  }

  return (
    <div className="page-stack">
      <header
        className="page-header"
        style={{ display: "flex", flexWrap: "wrap", gap: "1rem", justifyContent: "space-between", alignItems: "center" }}
      >
        <div>
          <h1>Mantenimiento de Flota</h1>
          <p className="subtitle">
            Control de kilometraje, alertas preventivas, órdenes de taller y costo acumulado por camión.
          </p>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
          {isGerencia ? (
            <>
              <button type="button" className="btn-secondary" onClick={() => abrirModalPlan()}>
                + Plan Preventivo
              </button>
              <button type="button" className="btn-primary" onClick={() => abrirModalOrden()}>
                + Orden de Reparación
              </button>
            </>
          ) : null}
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

      <section className="kpi-strip" aria-label="Indicadores de mantenimiento">
        <div className="kpi-box">
          <span className="kpi-label">Flota Activa</span>
          <strong className="kpi-value">{kpis.totalVehiculos}</strong>
        </div>
        <div className="kpi-box kpi-gold">
          <span className="kpi-label">En Mantenimiento</span>
          <strong className="kpi-value">{kpis.enMantenimiento}</strong>
        </div>
        <div className="kpi-box kpi-red">
          <span className="kpi-label">Alertas Vencidas</span>
          <strong className="kpi-value">{kpis.vencidas}</strong>
        </div>
        <div className="kpi-box kpi-gold">
          <span className="kpi-label">Alertas Próximas</span>
          <strong className="kpi-value">{kpis.proximas}</strong>
        </div>
        <div className="kpi-box">
          <span className="kpi-label">Órdenes Abiertas</span>
          <strong className="kpi-value">{kpis.ordenesAbiertas}</strong>
        </div>
      </section>

      <nav className="tab-bar" aria-label="Vistas de mantenimiento">
        <button
          type="button"
          className={`tab-btn ${tab === "flota" ? "active" : ""}`}
          onClick={() => setTab("flota")}
        >
          Flota y Alertas
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "ordenes" ? "active" : ""}`}
          onClick={() => setTab("ordenes")}
        >
          Órdenes de Reparación ({resumen?.ordenes.length ?? 0})
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "costos" ? "active" : ""}`}
          onClick={() => setTab("costos")}
        >
          Costos por Camión
        </button>
      </nav>

      {loading && !resumen ? <p className="boot">Cargando información de flota…</p> : null}

      {tab === "flota" && resumen ? (
        <div className="page-stack">
          <section className="panel">
            <div className="panel-head" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
              <h2>Alertas de Mantenimiento Preventivo ({resumen.alertas.length})</h2>
            </div>
            {resumen.alertas.length === 0 ? (
              <p className="muted">Todos los planes preventivos de la flota están al día.</p>
            ) : (
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))",
                  gap: "0.75rem",
                }}
              >
                {resumen.alertas.map((alerta) => (
                  <article
                    key={alerta.id}
                    style={{
                      border: "1px solid var(--border-color, #e2e8f0)",
                      borderRadius: "10px",
                      padding: "0.85rem",
                      background: alerta.estado_alerta === "vencido" ? "rgba(220, 38, 38, 0.05)" : "rgba(217, 119, 6, 0.06)",
                      display: "flex",
                      flexDirection: "column",
                      gap: "0.5rem",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                      <strong>
                        {alerta.vehiculo_codigo} · {alerta.vehiculo_nombre}
                      </strong>
                      <span className={`badge-pill ${alerta.estado_alerta === "vencido" ? "badge-danger" : "badge-warn"}`}>
                        {alerta.estado_alerta === "vencido" ? "Vencido" : "Próximo"}
                      </span>
                    </div>
                    <div style={{ fontSize: "0.95rem", fontWeight: 600 }}>{alerta.nombre_servicio}</div>
                    <div className="muted" style={{ fontSize: "0.85rem" }}>
                      {alerta.motivo}
                    </div>
                    {isGerencia ? (
                      <div style={{ marginTop: "auto", paddingTop: "0.25rem" }}>
                        <button
                          type="button"
                          className="btn-secondary"
                          onClick={() => abrirModalOrden({ plan: alerta })}
                        >
                          Programar Orden
                        </button>
                      </div>
                    ) : null}
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="panel">
            <h2>Unidades de Flota ({resumen.vehiculos.length})</h2>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(270px, 1fr))",
                gap: "0.85rem",
              }}
            >
              {resumen.vehiculos.map((v) => (
                <article
                  key={v.id}
                  style={{
                    border: "1px solid var(--border-color, #e2e8f0)",
                    borderRadius: "12px",
                    padding: "1rem",
                    display: "flex",
                    flexDirection: "column",
                    gap: "0.55rem",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "0.5rem" }}>
                    <div>
                      <div className="muted" style={{ fontSize: "0.8rem" }}>
                        {v.codigo} · {v.tipo_label}
                      </div>
                      <strong style={{ fontSize: "1.05rem" }}>{v.nombre}</strong>
                    </div>
                    <span className={`badge-pill ${v.en_mantenimiento ? "badge-warn" : "badge-ok"}`}>
                      {v.en_mantenimiento ? "En mantenimiento" : "Disponible"}
                    </span>
                  </div>

                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.9rem" }}>
                    <span className="muted">Kilometraje actual:</span>
                    <strong>{v.kilometraje_actual.toLocaleString("es-HN")} km</strong>
                  </div>

                  {v.en_mantenimiento && v.motivo_mantenimiento ? (
                    <div className="muted" style={{ fontSize: "0.82rem" }}>
                      Motivo: {v.motivo_mantenimiento}
                    </div>
                  ) : null}

                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", fontSize: "0.82rem" }}>
                    {v.ordenes_abiertas > 0 ? (
                      <span className="badge-pill badge-info">{v.ordenes_abiertas} orden(es) abierta(s)</span>
                    ) : null}
                    {v.alertas_count > 0 ? (
                      <span className={`badge-pill ${v.tiene_vencidas ? "badge-danger" : "badge-warn"}`}>
                        {v.alertas_count} alerta(s)
                      </span>
                    ) : null}
                  </div>

                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "auto", paddingTop: "0.35rem" }}>
                    <button type="button" className="btn-secondary" onClick={() => abrirModalKm(v)}>
                      Registrar Km
                    </button>
                    {isGerencia ? (
                      <button type="button" className="btn-primary" onClick={() => abrirModalOrden({ vehiculoId: v.id })}>
                        Nueva Orden
                      </button>
                    ) : null}
                  </div>
                </article>
              ))}
            </div>
          </section>

          <section className="panel">
            <h2>Planes de Mantenimiento Preventivo ({resumen.planes.length})</h2>
            {resumen.planes.length === 0 ? (
              <p className="muted">No hay planes preventivos configurados todavía.</p>
            ) : (
              <TableFullscreenContainer title="Planes de Mantenimiento Preventivo">
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <SortableTh label="Vehículo" sortKey="vehiculo" sortConfig={planSort} onSort={sortPlan} />
                      <SortableTh label="Servicio" sortKey="nombre_servicio" sortConfig={planSort} onSort={sortPlan} />
                      <SortableTh label="Frecuencia" sortKey="cada_km" sortConfig={planSort} onSort={sortPlan} />
                      <SortableTh label="Próximo Km" sortKey="proximo_km" sortConfig={planSort} onSort={sortPlan} />
                      <SortableTh label="Próxima Fecha" sortKey="proxima_fecha" sortConfig={planSort} onSort={sortPlan} />
                      <SortableTh label="Estado" sortKey="estado" sortConfig={planSort} onSort={sortPlan} />
                      {isGerencia ? <th>Acciones</th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {sortedPlanes.map((p) => (
                      <tr key={p.id}>
                        <td>
                          <strong>{p.vehiculo_codigo}</strong> · {p.vehiculo_nombre}
                        </td>
                        <td>{p.nombre_servicio}</td>
                        <td>
                          {[p.cada_km ? `Cada ${p.cada_km.toLocaleString("es-HN")} km` : null, p.cada_dias ? `Cada ${p.cada_dias} días` : null]
                            .filter(Boolean)
                            .join(" / ")}
                        </td>
                        <td>{p.proximo_km !== null ? `${p.proximo_km.toLocaleString("es-HN")} km` : "—"}</td>
                        <td>{p.proxima_fecha ?? "—"}</td>
                        <td>
                          <span
                            className={`badge-pill ${
                              p.estado_alerta === "vencido"
                                ? "badge-danger"
                                : p.estado_alerta === "proximo"
                                  ? "badge-warn"
                                  : "badge-ok"
                            }`}
                          >
                            {p.estado_alerta === "vencido" ? "Vencido" : p.estado_alerta === "proximo" ? "Próximo" : "Al día"}
                          </span>
                        </td>
                        {isGerencia ? (
                          <td>
                            <button type="button" className="btn-secondary" onClick={() => void handleEliminarPlan(p)}>
                              Eliminar
                            </button>
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              </TableFullscreenContainer>
            )}
          </section>
        </div>
      ) : null}

      {tab === "ordenes" && resumen ? (
        <TableFullscreenContainer title="Órdenes de Reparación">
        <section className="panel">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem" }}>
            <h2 style={{ margin: 0 }}>Órdenes de Reparación</h2>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem" }}>
              <select value={filtroVehiculo} onChange={(e) => setFiltroVehiculo(e.target.value)} aria-label="Filtrar por vehículo">
                <option value="">Todos los vehículos</option>
                {resumen.vehiculos.map((v) => (
                  <option key={v.id} value={String(v.id)}>
                    {v.codigo} · {v.nombre}
                  </option>
                ))}
              </select>
              <select value={filtroEstado} onChange={(e) => setFiltroEstado(e.target.value)} aria-label="Filtrar por estado">
                <option value="">Todos los estados</option>
                <option value="abierta">Abierta</option>
                <option value="en_proceso">En proceso</option>
                <option value="completada">Completada</option>
                <option value="cancelada">Cancelada</option>
              </select>
            </div>
          </div>

          {ordenesFiltradas.length === 0 ? (
            <p className="muted">No hay órdenes que coincidan con el filtro.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Orden" sortKey="codigo" sortConfig={ordSort} onSort={sortOrd} />
                    <SortableTh label="Vehículo" sortKey="vehiculo" sortConfig={ordSort} onSort={sortOrd} />
                    <SortableTh label="Tipo / Descripción" sortKey="tipo_label" sortConfig={ordSort} onSort={sortOrd} />
                    <SortableTh label="Taller / Compra" sortKey="taller" sortConfig={ordSort} onSort={sortOrd} />
                    <SortableTh label="Ingreso / Salida" sortKey="fecha_ingreso" sortConfig={ordSort} onSort={sortOrd} />
                    <SortableTh label="Mano Obra" sortKey="costo_mano_obra" sortConfig={ordSort} onSort={sortOrd} align="right" className="money" />
                    <SortableTh label="Repuestos" sortKey="costo_repuestos" sortConfig={ordSort} onSort={sortOrd} align="right" className="money" />
                    <SortableTh label="Total" sortKey="costo_total" sortConfig={ordSort} onSort={sortOrd} align="right" className="money" />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={ordSort} onSort={sortOrd} />
                    {isGerencia ? <th>Acciones</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {sortedOrdenes.map((o) => (
                    <tr key={o.id}>
                      <td>
                        <strong>{o.codigo}</strong>
                      </td>
                      <td>
                        {o.vehiculo_codigo} · {o.vehiculo_nombre}
                        <div className="muted" style={{ fontSize: "0.8rem" }}>
                          {o.kilometraje_ingreso.toLocaleString("es-HN")} km
                        </div>
                      </td>
                      <td>
                        <span className="badge-pill badge-info">{o.tipo_label}</span>
                        <div style={{ marginTop: "0.25rem" }}>{o.descripcion}</div>
                      </td>
                      <td>
                        <div>{o.taller_nombre || "Interno / Sin taller"}</div>
                        {o.compra_codigo ? (
                          <div className="muted" style={{ fontSize: "0.8rem" }}>
                            Compra {o.compra_codigo} ({o.compra_factura})
                          </div>
                        ) : null}
                      </td>
                      <td>
                        <div>Ing: {o.fecha_ingreso}</div>
                        <div className="muted" style={{ fontSize: "0.8rem" }}>
                          Sal: {o.fecha_salida ?? "—"}
                        </div>
                      </td>
                      <td className="money">{formatMoney(o.costo_mano_obra)}</td>
                      <td className="money">{formatMoney(o.costo_repuestos)}</td>
                      <td className="money">
                        <strong>{formatMoney(o.costo_total)}</strong>
                      </td>
                      <td>
                        <span
                          className={`badge-pill ${
                            o.estado === "completada"
                              ? "badge-ok"
                              : o.estado === "cancelada"
                                ? "badge-muted"
                                : "badge-warn"
                          }`}
                        >
                          {o.estado_label}
                        </span>
                      </td>
                      {isGerencia ? (
                        <td>
                          <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                            {o.estado === "abierta" ? (
                              <button
                                type="button"
                                className="btn-secondary"
                                onClick={() => void handleCambiarEstadoOrden(o, "en_proceso")}
                              >
                                Iniciar
                              </button>
                            ) : null}
                            {o.estado === "abierta" || o.estado === "en_proceso" ? (
                              <>
                                <button
                                  type="button"
                                  className="btn-primary"
                                  onClick={() => void handleCambiarEstadoOrden(o, "completada")}
                                >
                                  Completar
                                </button>
                                <button
                                  type="button"
                                  className="btn-secondary"
                                  onClick={() => void handleCambiarEstadoOrden(o, "cancelada")}
                                >
                                  Cancelar
                                </button>
                              </>
                            ) : null}
                          </div>
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        </TableFullscreenContainer>
      ) : null}

      {tab === "costos" ? (
        <div className="page-stack">
          <section className="panel">
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "flex-end" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <span>Mes</span>
                <input
                  type="month"
                  value={filtroMes}
                  onChange={(e) => {
                    setFiltroMes(e.target.value)
                    if (e.target.value) {
                      setFiltroDesde("")
                      setFiltroHasta("")
                    }
                  }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <span>Desde</span>
                <input
                  type="date"
                  value={filtroDesde}
                  onChange={(e) => {
                    setFiltroDesde(e.target.value)
                    if (e.target.value) setFiltroMes("")
                  }}
                />
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <span>Hasta</span>
                <input
                  type="date"
                  value={filtroHasta}
                  onChange={(e) => {
                    setFiltroHasta(e.target.value)
                    if (e.target.value) setFiltroMes("")
                  }}
                />
              </label>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setFiltroMes("")
                  setFiltroDesde("")
                  setFiltroHasta("")
                }}
              >
                Limpiar filtros
              </button>
            </div>
          </section>

          {reporte ? (
            <>
              <section className="kpi-strip">
                <div className="kpi-box">
                  <span className="kpi-label">Órdenes en Periodo</span>
                  <strong className="kpi-value">{reporte.totales.total_ordenes}</strong>
                </div>
                <div className="kpi-box">
                  <span className="kpi-label">Mano de Obra</span>
                  <strong className="kpi-value">{formatMoney(reporte.totales.total_mano_obra)}</strong>
                </div>
                <div className="kpi-box">
                  <span className="kpi-label">Repuestos</span>
                  <strong className="kpi-value">{formatMoney(reporte.totales.total_repuestos)}</strong>
                </div>
                <div className="kpi-box kpi-gold">
                  <span className="kpi-label">Costo Total Flota</span>
                  <strong className="kpi-value">{formatMoney(reporte.totales.total_costo)}</strong>
                </div>
              </section>

              <section className="panel">
                <h2>Costo Acumulado por Camión</h2>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <SortableTh label="Vehículo" sortKey="vehiculo" sortConfig={repSort} onSort={sortRep} />
                        <SortableTh label="Órdenes" sortKey="ordenes_count" sortConfig={repSort} onSort={sortRep} />
                        <SortableTh label="Km Recorridos" sortKey="km_recorridos" sortConfig={repSort} onSort={sortRep} />
                        <SortableTh label="Mano de Obra" sortKey="costo_mano_obra" sortConfig={repSort} onSort={sortRep} align="right" className="money" />
                        <SortableTh label="Repuestos" sortKey="costo_repuestos" sortConfig={repSort} onSort={sortRep} align="right" className="money" />
                        <SortableTh label="Costo Total" sortKey="costo_total" sortConfig={repSort} onSort={sortRep} align="right" className="money" />
                        <SortableTh label="Costo / Km" sortKey="costo_por_km" sortConfig={repSort} onSort={sortRep} align="right" className="money" />
                      </tr>
                    </thead>
                    <tbody>
                      {sortedReporteVeh.map((row) => (
                        <tr key={row.vehiculo_id}>
                          <td>
                            <strong>{row.vehiculo_codigo}</strong> · {row.vehiculo_nombre}
                          </td>
                          <td>{row.ordenes_count}</td>
                          <td>{row.km_recorridos.toLocaleString("es-HN")} km</td>
                          <td className="money">{formatMoney(row.costo_mano_obra)}</td>
                          <td className="money">{formatMoney(row.costo_repuestos)}</td>
                          <td className="money">
                            <strong>{formatMoney(row.costo_total)}</strong>
                          </td>
                          <td className="money">{formatMoney(row.costo_por_km)} / km</td>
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

      <Modal
        open={Boolean(kmModalVehiculo)}
        onClose={() => setKmModalVehiculo(null)}
        title={kmModalVehiculo ? `Registrar Kilometraje · ${kmModalVehiculo.nombre}` : "Registrar Kilometraje"}
      >
        <form onSubmit={handleGuardarKm} className="page-stack">
          <label>
            Kilometraje
            <input type="number" min={0} required value={kmValor} onChange={(e) => setKmValor(e.target.value)} />
          </label>
          <label>
            Origen
            <select value={kmOrigen} onChange={(e) => setKmOrigen(e.target.value as "manual" | "ruta")}>
              <option value="manual">Manual</option>
              <option value="ruta">Ruta</option>
            </select>
          </label>
          <label>
            Fecha
            <input type="date" value={kmFecha} onChange={(e) => setKmFecha(e.target.value)} required />
          </label>
          <label>
            Observaciones
            <input
              type="text"
              value={kmObs}
              onChange={(e) => setKmObs(e.target.value)}
              placeholder="Ej. Lectura de odómetro al cierre de ruta"
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setKmModalVehiculo(null)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary" disabled={savingKm}>
              {savingKm ? "Guardando…" : "Guardar Kilometraje"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={planModalOpen} onClose={() => setPlanModalOpen(false)} title="Nuevo Plan de Mantenimiento Preventivo">
        <form onSubmit={handleCrearPlan} className="page-stack">
          <label>
            Vehículo
            <select value={planVehiculo} onChange={(e) => setPlanVehiculo(e.target.value)} required>
              <option value="">Seleccione…</option>
              {(resumen?.vehiculos ?? []).map((v) => (
                <option key={v.id} value={String(v.id)}>
                  {v.codigo} · {v.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Nombre del servicio
            <input
              type="text"
              value={planServicio}
              onChange={(e) => setPlanServicio(e.target.value)}
              placeholder="Ej. Cambio de aceite y filtros"
              required
            />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
            <label>
              Cada (km)
              <input type="number" min={1} value={planCadaKm} onChange={(e) => setPlanCadaKm(e.target.value)} />
            </label>
            <label>
              Cada (días)
              <input type="number" min={1} value={planCadaDias} onChange={(e) => setPlanCadaDias(e.target.value)} />
            </label>
            <label>
              Último km
              <input type="number" min={0} value={planUltimoKm} onChange={(e) => setPlanUltimoKm(e.target.value)} />
            </label>
            <label>
              Última fecha
              <input type="date" value={planUltimaFecha} onChange={(e) => setPlanUltimaFecha(e.target.value)} />
            </label>
            <label>
              Alerta previa (km)
              <input type="number" min={0} value={planAlertaKm} onChange={(e) => setPlanAlertaKm(e.target.value)} />
            </label>
            <label>
              Alerta previa (días)
              <input type="number" min={0} value={planAlertaDias} onChange={(e) => setPlanAlertaDias(e.target.value)} />
            </label>
          </div>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setPlanModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary" disabled={savingPlan}>
              {savingPlan ? "Guardando…" : "Crear Plan"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={ordenModalOpen} onClose={() => setOrdenModalOpen(false)} title="Nueva Orden de Mantenimiento">
        <form onSubmit={handleCrearOrden} className="page-stack">
          <label>
            Vehículo
            <select
              value={ordenVehiculo}
              onChange={(e) => {
                setOrdenVehiculo(e.target.value)
                const vObj = resumen?.vehiculos.find((x) => String(x.id) === e.target.value)
                if (vObj) setOrdenKmIngreso(String(vObj.kilometraje_actual))
              }}
              required
            >
              <option value="">Seleccione…</option>
              {(resumen?.vehiculos ?? []).map((v) => (
                <option key={v.id} value={String(v.id)}>
                  {v.codigo} · {v.nombre}
                </option>
              ))}
            </select>
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
            <label>
              Tipo
              <select value={ordenTipo} onChange={(e) => setOrdenTipo(e.target.value as "preventivo" | "correctivo")}>
                <option value="correctivo">Correctivo</option>
                <option value="preventivo">Preventivo</option>
              </select>
            </label>
            <label>
              Plan preventivo (opcional)
              <select value={ordenPlanId} onChange={(e) => setOrdenPlanId(e.target.value)}>
                <option value="">Ninguno</option>
                {planesDelVehiculoSeleccionado.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.nombre_servicio}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Fecha ingreso
              <input type="date" value={ordenFechaIngreso} onChange={(e) => setOrdenFechaIngreso(e.target.value)} required />
            </label>
            <label>
              Km ingreso
              <input type="number" min={0} value={ordenKmIngreso} onChange={(e) => setOrdenKmIngreso(e.target.value)} />
            </label>
            <label>
              Taller / Proveedor
              <select value={ordenTallerId} onChange={(e) => setOrdenTallerId(e.target.value)}>
                <option value="">Interno / Sin taller</option>
                {(resumen?.proveedores ?? []).map((prov) => (
                  <option key={prov.id} value={String(prov.id)}>
                    {prov.nombre}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Compra vinculada (opcional)
              <select value={ordenCompraId} onChange={(e) => setOrdenCompraId(e.target.value)}>
                <option value="">Sin compra vinculada</option>
                {(resumen?.compras ?? []).map((c) => (
                  <option key={c.id} value={String(c.id)}>
                    {c.codigo} · Fact. {c.numero_factura} ({c.proveedor_nombre})
                  </option>
                ))}
              </select>
            </label>
            <label>
              Costo mano de obra (L)
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={ordenManoObra}
                onChange={(e) => setOrdenManoObra(sanitizeMoneyInput(e.target.value))}
                onBlur={() => setOrdenManoObra((prev) => formatMoneyBlur(prev))}
              />
            </label>
            <label>
              Costo repuestos (L)
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={ordenRepuestos}
                onChange={(e) => setOrdenRepuestos(sanitizeMoneyInput(e.target.value))}
                onBlur={() => setOrdenRepuestos((prev) => formatMoneyBlur(prev))}
              />
            </label>
          </div>
          <label>
            Descripción del trabajo
            <textarea
              rows={3}
              required
              value={ordenDesc}
              onChange={(e) => setOrdenDesc(e.target.value)}
              placeholder="Detalle de la reparación o servicio preventivo…"
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setOrdenModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary" disabled={savingOrden}>
              {savingOrden ? "Guardando…" : "Abrir Orden"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
