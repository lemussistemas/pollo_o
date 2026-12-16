import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"

type Antiguedad = {
  anios: number
  meses: number
  dias: number
  total_dias: number
  texto: string
}

type VacacionesResumen = {
  dias_correspondientes: number
  dias_tomados: number
  dias_disponibles: number
  periodo_inicio: string
  periodo_fin: string
  en_vacaciones_hoy: boolean
}

type CesantiaDesglose = {
  etiqueta: string
  sueldo_base: string
  antiguedad_anios: number
  antiguedad_meses: number
  antiguedad_dias: number
  anios_equivalentes: string
  tope_meses: string
  tope_aplicado: boolean
  anios_computables: string
  monto_estimado: string
  nota: string
}

type ProximoAniversario = {
  fecha_aniversario: string
  dias_restantes: number
  anios_que_cumple: number
  es_hoy: boolean
}

type Empleado = {
  id: number
  nombre_completo: string
  identidad: string
  puesto: string
  telefono: string
  sueldo_base: string
  fecha_ingreso: string
  activo: boolean
  notas: string
  antiguedad: Antiguedad
  vacaciones_resumen: VacacionesResumen
  cesantia: CesantiaDesglose
  proximo_aniversario: ProximoAniversario
}

type EstadoVacacion = "programada" | "en_curso" | "completada" | "cancelada"

type Vacacion = {
  id: number
  empleado: number
  empleado_nombre: string
  empleado_puesto: string
  periodo_anio: number
  fecha_inicio: string
  fecha_fin: string
  dias_tomados: number
  estado: EstadoVacacion
  estado_label: string
  notas: string
}

type ConfiguracionRRHH = {
  id: number
  tope_cesantia_meses: string
  dias_alerta_vacaciones_anticipada: number
  dias_alerta_vacaciones_urgente: number
  dias_recordatorio_aniversario: number
}

type DashboardRRHH = {
  fecha_referencia: string
  resumen: {
    total_empleados: number
    empleados_activos: number
    empleados_inactivos: number
    planilla_mensual: string
    provision_cesantia_total: string
    provision_cesantia_etiqueta: string
    en_vacaciones_ahora_count: number
    proximos_vacaciones_count: number
    aniversarios_proximos_count: number
  }
  alertas: {
    en_vacaciones_ahora: {
      vacacion_id: number
      empleado_id: number
      nombre_completo: string
      puesto: string
      fecha_inicio: string
      fecha_fin: string
      dias_tomados: number
      dias_para_retorno: number
    }[]
    proximas_vacaciones: {
      vacacion_id: number
      empleado_id: number
      nombre_completo: string
      puesto: string
      fecha_inicio: string
      fecha_fin: string
      dias_tomados: number
      dias_para_salir: number
      urgencia: "urgente_3_dias" | "anticipada_15_dias"
      mensaje: string
    }[]
    aniversarios_laborales: {
      empleado_id: number
      nombre_completo: string
      puesto: string
      fecha_ingreso: string
      fecha_aniversario: string
      dias_restantes: number
      anios_que_cumple: number
      es_hoy: boolean
      mensaje: string
    }[]
  }
  configuracion: ConfiguracionRRHH
}

type EmpleadoDraft = {
  id: number | null
  nombre_completo: string
  identidad: string
  puesto: string
  telefono: string
  sueldo_base: string
  fecha_ingreso: string
  activo: boolean
  notas: string
}

const EMPTY_EMPLEADO: EmpleadoDraft = {
  id: null,
  nombre_completo: "",
  identidad: "",
  puesto: "",
  telefono: "",
  sueldo_base: "",
  fecha_ingreso: new Date().toISOString().slice(0, 10),
  activo: true,
  notas: "",
}

type VacacionDraft = {
  id: number | null
  empleado: string
  fecha_inicio: string
  fecha_fin: string
  dias_tomados: string
  estado: EstadoVacacion
  notas: string
}

const EMPTY_VACACION: VacacionDraft = {
  id: null,
  empleado: "",
  fecha_inicio: new Date().toISOString().slice(0, 10),
  fecha_fin: new Date().toISOString().slice(0, 10),
  dias_tomados: "1",
  estado: "programada",
  notas: "",
}

