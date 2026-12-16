import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"
import { downloadExcel, downloadPdf } from "../export.ts"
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
  horas_mensuales_base: number
  recargo_hora_extra_diurna: string
  recargo_hora_extra_mixta: string
  recargo_hora_extra_nocturna: string
  ihss_techo_salarial: string
  ihss_tasa_laboral: string
  ihss_tasa_patronal: string
  rap_tasa_laboral: string
  rap_tasa_patronal: string
  rap_techo_salarial: string
  rap_aplicar_sobre_excedente_ihss: boolean
  infop_tasa_patronal: string
  isr_gastos_medicos_anual: string
}

type TipoNovedad =
  | "horas_extra_diurna"
  | "horas_extra_mixta"
  | "horas_extra_nocturna"
  | "comision"
  | "bono"
  | "deduccion_prestamo"
  | "ausencia"

type NovedadPlanilla = {
  id: number
  empleado: number
  empleado_nombre: string
  empleado_puesto: string
  periodo: string
  fecha: string
  tipo: TipoNovedad
  tipo_label: string
  cantidad_horas: string
  monto: string
  observaciones: string
  planilla: number | null
  planilla_codigo: string
}

type TipoPlanilla = "quincenal" | "mensual" | "aguinaldo" | "decimocuarto"
type EstadoPlanilla = "borrador" | "aprobada" | "pagada"

type PlanillaDetalle = {
  id?: number
  empleado?: number
  empleado_id?: number
  empleado_nombre: string
  empleado_identidad: string
  empleado_puesto: string
  dias_trabajados: number
  sueldo_base_mensual: string
  sueldo_periodo: string
  horas_extra_diurna_horas: string
  horas_extra_mixta_horas: string
  horas_extra_nocturna_horas: string
  horas_extra_monto: string
  comisiones: string
  bonos: string
  total_ingresos: string
  ihss_laboral: string
  rap_laboral: string
  isr_retenido: string
  deduccion_prestamos: string
  deduccion_ausencias: string
  total_deducciones: string
  neto_pagar: string
  ihss_patronal: string
  rap_patronal: string
  infop_patronal: string
  total_aportes_patronales: string
  notas: string
}

type Planilla = {
  id: number
  codigo: string
  tipo: TipoPlanilla
  tipo_label: string
  fecha_inicio: string
  fecha_fin: string
  descripcion: string
  estado: EstadoPlanilla
  estado_label: string
  total_sueldo_base: string
  total_horas_extra: string
  total_bonos_comisiones: string
  total_ingresos_brutos: string
  total_ihss_laboral: string
  total_rap_laboral: string
  total_isr: string
  total_prestamos: string
  total_ausencias: string
  total_deducciones: string
  total_neto_pagar: string
  total_ihss_patronal: string
  total_rap_patronal: string
  total_infop_patronal: string
  total_aportes_patronales: string
  creado_por_nombre: string
  aprobado_por_nombre: string
  pagado_por_nombre: string
  partida_contable: number | null
  partida_contable_numero: string
  detalles_count: number
  creado_en: string
  detalles?: PlanillaDetalle[]
}

type PlanillaPreview = {
  tipo: TipoPlanilla
  fecha_inicio: string
  fecha_fin: string
  empleados_count: number
  totales: {
    total_sueldo_base: string
    total_horas_extra: string
    total_bonos_comisiones: string
    total_ingresos_brutos: string
    total_ihss_laboral: string
    total_rap_laboral: string
    total_isr: string
    total_prestamos: string
    total_ausencias: string
    total_deducciones: string
    total_neto_pagar: string
    total_ihss_patronal: string
    total_rap_patronal: string
    total_infop_patronal: string
    total_aportes_patronales: string
  }
  detalles: PlanillaDetalle[]
}

type PrestacionAnualPreview = {
  tipo: "aguinaldo" | "decimocuarto"
  anio: number
  periodo_inicio: string
  periodo_fin: string
  fecha_corte: string
  total_monto: string
  empleados: {
    empleado_id: number
    nombre_completo: string
    identidad: string
    puesto: string
    fecha_ingreso: string
    sueldo_base: string
    dias_trabajados: number
    completo: boolean
    monto: string
  }[]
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

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
}