function money(val: string | number | null | undefined): string {
  const num = Number(val ?? 0)
  if (!Number.isFinite(num)) return "L 0.00"
  return `L ${num.toLocaleString("es-HN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—"
  const parts = iso.split("-")
  if (parts.length !== 3) return iso
  return `${parts[2]}/${parts[1]}/${parts[0]}`
}

function diffDaysInclusive(startIso: string, endIso: string): number {
  if (!startIso || !endIso) return 1
  const s = new Date(`${startIso}T00:00:00`)
  const e = new Date(`${endIso}T00:00:00`)
  const diff = Math.round((e.getTime() - s.getTime()) / (1000 * 60 * 60 * 24)) + 1
  return diff > 0 ? diff : 1
}

const MESES_ES = [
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

export function RrhhPage() {
  const { user } = useAuth()
  const roleCode = user?.role?.code || ""
  const isGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")

  const [tab, setTab] = useState<"empleados" | "vacaciones" | "configuracion">("empleados")
  const [dashboard, setDashboard] = useState<DashboardRRHH | null>(null)
  const [empleados, setEmpleados] = useState<Empleado[]>([])
  const [vacaciones, setVacaciones] = useState<Vacacion[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [pending, setPending] = useState(false)

  // Filtros
  const [query, setQuery] = useState("")
  const [filtroActivo, setFiltroActivo] = useState<"todos" | "activos" | "inactivos">("activos")
  const [filtroVacEmpleado, setFiltroVacEmpleado] = useState("")
  const [filtroVacEstado, setFiltroVacEstado] = useState("")

  // Calendario de vacaciones
  const hoy = new Date()
  const [calYear, setCalYear] = useState(hoy.getFullYear())
  const [calMonth, setCalMonth] = useState(hoy.getMonth())

  // Modales
  const [empModalOpen, setEmpModalOpen] = useState(false)
  const [empDraft, setEmpDraft] = useState<EmpleadoDraft>(EMPTY_EMPLEADO)
  const [detailEmp, setDetailEmp] = useState<Empleado | null>(null)

  const [vacModalOpen, setVacModalOpen] = useState(false)
  const [vacDraft, setVacDraft] = useState<VacacionDraft>(EMPTY_VACACION)

  // Config draft
  const [cfgDraft, setCfgDraft] = useState({
    tope_cesantia_meses: "25.00",
    dias_alerta_vacaciones_anticipada: "15",
    dias_alerta_vacaciones_urgente: "3",
    dias_recordatorio_aniversario: "15",
  })

  const loadAll = useCallback(async () => {
    setError("")
    try {
      const [dashRes, empRes, vacRes] = await Promise.all([
        api<DashboardRRHH>("/api/rrhh/dashboard/"),
        api<Empleado[]>("/api/rrhh/empleados/"),
        api<Vacacion[]>("/api/rrhh/vacaciones/"),
      ])
      setDashboard(dashRes)
      setEmpleados(empRes)
      setVacaciones(vacRes)
      setCfgDraft({
        tope_cesantia_meses: dashRes.configuracion.tope_cesantia_meses,
        dias_alerta_vacaciones_anticipada: String(dashRes.configuracion.dias_alerta_vacaciones_anticipada),
        dias_alerta_vacaciones_urgente: String(dashRes.configuracion.dias_alerta_vacaciones_urgente),
        dias_recordatorio_aniversario: String(dashRes.configuracion.dias_recordatorio_aniversario),
      })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el módulo de RRHH.")
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!isGerencia) return
    void loadAll()
  }, [isGerencia, loadAll])

  const filteredEmpleados = useMemo(() => {
    const q = query.trim().toLowerCase()
    return empleados.filter((emp) => {
      if (filtroActivo === "activos" && !emp.activo) return false
      if (filtroActivo === "inactivos" && emp.activo) return false
      if (!q) return true
      return (
        emp.nombre_completo.toLowerCase().includes(q) ||
        emp.identidad.toLowerCase().includes(q) ||
        emp.puesto.toLowerCase().includes(q)
      )
    })
  }, [empleados, query, filtroActivo])

  const filteredVacaciones = useMemo(() => {
    return vacaciones.filter((v) => {
      if (filtroVacEmpleado && String(v.empleado) !== filtroVacEmpleado) return false
      if (filtroVacEstado && v.estado !== filtroVacEstado) return false
      return true
    })
  }, [vacaciones, filtroVacEmpleado, filtroVacEstado])

  // Días del mes para el calendario
  const calendarDays = useMemo(() => {
    const firstDay = new Date(calYear, calMonth, 1)
    const lastDay = new Date(calYear, calMonth + 1, 0)
    const startWeekday = (firstDay.getDay() + 6) % 7 // Lunes = 0
    const days: { dateIso: string | null; dayNum: number | null; items: Vacacion[] }[] = []

    for (let i = 0; i < startWeekday; i++) {
      days.push({ dateIso: null, dayNum: null, items: [] })
    }
    const activeVac = vacaciones.filter((v) => v.estado !== "cancelada")
    for (let d = 1; d <= lastDay.getDate(); d++) {
      const mm = String(calMonth + 1).padStart(2, "0")
      const dd = String(d).padStart(2, "0")
      const iso = `${calYear}-${mm}-${dd}`
      const items = activeVac.filter((v) => v.fecha_inicio <= iso && iso <= v.fecha_fin)
      days.push({ dateIso: iso, dayNum: d, items })
    }
    return days
  }, [calYear, calMonth, vacaciones])

  if (!isGerencia) {
    return <Navigate to="/" replace />
  }

  function openNewEmpleado() {
    setEmpDraft(EMPTY_EMPLEADO)
    setError("")
    setEmpModalOpen(true)
  }

  function openEditEmpleado(emp: Empleado) {
    setEmpDraft({
      id: emp.id,
      nombre_completo: emp.nombre_completo,
      identidad: emp.identidad,
      puesto: emp.puesto,
      telefono: emp.telefono,
      sueldo_base: emp.sueldo_base,
      fecha_ingreso: emp.fecha_ingreso,
      activo: emp.activo,
      notas: emp.notas,
    })
    setError("")
    setEmpModalOpen(true)
  }

  async function saveEmpleado(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError("")
    setNotice("")
    try {
      const payload = {
        nombre_completo: empDraft.nombre_completo.trim(),
        identidad: empDraft.identidad.trim(),
        puesto: empDraft.puesto.trim(),
        telefono: empDraft.telefono.trim(),
        sueldo_base: empDraft.sueldo_base || "0.00",
        fecha_ingreso: empDraft.fecha_ingreso,
        activo: empDraft.activo,
        notas: empDraft.notas.trim(),
      }
      if (empDraft.id) {
        await api(`/api/rrhh/empleados/${empDraft.id}/`, { method: "PATCH", body: JSON.stringify(payload) })
        setNotice("Expediente de empleado actualizado.")
      } else {
        await api("/api/rrhh/empleados/", { method: "POST", body: JSON.stringify(payload) })
        setNotice("Empleado registrado en RRHH.")
      }
      setEmpModalOpen(false)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar el empleado.")
    } finally {
      setPending(false)
    }
  }

  async function deleteEmpleado(emp: Empleado) {
    if (!window.confirm(`¿Eliminar el expediente de ${emp.nombre_completo}? También se eliminará su historial de vacaciones.`)) {
      return
    }
    setPending(true)
    setError("")
    setNotice("")
    try {
      await api(`/api/rrhh/empleados/${emp.id}/`, { method: "DELETE" })
      setNotice("Expediente eliminado.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo eliminar el empleado.")
    } finally {
      setPending(false)
    }
  }

  function openNewVacacion(empleadoId?: number) {
    const defaultEmp = empleadoId ? String(empleadoId) : empleados.find((x) => x.activo)?.id ? String(empleados.find((x) => x.activo)!.id) : ""
    setVacDraft({
      ...EMPTY_VACACION,
      empleado: defaultEmp,
    })
    setError("")
    setVacModalOpen(true)
  }

  function openEditVacacion(vac: Vacacion) {
    setVacDraft({
      id: vac.id,
      empleado: String(vac.empleado),
      fecha_inicio: vac.fecha_inicio,
      fecha_fin: vac.fecha_fin,
      dias_tomados: String(vac.dias_tomados),
      estado: vac.estado,
      notas: vac.notas,
    })
    setError("")
    setVacModalOpen(true)
  }

  async function saveVacacion(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError("")
    setNotice("")
    try {
      const payload = {
        empleado: Number(vacDraft.empleado),
        fecha_inicio: vacDraft.fecha_inicio,
        fecha_fin: vacDraft.fecha_fin,
        dias_tomados: Number(vacDraft.dias_tomados) || diffDaysInclusive(vacDraft.fecha_inicio, vacDraft.fecha_fin),
        estado: vacDraft.estado,
        notas: vacDraft.notas.trim(),
      }
      if (vacDraft.id) {
        await api(`/api/rrhh/vacaciones/${vacDraft.id}/`, { method: "PATCH", body: JSON.stringify(payload) })
        setNotice("Registro de vacaciones actualizado.")
      } else {
        await api("/api/rrhh/vacaciones/", { method: "POST", body: JSON.stringify(payload) })
        setNotice("Vacaciones programadas correctamente.")
      }
      setVacModalOpen(false)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar las vacaciones.")
    } finally {
      setPending(false)
    }
  }

  async function deleteVacacion(vac: Vacacion) {
    if (!window.confirm(`¿Eliminar el registro de vacaciones de ${vac.empleado_nombre}?`)) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      await api(`/api/rrhh/vacaciones/${vac.id}/`, { method: "DELETE" })
      setNotice("Registro de vacaciones eliminado.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo eliminar el registro.")
    } finally {
      setPending(false)
    }
  }

  async function saveConfiguracion(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError("")
    setNotice("")
    try {
      await api("/api/rrhh/configuracion/", {
        method: "PATCH",
        body: JSON.stringify({
          tope_cesantia_meses: cfgDraft.tope_cesantia_meses || "0.00",
          dias_alerta_vacaciones_anticipada: Number(cfgDraft.dias_alerta_vacaciones_anticipada) || 15,
          dias_alerta_vacaciones_urgente: Number(cfgDraft.dias_alerta_vacaciones_urgente) || 3,
          dias_recordatorio_aniversario: Number(cfgDraft.dias_recordatorio_aniversario) || 15,
        }),
      })
      setNotice("Configuración de RRHH guardada.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar la configuración.")
    } finally {
      setPending(false)
    }
  }

  function prevMonth() {
    if (calMonth === 0) {
      setCalMonth(11)
      setCalYear((y) => y - 1)
    } else {
      setCalMonth((m) => m - 1)
    }
  }

  function nextMonth() {
    if (calMonth === 11) {
      setCalMonth(0)
      setCalYear((y) => y + 1)
    } else {
      setCalMonth((m) => m + 1)
    }
  }

  const resumen = dashboard?.resumen
  const alertas = dashboard?.alertas
  const totalAlertas =
    (alertas?.en_vacaciones_ahora.length ?? 0) +
    (alertas?.proximas_vacaciones.length ?? 0) +
    (alertas?.aniversarios_laborales.length ?? 0)

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Administración exclusiva · Gerencia</p>
          <h1>Recursos Humanos (RRHH)</h1>
          <p className="lead">
            Control de expedientes, antigüedad, vacaciones (Código de Trabajo de Honduras) y provisión referencial de cesantía.
          </p>
        </div>
        <div className="actions" style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <button type="button" className="button button-secondary" onClick={() => openNewVacacion()}>
            + Programar vacaciones
          </button>
          <button type="button" className="button" onClick={openNewEmpleado}>
            + Nuevo empleado
          </button>
        </div>
      </div>

      {error ? <p className="error">{error}</p> : null}
      {notice ? <p className="notice">{notice}</p> : null}

      {loading ? (
        <p>Cargando módulo de RRHH…</p>
      ) : (
        <>
          {/* Tarjetas de resumen */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "1rem",
              marginBottom: "1.25rem",
            }}
          >
            <div className="panel" style={{ padding: "1rem" }}>
              <p className="eyebrow" style={{ marginBottom: "0.25rem" }}>Planilla mensual (activos)</p>
              <strong style={{ fontSize: "1.5rem" }}>{money(resumen?.planilla_mensual)}</strong>
              <p style={{ margin: "0.35rem 0 0", fontSize: "0.85rem", opacity: 0.75 }}>
                Sueldo base acumulado
              </p>
            </div>

            <div className="panel" style={{ padding: "1rem" }}>
              <p className="eyebrow" style={{ marginBottom: "0.25rem" }}>Empleados activos</p>
              <strong style={{ fontSize: "1.5rem" }}>{resumen?.empleados_activos ?? 0}</strong>
              <p style={{ margin: "0.35rem 0 0", fontSize: "0.85rem", opacity: 0.75 }}>
                Total registrados: {resumen?.total_empleados ?? 0} ({resumen?.empleados_inactivos ?? 0} inactivos)
              </p>
            </div>

            <div className="panel" style={{ padding: "1rem" }}>
              <p className="eyebrow" style={{ marginBottom: "0.25rem" }}>Vacaciones y alertas</p>
              <strong style={{ fontSize: "1.5rem" }}>
                {resumen?.en_vacaciones_ahora_count ?? 0} en curso · {resumen?.proximos_vacaciones_count ?? 0} próximas
              </strong>
              <p style={{ margin: "0.35rem 0 0", fontSize: "0.85rem", opacity: 0.75 }}>
                Aniversarios próximos: {resumen?.aniversarios_proximos_count ?? 0}
              </p>
            </div>

            <div className="panel" style={{ padding: "1rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <p className="eyebrow" style={{ marginBottom: "0.25rem" }}>Provisión estimada de cesantía</p>
                <span className="badge-pill badge-info">{resumen?.provision_cesantia_etiqueta ?? "Cálculo referencial"}</span>
              </div>
              <strong style={{ fontSize: "1.5rem" }}>{money(resumen?.provision_cesantia_total)}</strong>
              <p style={{ margin: "0.35rem 0 0", fontSize: "0.85rem", opacity: 0.75 }}>
                Tope: {Number(dashboard?.configuracion.tope_cesantia_meses ?? 0) > 0 ? `${dashboard?.configuracion.tope_cesantia_meses} meses` : "Sin tope"}
              </p>
            </div>
          </div>

          {/* Alertas automáticas a Gerencia */}
          {totalAlertas > 0 ? (
            <div className="panel" style={{ padding: "1rem", marginBottom: "1.25rem", borderLeft: "4px solid #d97706" }}>
              <h2 style={{ marginTop: 0, marginBottom: "0.75rem", fontSize: "1.05rem" }}>
                Alertas automáticas a Gerencia ({totalAlertas})
              </h2>
              <div style={{ display: "grid", gap: "0.6rem" }}>
                {alertas?.en_vacaciones_ahora.map((item) => (
                  <div
                    key={`now-${item.vacacion_id}`}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: "0.5rem",
                      padding: "0.55rem 0.75rem",
                      background: "rgba(37, 99, 235, 0.08)",
                      borderRadius: "8px",
                    }}
                  >
                    <div>
                      <span className="badge-pill badge-info" style={{ marginRight: "0.5rem" }}>De vacaciones hoy</span>
                      <strong>{item.nombre_completo}</strong> ({item.puesto}) — del {formatDate(item.fecha_inicio)} al {formatDate(item.fecha_fin)}
                    </div>
                    <span style={{ fontSize: "0.85rem", opacity: 0.85 }}>
                      {item.dias_para_retorno} día(s) para retornar
                    </span>
                  </div>
                ))}

                {alertas?.proximas_vacaciones.map((item) => (
                  <div
                    key={`prox-${item.vacacion_id}`}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: "0.5rem",
                      padding: "0.55rem 0.75rem",
                      background:
                        item.urgencia === "urgente_3_dias"
                          ? "rgba(220, 38, 38, 0.08)"
                          : "rgba(217, 119, 6, 0.08)",
                      borderRadius: "8px",
                    }}
                  >
                    <div>
                      <span
                        className={`badge-pill ${item.urgencia === "urgente_3_dias" ? "badge-danger" : "badge-warn"}`}
                        style={{ marginRight: "0.5rem" }}
                      >
                        {item.urgencia === "urgente_3_dias" ? "Urgente (≤ 3 días)" : "Próxima (≤ 15 días)"}
                      </span>
                      <strong>{item.nombre_completo}</strong> ({item.puesto}) — {item.mensaje} ({formatDate(item.fecha_inicio)} al {formatDate(item.fecha_fin)})
                    </div>
                    <span style={{ fontSize: "0.85rem", opacity: 0.85 }}>{item.dias_tomados} día(s)</span>
                  </div>
                ))}

                {alertas?.aniversarios_laborales.map((item) => (
                  <div
                    key={`aniv-${item.empleado_id}`}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      flexWrap: "wrap",
                      gap: "0.5rem",
                      padding: "0.55rem 0.75rem",
                      background: "rgba(16, 185, 129, 0.08)",
                      borderRadius: "8px",
                    }}
                  >
                    <div>
                      <span className="badge-pill badge-ok" style={{ marginRight: "0.5rem" }}>
                        {item.es_hoy ? "Aniversario hoy" : `Aniversario en ${item.dias_restantes}d`}
                      </span>
                      <strong>{item.nombre_completo}</strong> ({item.puesto}) — {item.mensaje}
                    </div>
                    <span style={{ fontSize: "0.85rem", opacity: 0.85 }}>
                      Ingreso: {formatDate(item.fecha_ingreso)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {/* Pestañas */}
          <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className={tab === "empleados" ? "button" : "button button-secondary"}
              onClick={() => setTab("empleados")}
            >
              Expedientes ({empleados.length})
            </button>
            <button
              type="button"
              className={tab === "vacaciones" ? "button" : "button button-secondary"}
              onClick={() => setTab("vacaciones")}
            >
              Vacaciones y Calendario ({vacaciones.length})
            </button>
            <button
              type="button"
              className={tab === "configuracion" ? "button" : "button button-secondary"}
              onClick={() => setTab("configuracion")}
            >
              Configuración Cesantía y Alertas
            </button>
          </div>

          {tab === "empleados" ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <div style={{ display: "flex", gap: "0.75rem", marginBottom: "1rem", flexWrap: "wrap" }}>
                <input
                  type="search"
                  placeholder="Buscar por nombre, DNI o puesto…"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  style={{ flex: "1 1 240px" }}
                />
                <select
                  value={filtroActivo}
                  onChange={(e) => setFiltroActivo(e.target.value as "todos" | "activos" | "inactivos")}
                >
                  <option value="activos">Solo activos</option>
                  <option value="inactivos">Solo inactivos</option>
                  <option value="todos">Todos</option>
                </select>
              </div>

              <div className="table-wrap table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Empleado</th>
                      <th>Puesto / Teléfono</th>
                      <th>Sueldo base</th>
                      <th>Ingreso / Antigüedad</th>
                      <th>Vacaciones</th>
                      <th>Cesantía (Cálculo referencial)</th>
                      <th>Estado</th>
                      <th>Acciones</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredEmpleados.length === 0 ? (
                      <tr>
                        <td colSpan={8} style={{ textAlign: "center", padding: "1.5rem" }}>
                          No hay empleados que coincidan con el filtro.
                        </td>
                      </tr>
                    ) : (
                      filteredEmpleados.map((emp) => (
                        <tr key={emp.id}>
                          <td>
                            <strong>{emp.nombre_completo}</strong>
                            <div style={{ fontSize: "0.82rem", opacity: 0.75 }}>DNI: {emp.identidad}</div>
                          </td>
                          <td>
                            <div>{emp.puesto}</div>
                            <div style={{ fontSize: "0.82rem", opacity: 0.75 }}>{emp.telefono || "Sin teléfono"}</div>
                          </td>
                          <td>
                            <strong>{money(emp.sueldo_base)}</strong>
                          </td>
                          <td>
                            <div>{formatDate(emp.fecha_ingreso)}</div>
                            <div style={{ fontSize: "0.82rem", opacity: 0.8 }}>{emp.antiguedad.texto}</div>
                          </td>
                          <td>
                            <div>
                              <strong>{emp.vacaciones_resumen.dias_disponibles}</strong> /{" "}
                              {emp.vacaciones_resumen.dias_correspondientes} días disp.
                            </div>
                            <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>
                              Tomados: {emp.vacaciones_resumen.dias_tomados}d
                              {emp.vacaciones_resumen.en_vacaciones_hoy ? (
                                <span className="badge-pill badge-info" style={{ marginLeft: "0.35rem" }}>
                                  En curso
                                </span>
                              ) : null}
                            </div>
                          </td>
                          <td>
                            <strong>{money(emp.cesantia.monto_estimado)}</strong>
                            <div>
                              <span className="badge-pill badge-muted">{emp.cesantia.etiqueta}</span>
                            </div>
                          </td>
                          <td>
                            <span className={`badge-pill ${emp.activo ? "badge-ok" : "badge-muted"}`}>
                              {emp.activo ? "Activo" : "Inactivo"}
                            </span>
                          </td>
                          <td>
                            <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => setDetailEmp(emp)}
                              >
                                Desglose
                              </button>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => openNewVacacion(emp.id)}
                              >
                                + Vac.
                              </button>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => openEditEmpleado(emp)}
                              >
                                Editar
                              </button>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => deleteEmpleado(emp)}
                              >
                                Eliminar
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {tab === "vacaciones" ? (
            <div style={{ display: "grid", gap: "1rem" }}>
              {/* Calendario mensual */}
              <div className="panel" style={{ padding: "1rem" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem" }}>
                  <h2 style={{ margin: 0, fontSize: "1.05rem" }}>
                    Calendario de vacaciones — {MESES_ES[calMonth]} {calYear}
                  </h2>
                  <div style={{ display: "flex", gap: "0.5rem" }}>
                    <button type="button" className="button button-secondary" onClick={prevMonth}>
                      ← Anterior
                    </button>
                    <button type="button" className="button button-secondary" onClick={nextMonth}>
                      Siguiente →
                    </button>
                  </div>
                </div>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(7, minmax(0, 1fr))",
                    gap: "0.35rem",
                    fontSize: "0.82rem",
                  }}
                >
                  {["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"].map((d) => (
                    <div key={d} style={{ fontWeight: 700, textAlign: "center", padding: "0.25rem", opacity: 0.75 }}>
                      {d}
                    </div>
                  ))}
                  {calendarDays.map((cell, idx) => (
                    <div
                      key={cell.dateIso ?? `empty-${idx}`}
                      style={{
                        minHeight: "68px",
                        border: "1px solid rgba(148, 163, 184, 0.25)",
                        borderRadius: "6px",
                        padding: "0.3rem",
                        background: cell.dateIso ? "transparent" : "rgba(148, 163, 184, 0.06)",
                      }}
                    >
                      {cell.dayNum ? (
                        <>
                          <div style={{ fontWeight: 600, marginBottom: "0.2rem" }}>{cell.dayNum}</div>
                          <div style={{ display: "grid", gap: "0.2rem" }}>
                            {cell.items.map((v) => (
                              <div
                                key={`${cell.dateIso}-${v.id}`}
                                title={`${v.empleado_nombre} (${formatDate(v.fecha_inicio)} - ${formatDate(v.fecha_fin)})`}
                                style={{
                                  fontSize: "0.72rem",
                                  padding: "0.1rem 0.3rem",
                                  borderRadius: "4px",
                                  background:
                                    v.estado === "en_curso"
                                      ? "rgba(37, 99, 235, 0.18)"
                                      : v.estado === "completada"
                                      ? "rgba(16, 185, 129, 0.18)"
                                      : "rgba(217, 119, 6, 0.18)",
                                  overflow: "hidden",
                                  textOverflow: "ellipsis",
                                  whiteSpace: "nowrap",
                                }}
                              >
                                {v.empleado_nombre}
                              </div>
                            ))}
                          </div>
                        </>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>

              {/* Lista de vacaciones */}
              <div className="panel" style={{ padding: "1rem" }}>
                <div style={{ display: "flex", gap: "0.75rem", marginBottom: "1rem", flexWrap: "wrap" }}>
                  <select value={filtroVacEmpleado} onChange={(e) => setFiltroVacEmpleado(e.target.value)}>
                    <option value="">Todos los empleados</option>
                    {empleados.map((emp) => (
                      <option key={emp.id} value={String(emp.id)}>
                        {emp.nombre_completo}
                      </option>
                    ))}
                  </select>
                  <select value={filtroVacEstado} onChange={(e) => setFiltroVacEstado(e.target.value)}>
                    <option value="">Todos los estados</option>
                    <option value="programada">Programada</option>
                    <option value="en_curso">En curso</option>
                    <option value="completada">Completada</option>
                    <option value="cancelada">Cancelada</option>
                  </select>
                </div>

                <div className="table-wrap table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Empleado</th>
                        <th>Período</th>
                        <th>Fecha inicio</th>
                        <th>Fecha fin</th>
                        <th>Días</th>
                        <th>Estado</th>
                        <th>Notas</th>
                        <th>Acciones</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredVacaciones.length === 0 ? (
                        <tr>
                          <td colSpan={8} style={{ textAlign: "center", padding: "1.5rem" }}>
                            No hay períodos de vacaciones registrados.
                          </td>
                        </tr>
                      ) : (
                        filteredVacaciones.map((v) => (
                          <tr key={v.id}>
                            <td>
                              <strong>{v.empleado_nombre}</strong>
                              <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>{v.empleado_puesto}</div>
                            </td>
                            <td>{v.periodo_anio}</td>
                            <td>{formatDate(v.fecha_inicio)}</td>
                            <td>{formatDate(v.fecha_fin)}</td>
                            <td>
                              <strong>{v.dias_tomados}</strong>
                            </td>
                            <td>
                              <span
                                className={`badge-pill ${
                                  v.estado === "completada"
                                    ? "badge-ok"
                                    : v.estado === "en_curso"
                                    ? "badge-info"
                                    : v.estado === "cancelada"
                                    ? "badge-muted"
                                    : "badge-warn"
                                }`}
                              >
                                {v.estado_label}
                              </span>
                            </td>
                            <td>{v.notas || "—"}</td>
                            <td>
                              <div style={{ display: "flex", gap: "0.35rem" }}>
                                <button type="button" className="button button-quiet" onClick={() => openEditVacacion(v)}>
                                  Editar
                                </button>
                                <button type="button" className="button button-quiet" onClick={() => deleteVacacion(v)}>
                                  Eliminar
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          ) : null}

          {tab === "configuracion" ? (
            <div className="panel" style={{ padding: "1.25rem", maxWidth: "620px" }}>
              <h2 style={{ marginTop: 0 }}>Parámetros de Cesantía y Alertas</h2>
              <form onSubmit={saveConfiguracion} style={{ display: "grid", gap: "0.9rem" }}>
                <label>
                  Tope de auxilio de cesantía (meses/años, 0 = sin tope)
                  <input
                    type="text"
                    inputMode="decimal"
                    value={cfgDraft.tope_cesantia_meses}
                    onChange={(e) => setCfgDraft({ ...cfgDraft, tope_cesantia_meses: sanitizeMoneyInput(e.target.value, 2) })}
                    onBlur={() => setCfgDraft({ ...cfgDraft, tope_cesantia_meses: formatMoneyBlur(cfgDraft.tope_cesantia_meses, 2) || "0.00" })}
                  />
                </label>
                <label>
                  Alerta anticipada de vacaciones (días antes)
                  <input
                    type="number"
                    min={1}
                    value={cfgDraft.dias_alerta_vacaciones_anticipada}
                    onChange={(e) => setCfgDraft({ ...cfgDraft, dias_alerta_vacaciones_anticipada: e.target.value })}
                  />
                </label>
                <label>
                  Alerta urgente de vacaciones (días antes)
                  <input
                    type="number"
                    min={1}
                    value={cfgDraft.dias_alerta_vacaciones_urgente}
                    onChange={(e) => setCfgDraft({ ...cfgDraft, dias_alerta_vacaciones_urgente: e.target.value })}
                  />
                </label>
                <label>
                  Recordatorio de aniversario laboral (días antes)
                  <input
                    type="number"
                    min={0}
                    value={cfgDraft.dias_recordatorio_aniversario}
                    onChange={(e) => setCfgDraft({ ...cfgDraft, dias_recordatorio_aniversario: e.target.value })}
                  />
                </label>
                <div>
                  <button type="submit" className="button" disabled={pending}>
                    {pending ? "Guardando…" : "Guardar configuración"}
                  </button>
                </div>
              </form>
            </div>
          ) : null}
        </>
      )}

      {/* Modal Crear/Editar Empleado */}
      <Modal
        open={empModalOpen}
        onClose={() => setEmpModalOpen(false)}
        title={empDraft.id ? "Editar expediente de empleado" : "Nuevo expediente de empleado"}
      >
        <form onSubmit={saveEmpleado} style={{ display: "grid", gap: "0.85rem" }}>
          <label>
            Nombre completo *
            <input
              required
              value={empDraft.nombre_completo}
              onChange={(e) => setEmpDraft({ ...empDraft, nombre_completo: e.target.value })}
            />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: "0.75rem" }}>
            <label>
              Identidad (DNI) *
              <input
                required
                placeholder="1804-1990-00123"
                value={empDraft.identidad}
                onChange={(e) => setEmpDraft({ ...empDraft, identidad: e.target.value })}
              />
            </label>
            <label>
              Teléfono
              <input
                placeholder="9999-9999"
                value={empDraft.telefono}
                onChange={(e) => setEmpDraft({ ...empDraft, telefono: e.target.value })}
              />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: "0.75rem" }}>
            <label>
              Puesto / Cargo *
              <input
                required
                value={empDraft.puesto}
                onChange={(e) => setEmpDraft({ ...empDraft, puesto: e.target.value })}
              />
            </label>
            <label>
              Sueldo base mensual (L) *
              <input
                required
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={empDraft.sueldo_base}
                onChange={(e) => setEmpDraft({ ...empDraft, sueldo_base: sanitizeMoneyInput(e.target.value, 2) })}
                onBlur={() => setEmpDraft({ ...empDraft, sueldo_base: formatMoneyBlur(empDraft.sueldo_base, 2) })}
              />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: "0.75rem", alignItems: "end" }}>
            <label>
              Fecha de ingreso *
              <input
                required
                type="date"
                value={empDraft.fecha_ingreso}
                onChange={(e) => setEmpDraft({ ...empDraft, fecha_ingreso: e.target.value })}
              />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", paddingBottom: "0.45rem" }}>
              <input
                type="checkbox"
                checked={empDraft.activo}
                onChange={(e) => setEmpDraft({ ...empDraft, activo: e.target.checked })}
              />
              Empleado activo
            </label>
          </div>
          <label>
            Notas
            <textarea
              rows={3}
              value={empDraft.notas}
              onChange={(e) => setEmpDraft({ ...empDraft, notas: e.target.value })}
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="button button-secondary" onClick={() => setEmpModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={pending}>
              {pending ? "Guardando…" : "Guardar"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal Desglose Cesantía y Vacaciones */}
      <Modal
        open={Boolean(detailEmp)}
        onClose={() => setDetailEmp(null)}
        title={detailEmp ? `Expediente: ${detailEmp.nombre_completo}` : ""}
      >
        {detailEmp ? (
          <div style={{ display: "grid", gap: "1rem" }}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.5rem", fontSize: "0.92rem" }}>
              <div><strong>DNI:</strong> {detailEmp.identidad}</div>
              <div><strong>Puesto:</strong> {detailEmp.puesto}</div>
              <div><strong>Ingreso:</strong> {formatDate(detailEmp.fecha_ingreso)}</div>
              <div><strong>Antigüedad:</strong> {detailEmp.antiguedad.texto}</div>
            </div>

            <div className="panel" style={{ padding: "0.9rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem" }}>
                <strong>Auxilio de Cesantía Acumulado</strong>
                <span className="badge-pill badge-info">{detailEmp.cesantia.etiqueta}</span>
              </div>
              <div style={{ display: "grid", gap: "0.35rem", fontSize: "0.9rem" }}>
                <div>Sueldo base mensual: <strong>{money(detailEmp.cesantia.sueldo_base)}</strong></div>
                <div>
                  Tiempo equivalente: <strong>{detailEmp.cesantia.anios_equivalentes} años</strong>{" "}
                  ({detailEmp.cesantia.antiguedad_anios}a, {detailEmp.cesantia.antiguedad_meses}m, {detailEmp.cesantia.antiguedad_dias}d)
                </div>
                <div>
                  Tope configurado:{" "}
                  <strong>
                    {Number(detailEmp.cesantia.tope_meses) > 0 ? `${detailEmp.cesantia.tope_meses} meses` : "Sin tope"}
                  </strong>
                  {detailEmp.cesantia.tope_aplicado ? " (tope aplicado)" : ""}
                </div>
                <div>Años computables: <strong>{detailEmp.cesantia.anios_computables}</strong></div>
                <div style={{ fontSize: "1.15rem", marginTop: "0.25rem" }}>
                  Monto estimado: <strong>{money(detailEmp.cesantia.monto_estimado)}</strong>
                </div>
                <p style={{ margin: "0.25rem 0 0", fontSize: "0.8rem", opacity: 0.75 }}>{detailEmp.cesantia.nota}</p>
              </div>
            </div>

            <div className="panel" style={{ padding: "0.9rem" }}>
              <strong>Vacaciones (Código de Trabajo de Honduras)</strong>
              <div style={{ display: "grid", gap: "0.3rem", fontSize: "0.9rem", marginTop: "0.4rem" }}>
                <div>
                  Período actual: {formatDate(detailEmp.vacaciones_resumen.periodo_inicio)} al{" "}
                  {formatDate(detailEmp.vacaciones_resumen.periodo_fin)}
                </div>
                <div>Días correspondientes: <strong>{detailEmp.vacaciones_resumen.dias_correspondientes}</strong></div>
                <div>Días tomados: <strong>{detailEmp.vacaciones_resumen.dias_tomados}</strong></div>
                <div>Días disponibles: <strong>{detailEmp.vacaciones_resumen.dias_disponibles}</strong></div>
                <div>
                  Próximo aniversario: <strong>{formatDate(detailEmp.proximo_aniversario.fecha_aniversario)}</strong>{" "}
                  (cumple {detailEmp.proximo_aniversario.anios_que_cumple} año(s))
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </Modal>

      {/* Modal Programar/Editar Vacaciones */}
      <Modal
        open={vacModalOpen}
        onClose={() => setVacModalOpen(false)}
        title={vacDraft.id ? "Editar período de vacaciones" : "Programar vacaciones"}
      >
        <form onSubmit={saveVacacion} style={{ display: "grid", gap: "0.85rem" }}>
          <label>
            Empleado *
            <select
              required
              value={vacDraft.empleado}
              onChange={(e) => setVacDraft({ ...vacDraft, empleado: e.target.value })}
            >
              <option value="">Seleccione un empleado…</option>
              {empleados.map((emp) => (
                <option key={emp.id} value={String(emp.id)}>
                  {emp.nombre_completo} ({emp.vacaciones_resumen.dias_disponibles}d disponibles)
                </option>
              ))}
            </select>
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: "0.75rem" }}>
            <label>
              Fecha de inicio *
              <input
                required
                type="date"
                value={vacDraft.fecha_inicio}
                onChange={(e) => {
                  const nextStart = e.target.value
                  const nextDias = diffDaysInclusive(nextStart, vacDraft.fecha_fin)
                  setVacDraft({ ...vacDraft, fecha_inicio: nextStart, dias_tomados: String(nextDias) })
                }}
              />
            </label>
            <label>
              Fecha de fin *
              <input
                required
                type="date"
                value={vacDraft.fecha_fin}
                onChange={(e) => {
                  const nextEnd = e.target.value
                  const nextDias = diffDaysInclusive(vacDraft.fecha_inicio, nextEnd)
                  setVacDraft({ ...vacDraft, fecha_fin: nextEnd, dias_tomados: String(nextDias) })
                }}
              />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: "0.75rem" }}>
            <label>
              Días tomados *
              <input
                required
                type="number"
                min={1}
                value={vacDraft.dias_tomados}
                onChange={(e) => setVacDraft({ ...vacDraft, dias_tomados: e.target.value })}
              />
            </label>
            <label>
              Estado *
              <select
                value={vacDraft.estado}
                onChange={(e) => setVacDraft({ ...vacDraft, estado: e.target.value as EstadoVacacion })}
              >
                <option value="programada">Programada</option>
                <option value="en_curso">En curso</option>
                <option value="completada">Completada</option>
                <option value="cancelada">Cancelada</option>
              </select>
            </label>
          </div>
          <label>
            Notas
            <textarea
              rows={2}
              value={vacDraft.notas}
              onChange={(e) => setVacDraft({ ...vacDraft, notas: e.target.value })}
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="button button-secondary" onClick={() => setVacModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={pending}>
              {pending ? "Guardando…" : "Guardar"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