function imprimirReciboEmpleado(det: PlanillaDetalle, meta: { codigo: string; tipo_label: string; fecha_inicio: string; fecha_fin: string }) {
  const popup = window.open("", "_blank")
  if (!popup) return
  popup.document.open()
  popup.document.write(`<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <title>Recibo ${escapeHtml(meta.codigo)} - ${escapeHtml(det.empleado_nombre)}</title>
  <style>
    body { margin: 24px; color: #10284a; font-family: "Segoe UI", "Source Sans 3", sans-serif; font-size: 13px; }
    header { border-bottom: 3px solid #10284a; padding-bottom: 10px; margin-bottom: 14px; display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
    .kicker { margin: 0; color: #c4121a; font-size: 11px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; }
    h1 { margin: 4px 0 0; font-size: 19px; }
    .meta { font-size: 12px; color: #475569; text-align: right; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; background: #f8fafc; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 6px; }
    .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    table { width: 100%; border-collapse: collapse; }
    th { background: #10284a; color: #fff; text-align: left; padding: 6px 8px; font-size: 12px; }
    td { border-bottom: 1px solid #e2e8f0; padding: 6px 8px; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .total-row td { font-weight: 700; background: #f1f5f9; border-top: 2px solid #94a3b8; }
    .neto-box { margin-top: 14px; padding: 12px 14px; border: 2px solid #10284a; border-radius: 6px; display: flex; justify-content: space-between; align-items: center; font-size: 16px; font-weight: 700; background: #eff6ff; }
    .firmas { margin-top: 42px; display: grid; grid-template-columns: 1fr 1fr; gap: 40px; text-align: center; }
    .firma-linea { border-top: 1px solid #334155; padding-top: 6px; font-size: 12px; color: #334155; }
    @page { margin: 14mm; }
  </style>
</head>
<body>
  <header>
    <div>
      <p class="kicker">Depósito Olanchito · Pollo Rey</p>
      <h1>Comprobante de Pago de Planilla</h1>
    </div>
    <div class="meta">
      <div><strong>Planilla:</strong> ${escapeHtml(meta.codigo)} (${escapeHtml(meta.tipo_label)})</div>
      <div><strong>Período:</strong> ${escapeHtml(formatDate(meta.fecha_inicio))} al ${escapeHtml(formatDate(meta.fecha_fin))}</div>
    </div>
  </header>
  <div class="grid">
    <div><strong>Empleado:</strong> ${escapeHtml(det.empleado_nombre)}</div>
    <div><strong>DNI / Identidad:</strong> ${escapeHtml(det.empleado_identidad)}</div>
    <div><strong>Puesto:</strong> ${escapeHtml(det.empleado_puesto)}</div>
    <div><strong>Días trabajados:</strong> ${det.dias_trabajados} · <strong>Sueldo base:</strong> ${escapeHtml(money(det.sueldo_base_mensual))}</div>
  </div>
  <div class="cols">
    <table>
      <thead><tr><th>Ingresos</th><th class="num">Monto</th></tr></thead>
      <tbody>
        <tr><td>Sueldo del período</td><td class="num">${escapeHtml(money(det.sueldo_periodo))}</td></tr>
        <tr><td>Horas extra (D:${escapeHtml(det.horas_extra_diurna_horas)}h / M:${escapeHtml(det.horas_extra_mixta_horas)}h / N:${escapeHtml(det.horas_extra_nocturna_horas)}h)</td><td class="num">${escapeHtml(money(det.horas_extra_monto))}</td></tr>
        <tr><td>Comisiones</td><td class="num">${escapeHtml(money(det.comisiones))}</td></tr>
        <tr><td>Bonos</td><td class="num">${escapeHtml(money(det.bonos))}</td></tr>
        <tr class="total-row"><td>Total Ingresos</td><td class="num">${escapeHtml(money(det.total_ingresos))}</td></tr>
      </tbody>
    </table>
    <table>
      <thead><tr><th>Deducciones</th><th class="num">Monto</th></tr></thead>
      <tbody>
        <tr><td>IHSS Laboral</td><td class="num">${escapeHtml(money(det.ihss_laboral))}</td></tr>
        <tr><td>RAP Laboral</td><td class="num">${escapeHtml(money(det.rap_laboral))}</td></tr>
        <tr><td>ISR Retenido</td><td class="num">${escapeHtml(money(det.isr_retenido))}</td></tr>
        <tr><td>Préstamos / Anticipos</td><td class="num">${escapeHtml(money(det.deduccion_prestamos))}</td></tr>
        <tr><td>Ausencias</td><td class="num">${escapeHtml(money(det.deduccion_ausencias))}</td></tr>
        <tr class="total-row"><td>Total Deducciones</td><td class="num">${escapeHtml(money(det.total_deducciones))}</td></tr>
      </tbody>
    </table>
  </div>
  <div class="neto-box">
    <span>NETO A RECIBIR</span>
    <span>${escapeHtml(money(det.neto_pagar))}</span>
  </div>
  ${det.notas ? `<p style="margin-top:10px;color:#475569;font-size:12px;"><strong>Observaciones:</strong> ${escapeHtml(det.notas)}</p>` : ""}
  <div class="firmas">
    <div class="firma-linea">Recibí Conforme · ${escapeHtml(det.empleado_nombre)}</div>
    <div class="firma-linea">Autorizado por · Gerencia / RRHH</div>
  </div>
</body>
</html>`)
  popup.document.close()
  popup.setTimeout(() => popup.print(), 300)
}

type NovedadDraft = {
  id: number | null
  empleado: string
  fecha: string
  periodo: string
  tipo: TipoNovedad
  cantidad_horas: string
  monto: string
  observaciones: string
}

const EMPTY_NOVEDAD: NovedadDraft = {
  id: null,
  empleado: "",
  fecha: new Date().toISOString().slice(0, 10),
  periodo: new Date().toISOString().slice(0, 7),
  tipo: "horas_extra_diurna",
  cantidad_horas: "",
  monto: "",
  observaciones: "",
}

export function RrhhPage() {
  const { user } = useAuth()
  const roleCode = user?.role?.code || ""
  const isGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")

  const [tab, setTab] = useState<
    "empleados" | "vacaciones" | "novedades" | "planillas" | "prestaciones" | "configuracion"
  >("empleados")
  const [dashboard, setDashboard] = useState<DashboardRRHH | null>(null)
  const [empleados, setEmpleados] = useState<Empleado[]>([])
  const [vacaciones, setVacaciones] = useState<Vacacion[]>([])
  const [novedades, setNovedades] = useState<NovedadPlanilla[]>([])
  const [planillas, setPlanillas] = useState<Planilla[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [pending, setPending] = useState(false)

  // Filtros
  const [query, setQuery] = useState("")
  const [filtroActivo, setFiltroActivo] = useState<"todos" | "activos" | "inactivos">("activos")
  const [filtroVacEmpleado, setFiltroVacEmpleado] = useState("")
  const [filtroVacEstado, setFiltroVacEstado] = useState("")
  const [filtroNovEmpleado, setFiltroNovEmpleado] = useState("")
  const [filtroNovTipo, setFiltroNovTipo] = useState("")
  const [filtroNovPendiente, setFiltroNovPendiente] = useState<"todos" | "pendientes" | "aplicadas">("todos")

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

  const [novModalOpen, setNovModalOpen] = useState(false)
  const [novDraft, setNovDraft] = useState<NovedadDraft>(EMPTY_NOVEDAD)

  // Generación de planilla
  const firstOfMonth = `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, "0")}-01`
  const todayIso = hoy.toISOString().slice(0, 10)
  const [plaTipo, setPlaTipo] = useState<"quincenal" | "mensual">("quincenal")
  const [plaInicio, setPlaInicio] = useState(firstOfMonth)
  const [plaFin, setPlaFin] = useState(todayIso)
  const [plaDesc, setPlaDesc] = useState("")
  const [plaPreview, setPlaPreview] = useState<PlanillaPreview | null>(null)
  const [detailPlanilla, setDetailPlanilla] = useState<Planilla | null>(null)

  // 13vo / 14vo mes
  const [prestTipo, setPrestTipo] = useState<"aguinaldo" | "decimocuarto">("aguinaldo")
  const [prestAnio, setPrestAnio] = useState(String(hoy.getFullYear()))
  const [prestCorte, setPrestCorte] = useState(todayIso)
  const [prestPreview, setPrestPreview] = useState<PrestacionAnualPreview | null>(null)

  // Config draft
  const [cfgDraft, setCfgDraft] = useState({
    tope_cesantia_meses: "25.00",
    dias_alerta_vacaciones_anticipada: "15",
    dias_alerta_vacaciones_urgente: "3",
    dias_recordatorio_aniversario: "15",
    horas_mensuales_base: "240",
    recargo_hora_extra_diurna: "25.00",
    recargo_hora_extra_mixta: "50.00",
    recargo_hora_extra_nocturna: "75.00",
    ihss_techo_salarial: "11903.13",
    ihss_tasa_laboral: "5.00",
    ihss_tasa_patronal: "8.50",
    rap_tasa_laboral: "1.50",
    rap_tasa_patronal: "1.50",
    rap_techo_salarial: "0.00",
    rap_aplicar_sobre_excedente_ihss: false,
    infop_tasa_patronal: "1.00",
    isr_gastos_medicos_anual: "40000.00",
  })

  const loadAll = useCallback(async () => {
    setError("")
    try {
      const [dashRes, empRes, vacRes, novRes, plaRes] = await Promise.all([
        api<DashboardRRHH>("/api/rrhh/dashboard/"),
        api<Empleado[]>("/api/rrhh/empleados/"),
        api<Vacacion[]>("/api/rrhh/vacaciones/"),
        api<NovedadPlanilla[]>("/api/rrhh/novedades/"),
        api<Planilla[]>("/api/rrhh/planillas/"),
      ])
      setDashboard(dashRes)
      setEmpleados(empRes)
      setVacaciones(vacRes)
      setNovedades(novRes)
      setPlanillas(plaRes)
      const cfg = dashRes.configuracion
      setCfgDraft({
        tope_cesantia_meses: cfg.tope_cesantia_meses,
        dias_alerta_vacaciones_anticipada: String(cfg.dias_alerta_vacaciones_anticipada),
        dias_alerta_vacaciones_urgente: String(cfg.dias_alerta_vacaciones_urgente),
        dias_recordatorio_aniversario: String(cfg.dias_recordatorio_aniversario),
        horas_mensuales_base: String(cfg.horas_mensuales_base ?? 240),
        recargo_hora_extra_diurna: cfg.recargo_hora_extra_diurna ?? "25.00",
        recargo_hora_extra_mixta: cfg.recargo_hora_extra_mixta ?? "50.00",
        recargo_hora_extra_nocturna: cfg.recargo_hora_extra_nocturna ?? "75.00",
        ihss_techo_salarial: cfg.ihss_techo_salarial ?? "11903.13",
        ihss_tasa_laboral: cfg.ihss_tasa_laboral ?? "5.00",
        ihss_tasa_patronal: cfg.ihss_tasa_patronal ?? "8.50",
        rap_tasa_laboral: cfg.rap_tasa_laboral ?? "1.50",
        rap_tasa_patronal: cfg.rap_tasa_patronal ?? "1.50",
        rap_techo_salarial: cfg.rap_techo_salarial ?? "0.00",
        rap_aplicar_sobre_excedente_ihss: Boolean(cfg.rap_aplicar_sobre_excedente_ihss),
        infop_tasa_patronal: cfg.infop_tasa_patronal ?? "1.00",
        isr_gastos_medicos_anual: cfg.isr_gastos_medicos_anual ?? "40000.00",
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

  const filteredNovedades = useMemo(() => {
    return novedades.filter((n) => {
      if (filtroNovEmpleado && String(n.empleado) !== filtroNovEmpleado) return false
      if (filtroNovTipo && n.tipo !== filtroNovTipo) return false
      if (filtroNovPendiente === "pendientes" && n.planilla !== null) return false
      if (filtroNovPendiente === "aplicadas" && n.planilla === null) return false
      return true
    })
  }, [novedades, filtroNovEmpleado, filtroNovTipo, filtroNovPendiente])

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
          horas_mensuales_base: Number(cfgDraft.horas_mensuales_base) || 240,
          recargo_hora_extra_diurna: cfgDraft.recargo_hora_extra_diurna || "25.00",
          recargo_hora_extra_mixta: cfgDraft.recargo_hora_extra_mixta || "50.00",
          recargo_hora_extra_nocturna: cfgDraft.recargo_hora_extra_nocturna || "75.00",
          ihss_techo_salarial: cfgDraft.ihss_techo_salarial || "11903.13",
          ihss_tasa_laboral: cfgDraft.ihss_tasa_laboral || "5.00",
          ihss_tasa_patronal: cfgDraft.ihss_tasa_patronal || "8.50",
          rap_tasa_laboral: cfgDraft.rap_tasa_laboral || "1.50",
          rap_tasa_patronal: cfgDraft.rap_tasa_patronal || "1.50",
          rap_techo_salarial: cfgDraft.rap_techo_salarial || "0.00",
          rap_aplicar_sobre_excedente_ihss: cfgDraft.rap_aplicar_sobre_excedente_ihss,
          infop_tasa_patronal: cfgDraft.infop_tasa_patronal || "1.00",
          isr_gastos_medicos_anual: cfgDraft.isr_gastos_medicos_anual || "40000.00",
        }),
      })
      setNotice("Configuración de RRHH y Planillas Honduras guardada.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar la configuración.")
    } finally {
      setPending(false)
    }
  }

  function openNewNovedad(empleadoId?: number) {
    const defaultEmp = empleadoId ? String(empleadoId) : empleados.find((x) => x.activo)?.id ? String(empleados.find((x) => x.activo)!.id) : ""
    setNovDraft({
      ...EMPTY_NOVEDAD,
      empleado: defaultEmp,
    })
    setError("")
    setNovModalOpen(true)
  }

  function openEditNovedad(nov: NovedadPlanilla) {
    setNovDraft({
      id: nov.id,
      empleado: String(nov.empleado),
      fecha: nov.fecha,
      periodo: nov.periodo,
      tipo: nov.tipo,
      cantidad_horas: nov.cantidad_horas,
      monto: nov.monto,
      observaciones: nov.observaciones,
    })
    setError("")
    setNovModalOpen(true)
  }

  function estimarMontoNovedad(empId: string, tipo: TipoNovedad, horasStr: string): string {
    const emp = empleados.find((e) => String(e.id) === empId)
    const hrs = Number(horasStr || 0)
    if (!emp || !Number.isFinite(hrs) || hrs <= 0) return ""
    const sueldo = Number(emp.sueldo_base || 0)
    const horasBase = Number(cfgDraft.horas_mensuales_base || 240) || 240
    const valorHora = sueldo / horasBase
    let factor = 1
    if (tipo === "horas_extra_diurna") factor = 1 + Number(cfgDraft.recargo_hora_extra_diurna || 25) / 100
    else if (tipo === "horas_extra_mixta") factor = 1 + Number(cfgDraft.recargo_hora_extra_mixta || 50) / 100
    else if (tipo === "horas_extra_nocturna") factor = 1 + Number(cfgDraft.recargo_hora_extra_nocturna || 75) / 100
    else if (tipo !== "ausencia") return ""
    return (valorHora * factor * hrs).toFixed(2)
  }

  async function saveNovedad(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    setError("")
    setNotice("")
    try {
      const payload = {
        empleado: Number(novDraft.empleado),
        fecha: novDraft.fecha,
        periodo: novDraft.periodo || novDraft.fecha.slice(0, 7),
        tipo: novDraft.tipo,
        cantidad_horas: novDraft.cantidad_horas || "0.00",
        monto: novDraft.monto || "0.00",
        observaciones: novDraft.observaciones.trim(),
      }
      if (novDraft.id) {
        await api(`/api/rrhh/novedades/${novDraft.id}/`, { method: "PATCH", body: JSON.stringify(payload) })
        setNotice("Novedad de planilla actualizada.")
      } else {
        await api("/api/rrhh/novedades/", { method: "POST", body: JSON.stringify(payload) })
        setNotice("Novedad registrada.")
      }
      setNovModalOpen(false)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo guardar la novedad.")
    } finally {
      setPending(false)
    }
  }

  async function deleteNovedad(nov: NovedadPlanilla) {
    if (!window.confirm(`¿Eliminar esta novedad de ${nov.empleado_nombre}?`)) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      await api(`/api/rrhh/novedades/${nov.id}/`, { method: "DELETE" })
      setNotice("Novedad eliminada.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo eliminar la novedad.")
    } finally {
      setPending(false)
    }
  }

  async function previsualizarPlanilla() {
    setPending(true)
    setError("")
    setNotice("")
    try {
      const res = await api<PlanillaPreview>("/api/rrhh/planillas/preview/", {
        method: "POST",
        body: JSON.stringify({
          tipo: plaTipo,
          fecha_inicio: plaInicio,
          fecha_fin: plaFin,
        }),
      })
      setPlaPreview(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo calcular la vista previa de planilla.")
    } finally {
      setPending(false)
    }
  }

  async function generarPlanillaBorrador(tipoOverride?: TipoPlanilla, inicioOverride?: string, finOverride?: string, descOverride?: string) {
    setPending(true)
    setError("")
    setNotice("")
    try {
      const created = await api<Planilla>("/api/rrhh/planillas/generar/", {
        method: "POST",
        body: JSON.stringify({
          tipo: tipoOverride ?? plaTipo,
          fecha_inicio: inicioOverride ?? plaInicio,
          fecha_fin: finOverride ?? plaFin,
          descripcion: descOverride ?? plaDesc,
        }),
      })
      setNotice(`Planilla ${created.codigo} generada en estado Borrador.`)
      setPlaPreview(null)
      setDetailPlanilla(created)
      if (tipoOverride) setTab("planillas")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo generar la planilla.")
    } finally {
      setPending(false)
    }
  }

  async function openPlanillaDetail(id: number) {
    setPending(true)
    setError("")
    try {
      const res = await api<Planilla>(`/api/rrhh/planillas/${id}/`)
      setDetailPlanilla(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el detalle de la planilla.")
    } finally {
      setPending(false)
    }
  }

  async function aprobarPlanilla(pla: Planilla) {
    if (!window.confirm(`¿Aprobar y contabilizar la planilla ${pla.codigo}? Esta acción generará el asiento contable automático.`)) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      const res = await api<Planilla>(`/api/rrhh/planillas/${pla.id}/aprobar/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setNotice(`Planilla ${res.codigo} aprobada y contabilizada (${res.partida_contable_numero || "Partida generada"}).`)
      if (detailPlanilla?.id === res.id) setDetailPlanilla(res)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo aprobar la planilla.")
    } finally {
      setPending(false)
    }
  }

  async function pagarPlanilla(pla: Planilla) {
    if (!window.confirm(`¿Marcar la planilla ${pla.codigo} como Pagada?`)) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      const res = await api<Planilla>(`/api/rrhh/planillas/${pla.id}/pagar/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setNotice(`Planilla ${res.codigo} marcada como Pagada.`)
      if (detailPlanilla?.id === res.id) setDetailPlanilla(res)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo marcar como pagada.")
    } finally {
      setPending(false)
    }
  }

  async function eliminarPlanilla(pla: Planilla) {
    if (!window.confirm(`¿Eliminar el borrador de planilla ${pla.codigo}? Sus novedades quedarán pendientes nuevamente.`)) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      await api(`/api/rrhh/planillas/${pla.id}/`, { method: "DELETE" })
      setNotice(`Borrador ${pla.codigo} eliminado.`)
      if (detailPlanilla?.id === pla.id) setDetailPlanilla(null)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo eliminar la planilla.")
    } finally {
      setPending(false)
    }
  }

  async function cargarPrestacionesPreview() {
    setPending(true)
    setError("")
    try {
      const params = new URLSearchParams({
        tipo: prestTipo,
        anio: prestAnio,
        fecha_corte: prestCorte,
      })
      const res = await api<PrestacionAnualPreview>(`/api/rrhh/prestaciones/preview/?${params.toString()}`)
      setPrestPreview(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo calcular el 13vo / 14vo mes.")
    } finally {
      setPending(false)
    }
  }

  function exportarPlanilla(pla: Planilla, formato: "excel" | "pdf") {
    const detalles = pla.detalles ?? []
    const filas: (string | number)[][] = [
      [
        "Empleado",
        "DNI",
        "Puesto",
        "Días",
        "Sueldo Período",
        "Horas Extra",
        "Comis./Bonos",
        "Total Ingresos",
        "IHSS Lab.",
        "RAP Lab.",
        "ISR",
        "Préstamos",
        "Ausencias",
        "Total Ded.",
        "Neto a Pagar",
      ],
      ...detalles.map((d) => [
        d.empleado_nombre,
        d.empleado_identidad,
        d.empleado_puesto,
        d.dias_trabajados,
        Number(d.sueldo_periodo),
        Number(d.horas_extra_monto),
        Number(d.comisiones) + Number(d.bonos),
        Number(d.total_ingresos),
        Number(d.ihss_laboral),
        Number(d.rap_laboral),
        Number(d.isr_retenido),
        Number(d.deduccion_prestamos),
        Number(d.deduccion_ausencias),
        Number(d.total_deducciones),
        Number(d.neto_pagar),
      ]),
    ]
    const hojas = [{ nombre: pla.codigo, filas, columnasMonto: [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14] }]
    const subtitulo = `${pla.tipo_label} · ${formatDate(pla.fecha_inicio)} al ${formatDate(pla.fecha_fin)} · Estado: ${pla.estado_label}`
    if (formato === "excel") {
      void downloadExcel(`Planilla_${pla.codigo}.xlsx`, hojas, { titulo: `Planilla ${pla.codigo}`, subtitulo })
    } else {
      downloadPdf(`Planilla_${pla.codigo}.pdf`, `Planilla ${pla.codigo}`, subtitulo, hojas)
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
          <button type="button" className="button button-secondary" onClick={() => openNewNovedad()}>
            + Registrar novedad / HE
          </button>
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
              className={tab === "novedades" ? "button" : "button button-secondary"}
              onClick={() => setTab("novedades")}
            >
              Novedades / Horas Extra ({novedades.filter((n) => n.planilla === null).length})
            </button>
            <button
              type="button"
              className={tab === "planillas" ? "button" : "button button-secondary"}
              onClick={() => setTab("planillas")}
            >
              Generar Planilla ({planillas.length})
            </button>
            <button
              type="button"
              className={tab === "prestaciones" ? "button" : "button button-secondary"}
              onClick={() => {
                setTab("prestaciones")
                if (!prestPreview) void cargarPrestacionesPreview()
              }}
            >
              13vo / 14vo Mes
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
              Configuración Honduras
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

          {tab === "novedades" ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", marginBottom: "1rem", flexWrap: "wrap" }}>
                <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap", flex: "1 1 320px" }}>
                  <select value={filtroNovEmpleado} onChange={(e) => setFiltroNovEmpleado(e.target.value)}>
                    <option value="">Todos los empleados</option>
                    {empleados.map((emp) => (
                      <option key={emp.id} value={String(emp.id)}>
                        {emp.nombre_completo}
                      </option>
                    ))}
                  </select>
                  <select value={filtroNovTipo} onChange={(e) => setFiltroNovTipo(e.target.value)}>
                    <option value="">Todos los tipos</option>
                    <option value="horas_extra_diurna">Horas Extra Diurna (+{cfgDraft.recargo_hora_extra_diurna}%)</option>
                    <option value="horas_extra_mixta">Horas Extra Mixta (+{cfgDraft.recargo_hora_extra_mixta}%)</option>
                    <option value="horas_extra_nocturna">Horas Extra Nocturna (+{cfgDraft.recargo_hora_extra_nocturna}%)</option>
                    <option value="comision">Comisión</option>
                    <option value="bono">Bono</option>
                    <option value="deduccion_prestamo">Deducción Préstamo</option>
                    <option value="ausencia">Ausencia</option>
                  </select>
                  <select
                    value={filtroNovPendiente}
                    onChange={(e) => setFiltroNovPendiente(e.target.value as "todos" | "pendientes" | "aplicadas")}
                  >
                    <option value="todos">Todas</option>
                    <option value="pendientes">Pendientes de planilla</option>
                    <option value="aplicadas">Ya aplicadas</option>
                  </select>
                </div>
                <button type="button" className="button" onClick={() => openNewNovedad()}>
                  + Nueva novedad
                </button>
              </div>

              <div className="table-wrap table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Fecha / Período</th>
                      <th>Empleado</th>
                      <th>Tipo</th>
                      <th>Horas</th>
                      <th>Monto</th>
                      <th>Estado</th>
                      <th>Observaciones</th>
                      <th>Acciones</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredNovedades.length === 0 ? (
                      <tr>
                        <td colSpan={8} style={{ textAlign: "center", padding: "1.5rem" }}>
                          No hay novedades registradas con este filtro.
                        </td>
                      </tr>
                    ) : (
                      filteredNovedades.map((n) => (
                        <tr key={n.id}>
                          <td>
                            <div>{formatDate(n.fecha)}</div>
                            <div style={{ fontSize: "0.78rem", opacity: 0.75 }}>{n.periodo}</div>
                          </td>
                          <td>
                            <strong>{n.empleado_nombre}</strong>
                            <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>{n.empleado_puesto}</div>
                          </td>
                          <td>
                            <span
                              className={`badge-pill ${
                                n.tipo === "deduccion_prestamo" || n.tipo === "ausencia" ? "badge-warn" : "badge-info"
                              }`}
                            >
                              {n.tipo_label}
                            </span>
                          </td>
                          <td>{Number(n.cantidad_horas) > 0 ? `${n.cantidad_horas} h` : "—"}</td>
                          <td>
                            <strong>{money(n.monto)}</strong>
                          </td>
                          <td>
                            {n.planilla ? (
                              <span className="badge-pill badge-ok">En {n.planilla_codigo}</span>
                            ) : (
                              <span className="badge-pill badge-muted">Pendiente</span>
                            )}
                          </td>
                          <td>{n.observaciones || "—"}</td>
                          <td>
                            {n.planilla === null ? (
                              <div style={{ display: "flex", gap: "0.35rem" }}>
                                <button type="button" className="button button-quiet" onClick={() => openEditNovedad(n)}>
                                  Editar
                                </button>
                                <button type="button" className="button button-quiet" onClick={() => deleteNovedad(n)}>
                                  Eliminar
                                </button>
                              </div>
                            ) : (
                              <span style={{ fontSize: "0.8rem", opacity: 0.65 }}>Bloqueada</span>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {tab === "planillas" ? (
            <div style={{ display: "grid", gap: "1rem" }}>
              {/* Generador de planilla */}
              <div className="panel" style={{ padding: "1rem" }}>
                <h2 style={{ marginTop: 0, marginBottom: "0.75rem", fontSize: "1.05rem" }}>
                  Calcular y Generar Planilla (Honduras)
                </h2>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))",
                    gap: "0.75rem",
                    alignItems: "end",
                  }}
                >
                  <label>
                    Tipo de planilla
                    <select value={plaTipo} onChange={(e) => setPlaTipo(e.target.value as "quincenal" | "mensual")}>
                      <option value="quincenal">Quincenal (15 días)</option>
                      <option value="mensual">Mensual (30 días)</option>
                    </select>
                  </label>
                  <label>
                    Fecha de inicio
                    <input type="date" value={plaInicio} onChange={(e) => setPlaInicio(e.target.value)} />
                  </label>
                  <label>
                    Fecha de fin
                    <input type="date" value={plaFin} onChange={(e) => setPlaFin(e.target.value)} />
                  </label>
                  <label>
                    Descripción / Referencia
                    <input
                      type="text"
                      placeholder="Ej. 1ra Quincena Diciembre"
                      value={plaDesc}
                      onChange={(e) => setPlaDesc(e.target.value)}
                    />
                  </label>
                </div>
                <div style={{ display: "flex", gap: "0.6rem", marginTop: "0.9rem", flexWrap: "wrap" }}>
                  <button type="button" className="button button-secondary" disabled={pending} onClick={previsualizarPlanilla}>
                    {pending ? "Calculando…" : "Vista previa por empleado"}
                  </button>
                  <button
                    type="button"
                    className="button"
                    disabled={pending}
                    onClick={() => void generarPlanillaBorrador()}
                  >
                    Generar borrador de planilla
                  </button>
                </div>

                {plaPreview ? (
                  <div style={{ marginTop: "1rem", borderTop: "1px solid rgba(148, 163, 184, 0.3)", paddingTop: "1rem" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
                      <strong>
                        Vista previa ({plaPreview.empleados_count} empleados) — Neto total:{" "}
                        {money(plaPreview.totales.total_neto_pagar)}
                      </strong>
                      <span style={{ fontSize: "0.85rem", opacity: 0.8 }}>
                        Aportes patronales (IHSS + RAP + INFOP): {money(plaPreview.totales.total_aportes_patronales)}
                      </span>
                    </div>
                    <div className="table-wrap table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>Empleado</th>
                            <th>Sueldo</th>
                            <th>H. Extra</th>
                            <th>Comis./Bonos</th>
                            <th>Total Ing.</th>
                            <th>IHSS Lab.</th>
                            <th>RAP Lab.</th>
                            <th>ISR</th>
                            <th>Prést./Aus.</th>
                            <th>Neto a Pagar</th>
                            <th>Patronal</th>
                            <th>Recibo</th>
                          </tr>
                        </thead>
                        <tbody>
                          {plaPreview.detalles.map((d) => (
                            <tr key={d.empleado_id}>
                              <td>
                                <strong>{d.empleado_nombre}</strong>
                                <div style={{ fontSize: "0.78rem", opacity: 0.75 }}>{d.empleado_puesto}</div>
                              </td>
                              <td>{money(d.sueldo_periodo)}</td>
                              <td>{money(d.horas_extra_monto)}</td>
                              <td>{money(Number(d.comisiones) + Number(d.bonos))}</td>
                              <td><strong>{money(d.total_ingresos)}</strong></td>
                              <td>{money(d.ihss_laboral)}</td>
                              <td>{money(d.rap_laboral)}</td>
                              <td>{money(d.isr_retenido)}</td>
                              <td>{money(Number(d.deduccion_prestamos) + Number(d.deduccion_ausencias))}</td>
                              <td><strong>{money(d.neto_pagar)}</strong></td>
                              <td style={{ fontSize: "0.82rem" }}>{money(d.total_aportes_patronales)}</td>
                              <td>
                                <button
                                  type="button"
                                  className="button button-quiet"
                                  onClick={() =>
                                    imprimirReciboEmpleado(d, {
                                      codigo: "VISTA-PREVIA",
                                      tipo_label: plaPreview.tipo.toUpperCase(),
                                      fecha_inicio: plaPreview.fecha_inicio,
                                      fecha_fin: plaPreview.fecha_fin,
                                    })
                                  }
                                >
                                  Recibo PDF
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : null}
              </div>

              {/* Historial de planillas */}
              <div className="panel" style={{ padding: "1rem" }}>
                <h2 style={{ marginTop: 0, marginBottom: "0.75rem", fontSize: "1.05rem" }}>
                  Planillas Registradas
                </h2>
                <div className="table-wrap table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Código</th>
                        <th>Tipo / Período</th>
                        <th>Bruto</th>
                        <th>Deducciones</th>
                        <th>Neto a Pagar</th>
                        <th>Patronales</th>
                        <th>Estado / Partida</th>
                        <th>Acciones</th>
                      </tr>
                    </thead>
                    <tbody>
                      {planillas.length === 0 ? (
                        <tr>
                          <td colSpan={8} style={{ textAlign: "center", padding: "1.5rem" }}>
                            Aún no se han generado planillas.
                          </td>
                        </tr>
                      ) : (
                        planillas.map((p) => (
                          <tr key={p.id}>
                            <td>
                              <strong>{p.codigo}</strong>
                              <div style={{ fontSize: "0.78rem", opacity: 0.75 }}>{p.detalles_count} emp.</div>
                            </td>
                            <td>
                              <div>{p.tipo_label}</div>
                              <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>
                                {formatDate(p.fecha_inicio)} – {formatDate(p.fecha_fin)}
                              </div>
                            </td>
                            <td>{money(p.total_ingresos_brutos)}</td>
                            <td>{money(p.total_deducciones)}</td>
                            <td><strong>{money(p.total_neto_pagar)}</strong></td>
                            <td>{money(p.total_aportes_patronales)}</td>
                            <td>
                              <span
                                className={`badge-pill ${
                                  p.estado === "pagada" ? "badge-ok" : p.estado === "aprobada" ? "badge-info" : "badge-warn"
                                }`}
                              >
                                {p.estado_label}
                              </span>
                              {p.partida_contable_numero ? (
                                <div style={{ fontSize: "0.78rem", opacity: 0.8, marginTop: "0.2rem" }}>
                                  Asiento: {p.partida_contable_numero}
                                </div>
                              ) : null}
                            </td>
                            <td>
                              <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                                <button type="button" className="button button-quiet" onClick={() => void openPlanillaDetail(p.id)}>
                                  Detalle / Recibos
                                </button>
                                {p.estado === "borrador" ? (
                                  <>
                                    <button type="button" className="button button-quiet" onClick={() => void aprobarPlanilla(p)}>
                                      Aprobar y Contabilizar
                                    </button>
                                    <button type="button" className="button button-quiet" onClick={() => void eliminarPlanilla(p)}>
                                      Eliminar
                                    </button>
                                  </>
                                ) : null}
                                {p.estado === "aprobada" ? (
                                  <button type="button" className="button button-quiet" onClick={() => void pagarPlanilla(p)}>
                                    Marcar Pagada
                                  </button>
                                ) : null}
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

          {tab === "prestaciones" ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <h2 style={{ marginTop: 0, marginBottom: "0.75rem", fontSize: "1.05rem" }}>
                Cálculo de Aguinaldo (13vo Mes) y Décimo Cuarto Mes (14vo)
              </h2>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))",
                  gap: "0.75rem",
                  alignItems: "end",
                  marginBottom: "1rem",
                }}
              >
                <label>
                  Prestación
                  <select
                    value={prestTipo}
                    onChange={(e) => setPrestTipo(e.target.value as "aguinaldo" | "decimocuarto")}
                  >
                    <option value="aguinaldo">Aguinaldo (13vo Mes · Ene–Dic)</option>
                    <option value="decimocuarto">Décimo Cuarto Mes (14vo · Jul–Jun)</option>
                  </select>
                </label>
                <label>
                  Año
                  <input type="number" min={2020} max={2100} value={prestAnio} onChange={(e) => setPrestAnio(e.target.value)} />
                </label>
                <label>
                  Fecha de corte
                  <input type="date" value={prestCorte} onChange={(e) => setPrestCorte(e.target.value)} />
                </label>
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                  <button type="button" className="button button-secondary" disabled={pending} onClick={cargarPrestacionesPreview}>
                    Calcular
                  </button>
                  {prestPreview ? (
                    <button
                      type="button"
                      className="button"
                      disabled={pending}
                      onClick={() =>
                        void generarPlanillaBorrador(
                          prestPreview.tipo,
                          prestPreview.periodo_inicio,
                          prestPreview.fecha_corte,
                          `${prestPreview.tipo === "aguinaldo" ? "Aguinaldo 13vo" : "14vo Mes"} ${prestPreview.anio}`
                        )
                      }
                    >
                      Generar Planilla
                    </button>
                  ) : null}
                </div>
              </div>

              {prestPreview ? (
                <>
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
                    <span>
                      Período legal: <strong>{formatDate(prestPreview.periodo_inicio)}</strong> al{" "}
                      <strong>{formatDate(prestPreview.periodo_fin)}</strong> (corte {formatDate(prestPreview.fecha_corte)})
                    </span>
                    <strong style={{ fontSize: "1.1rem" }}>Total a pagar: {money(prestPreview.total_monto)}</strong>
                  </div>
                  <div className="table-wrap table-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>Empleado</th>
                          <th>Puesto</th>
                          <th>Fecha ingreso</th>
                          <th>Sueldo base</th>
                          <th>Días / 360</th>
                          <th>Proporción</th>
                          <th>Monto a pagar</th>
                        </tr>
                      </thead>
                      <tbody>
                        {prestPreview.empleados.map((e) => (
                          <tr key={e.empleado_id}>
                            <td>
                              <strong>{e.nombre_completo}</strong>
                              <div style={{ fontSize: "0.78rem", opacity: 0.75 }}>{e.identidad}</div>
                            </td>
                            <td>{e.puesto}</td>
                            <td>{formatDate(e.fecha_ingreso)}</td>
                            <td>{money(e.sueldo_base)}</td>
                            <td>{e.dias_trabajados} / 360</td>
                            <td>
                              <span className={`badge-pill ${e.completo ? "badge-ok" : "badge-info"}`}>
                                {e.completo ? "100% Completo" : "Proporcional"}
                              </span>
                            </td>
                            <td><strong>{money(e.monto)}</strong></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              ) : (
                <p style={{ opacity: 0.75 }}>Presiona "Calcular" para ver el detalle proporcional por empleado.</p>
              )}
            </div>
          ) : null}

          {tab === "configuracion" ? (
            <div className="panel" style={{ padding: "1.25rem", maxWidth: "820px" }}>
              <h2 style={{ marginTop: 0 }}>Parámetros Laborales, Planilla Honduras y Alertas</h2>
              <form onSubmit={saveConfiguracion} style={{ display: "grid", gap: "1rem" }}>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 220px), 1fr))", gap: "0.85rem" }}>
                  <label>
                    Tope de cesantía (meses, 0 = sin tope)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.tope_cesantia_meses}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, tope_cesantia_meses: sanitizeMoneyInput(e.target.value, 2) })}
                      onBlur={() => setCfgDraft({ ...cfgDraft, tope_cesantia_meses: formatMoneyBlur(cfgDraft.tope_cesantia_meses, 2) || "0.00" })}
                    />
                  </label>
                  <label>
                    Alerta anticipada vacaciones (días)
                    <input
                      type="number"
                      min={1}
                      value={cfgDraft.dias_alerta_vacaciones_anticipada}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, dias_alerta_vacaciones_anticipada: e.target.value })}
                    />
                  </label>
                  <label>
                    Alerta urgente vacaciones (días)
                    <input
                      type="number"
                      min={1}
                      value={cfgDraft.dias_alerta_vacaciones_urgente}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, dias_alerta_vacaciones_urgente: e.target.value })}
                    />
                  </label>
                  <label>
                    Recordatorio aniversario (días)
                    <input
                      type="number"
                      min={0}
                      value={cfgDraft.dias_recordatorio_aniversario}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, dias_recordatorio_aniversario: e.target.value })}
                    />
                  </label>
                </div>

                <h3 style={{ margin: "0.25rem 0 0", fontSize: "0.98rem" }}>Horas Extra</h3>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: "0.85rem" }}>
                  <label>
                    Horas base mensuales
                    <input
                      type="number"
                      min={1}
                      value={cfgDraft.horas_mensuales_base}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, horas_mensuales_base: e.target.value })}
                    />
                  </label>
                  <label>
                    Recargo HE Diurna (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.recargo_hora_extra_diurna}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, recargo_hora_extra_diurna: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    Recargo HE Mixta (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.recargo_hora_extra_mixta}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, recargo_hora_extra_mixta: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    Recargo HE Nocturna (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.recargo_hora_extra_nocturna}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, recargo_hora_extra_nocturna: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                </div>

                <h3 style={{ margin: "0.25rem 0 0", fontSize: "0.98rem" }}>IHSS, RAP, INFOP e ISR</h3>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 180px), 1fr))", gap: "0.85rem" }}>
                  <label>
                    Techo salarial IHSS (L)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.ihss_techo_salarial}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, ihss_techo_salarial: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    IHSS Laboral (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.ihss_tasa_laboral}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, ihss_tasa_laboral: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    IHSS Patronal (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.ihss_tasa_patronal}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, ihss_tasa_patronal: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    RAP Laboral (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.rap_tasa_laboral}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, rap_tasa_laboral: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    RAP Patronal (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.rap_tasa_patronal}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, rap_tasa_patronal: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    Techo RAP (L, 0 = sin techo)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.rap_techo_salarial}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, rap_techo_salarial: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    INFOP Patronal (%)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.infop_tasa_patronal}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, infop_tasa_patronal: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                  <label>
                    Gastos Médicos Anual ISR (L)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={cfgDraft.isr_gastos_medicos_anual}
                      onChange={(e) => setCfgDraft({ ...cfgDraft, isr_gastos_medicos_anual: sanitizeMoneyInput(e.target.value, 2) })}
                    />
                  </label>
                </div>
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <input
                    type="checkbox"
                    checked={cfgDraft.rap_aplicar_sobre_excedente_ihss}
                    onChange={(e) => setCfgDraft({ ...cfgDraft, rap_aplicar_sobre_excedente_ihss: e.target.checked })}
                  />
                  Calcular RAP solo sobre el excedente del techo salarial del IHSS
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

      {/* Modal Registrar/Editar Novedad de Planilla */}
      <Modal
        open={novModalOpen}
        onClose={() => setNovModalOpen(false)}
        title={novDraft.id ? "Editar novedad de planilla" : "Registrar novedad / horas extra"}
      >
        <form onSubmit={saveNovedad} style={{ display: "grid", gap: "0.85rem" }}>
          <label>
            Empleado *
            <select
              required
              value={novDraft.empleado}
              onChange={(e) => {
                const empId = e.target.value
                const est = estimarMontoNovedad(empId, novDraft.tipo, novDraft.cantidad_horas)
                setNovDraft({
                  ...novDraft,
                  empleado: empId,
                  monto: est || novDraft.monto,
                })
              }}
            >
              <option value="">Seleccione un empleado…</option>
              {empleados.filter((x) => x.activo).map((emp) => (
                <option key={emp.id} value={String(emp.id)}>
                  {emp.nombre_completo} ({money(emp.sueldo_base)})
                </option>
              ))}
            </select>
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: "0.75rem" }}>
            <label>
              Fecha *
              <input
                required
                type="date"
                value={novDraft.fecha}
                onChange={(e) =>
                  setNovDraft({
                    ...novDraft,
                    fecha: e.target.value,
                    periodo: e.target.value ? e.target.value.slice(0, 7) : novDraft.periodo,
                  })
                }
              />
            </label>
            <label>
              Período (YYYY-MM)
              <input
                value={novDraft.periodo}
                onChange={(e) => setNovDraft({ ...novDraft, periodo: e.target.value })}
                placeholder="2026-12"
              />
            </label>
          </div>
          <label>
            Tipo de novedad *
            <select
              value={novDraft.tipo}
              onChange={(e) => {
                const nextTipo = e.target.value as TipoNovedad
                const est = estimarMontoNovedad(novDraft.empleado, nextTipo, novDraft.cantidad_horas)
                setNovDraft({ ...novDraft, tipo: nextTipo, monto: est || "" })
              }}
            >
              <option value="horas_extra_diurna">Horas Extra Diurna (+{cfgDraft.recargo_hora_extra_diurna}%)</option>
              <option value="horas_extra_mixta">Horas Extra Mixta (+{cfgDraft.recargo_hora_extra_mixta}%)</option>
              <option value="horas_extra_nocturna">Horas Extra Nocturna (+{cfgDraft.recargo_hora_extra_nocturna}%)</option>
              <option value="comision">Comisión</option>
              <option value="bono">Bono</option>
              <option value="deduccion_prestamo">Deducción Préstamo</option>
              <option value="ausencia">Ausencia</option>
            </select>
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: "0.75rem" }}>
            <label>
              Cantidad de horas
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={novDraft.cantidad_horas}
                onChange={(e) => {
                  const hrs = sanitizeMoneyInput(e.target.value, 2)
                  const est = estimarMontoNovedad(novDraft.empleado, novDraft.tipo, hrs)
                  setNovDraft({ ...novDraft, cantidad_horas: hrs, monto: est || novDraft.monto })
                }}
              />
            </label>
            <label>
              Monto (L)
              <input
                type="text"
                inputMode="decimal"
                placeholder="Auto si horas > 0"
                value={novDraft.monto}
                onChange={(e) => setNovDraft({ ...novDraft, monto: sanitizeMoneyInput(e.target.value, 2) })}
              />
            </label>
          </div>
          <label>
            Observaciones
            <textarea
              rows={2}
              value={novDraft.observaciones}
              onChange={(e) => setNovDraft({ ...novDraft, observaciones: e.target.value })}
            />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="button button-secondary" onClick={() => setNovModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={pending}>
              {pending ? "Guardando…" : "Guardar"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal Detalle de Planilla y Recibos */}
      <Modal
        open={Boolean(detailPlanilla)}
        onClose={() => setDetailPlanilla(null)}
        title={detailPlanilla ? `Planilla ${detailPlanilla.codigo} · ${detailPlanilla.tipo_label}` : ""}
      >
        {detailPlanilla ? (
          <div style={{ display: "grid", gap: "0.9rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
              <div>
                <div>
                  <strong>Período:</strong> {formatDate(detailPlanilla.fecha_inicio)} al {formatDate(detailPlanilla.fecha_fin)}
                </div>
                <div style={{ fontSize: "0.85rem", opacity: 0.8 }}>
                  Estado: <strong>{detailPlanilla.estado_label}</strong>
                  {detailPlanilla.partida_contable_numero ? ` · Partida ${detailPlanilla.partida_contable_numero}` : ""}
                </div>
              </div>
              <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                <button type="button" className="button button-secondary" onClick={() => exportarPlanilla(detailPlanilla, "excel")}>
                  Excel
                </button>
                <button type="button" className="button button-secondary" onClick={() => exportarPlanilla(detailPlanilla, "pdf")}>
                  PDF General
                </button>
                {detailPlanilla.estado === "borrador" ? (
                  <button type="button" className="button" disabled={pending} onClick={() => void aprobarPlanilla(detailPlanilla)}>
                    Aprobar y Contabilizar
                  </button>
                ) : null}
                {detailPlanilla.estado === "aprobada" ? (
                  <button type="button" className="button" disabled={pending} onClick={() => void pagarPlanilla(detailPlanilla)}>
                    Marcar Pagada
                  </button>
                ) : null}
              </div>
            </div>

            <div className="table-wrap table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Empleado</th>
                    <th>Ingresos</th>
                    <th>IHSS/RAP/ISR</th>
                    <th>Prést./Aus.</th>
                    <th>Neto</th>
                    <th>Patronal</th>
                    <th>Recibo</th>
                  </tr>
                </thead>
                <tbody>
                  {(detailPlanilla.detalles ?? []).map((d) => (
                    <tr key={d.id ?? d.empleado_id}>
                      <td>
                        <strong>{d.empleado_nombre}</strong>
                        <div style={{ fontSize: "0.78rem", opacity: 0.75 }}>{d.empleado_puesto}</div>
                      </td>
                      <td>{money(d.total_ingresos)}</td>
                      <td>
                        {money(Number(d.ihss_laboral) + Number(d.rap_laboral) + Number(d.isr_retenido))}
                      </td>
                      <td>{money(Number(d.deduccion_prestamos) + Number(d.deduccion_ausencias))}</td>
                      <td><strong>{money(d.neto_pagar)}</strong></td>
                      <td>{money(d.total_aportes_patronales)}</td>
                      <td>
                        <button
                          type="button"
                          className="button button-quiet"
                          onClick={() =>
                            imprimirReciboEmpleado(d, {
                              codigo: detailPlanilla.codigo,
                              tipo_label: detailPlanilla.tipo_label,
                              fecha_inicio: detailPlanilla.fecha_inicio,
                              fecha_fin: detailPlanilla.fecha_fin,
                            })
                          }
                        >
                          Recibo PDF
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  )
}
