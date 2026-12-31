import type {
  CuentaBancaria,
  CuentasBancariasListResponse,
  EstadoCuentaClienteResponse,
  LoginResponse,
  ProductoCodigoBarra,
  ReglaCodigoPesoVariable,
  TipoEmpaque,
  Producto,
} from "./types.ts"

export const ACCESS_KEY = "pollo_access"
export const REFRESH_KEY = "pollo_refresh"
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/+$/, "")

export function resolveApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  const normalized = path.startsWith("/") ? path : `/${path}`
  if (normalized === "/api" || normalized.startsWith("/api/")) {
    return `${API_BASE_URL}${normalized.slice(4)}`
  }
  return `${API_BASE_URL}${normalized}`
}

const FIELD_LABELS: Record<string, string> = {
  username: "Usuario",
  password: "Contraseña",
  first_name: "Nombre",
  last_name: "Apellido",
  email: "Correo",
  phone: "Teléfono",
  role_id: "Rol",
  is_active: "Estado",
  nombre: "Nombre",
  codigo: "Código",
  codigo_barra: "Código de barra",
  tipo_empaque: "Tipo de empaque",
  factor_conversion: "Factor de conversión",
  prefijo: "Prefijo",
  longitud_total: "Longitud total",
  peso_inicio: "Inicio del peso",
  peso_longitud: "Longitud del peso",
  peso_decimales: "Decimales del peso",
  rtn: "RTN",
  telefono: "Teléfono",
  zona: "Zona",
  ruta: "Ruta",
  categoria_id: "Categoría",
  monto_solicitado: "Monto solicitado",
  monto_aprobado: "Monto aprobado",
  minima: "Cantidad mínima",
  stock_minimo: "Stock mínimo",
  stock_maximo: "Stock máximo",
  limite_credito: "Límite de crédito",
  punto_id: "Punto de venta",
  vendedor_id: "Vendedor",
  latitud: "Latitud",
  longitud: "Longitud",
  dia_ruta: "Día de ruta",
  modelo: "Modelo",
  placa: "Placa",
  equipo_modelo: "Modelo del equipo",
  equipo_placa: "Placa",
  equipo_foto: "Foto",
  equipo_latitud: "Latitud del equipo",
  equipo_longitud: "Longitud del equipo",
  ubicacion: "Ubicación",
  precio: "Precio",
  precio_base: "Precio de lista",
  precio_minimo: "Precio mínimo",
  precio_especial: "Precio especial",
  costo_ultimo: "Precio de costo",
  margen_minimo_porcentaje: "Margen mínimo (%)",
  unidad: "Unidad",
  cliente_id: "Cliente",
  producto_id: "Producto",
  cantidad: "Cantidad",
  lote: "Lote",
  fecha_vencimiento: "Vencimiento",
  existencia_id: "Existencia",
  vehiculo_id: "Vehículo",
  fecha: "Fecha",
  linea_id: "Línea",
  carga_id: "Carga",
  regresado: "Regresó",
  lineas: "Conteo",
  despacho_linea_id: "Producto",
  carga_linea_id: "Producto",
  monto: "Monto",
  forma: "Forma de pago",
  nombre_completo: "Nombre completo",
  identidad: "Identidad (DNI)",
  puesto: "Puesto / cargo",
  sueldo_base: "Sueldo base mensual",
  fecha_ingreso: "Fecha de ingreso",
  fecha_inicio: "Fecha de inicio",
  fecha_fin: "Fecha de fin",
  dias_tomados: "Días tomados",
  tope_cesantia_meses: "Tope de cesantía",
  nombre_emisor: "Nombre del emisor",
  nombre_comercial: "Nombre comercial",
  propietario: "Propietario",
  direccion: "Dirección",
  correo: "Correo electrónico",
  cai: "CAI",
  serie: "Serie SAR",
  rango_desde: "Rango desde",
  rango_hasta: "Rango hasta",
  correlativo_actual: "Correlativo actual",
  fecha_limite_emision: "Fecha límite de emisión",
}

export interface ErrorUbicacion {
  archivo: string
  linea: number
  funcion: string
}

export interface ErrorDetalleAdmin {
  endpoint: string
  excepcion: string
  ubicacion: ErrorUbicacion
  causa_probable: string
  accion_sugerida: string
  [key: string]: unknown
}

export interface StandardApiErrorPayload {
  error_id?: string
  tipo_error?: string
  mensaje_usuario?: string
  reintentable?: boolean
  detail?: string
  errores?: unknown
  code?: string
  detalle_admin?: ErrorDetalleAdmin
}

export interface ApiErrorOptions {
  errorId?: string
  tipoError?: string
  mensajeUsuario?: string
  reintentable?: boolean
  detalleAdmin?: ErrorDetalleAdmin
  errores?: unknown
  payload?: unknown
}

export class ApiError extends Error {
  status: number
  errorId?: string
  tipoError?: string
  mensajeUsuario?: string
  reintentable: boolean
  detalleAdmin?: ErrorDetalleAdmin
  errores?: unknown
  payload?: unknown

  constructor(status: number, message: string, options: ApiErrorOptions = {}) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.errorId = options.errorId
    this.tipoError = options.tipoError
    this.mensajeUsuario = options.mensajeUsuario ?? message
    this.reintentable = Boolean(options.reintentable)
    this.detalleAdmin = options.detalleAdmin
    this.errores = options.errores
    this.payload = options.payload
  }
}

const ERROR_METADATA_KEYS = new Set([
  "error_id",
  "tipo_error",
  "mensaje_usuario",
  "reintentable",
  "detalle_admin",
  "code",
  "errores",
])

function messageFrom(value: unknown): string {
  if (typeof value === "string") return value
  if (Array.isArray(value)) return value.map(messageFrom).filter(Boolean).join(" ")
  if (value && typeof value === "object") return formatApiError(value)
  return ""
}

function formatFieldEntries(data: Record<string, unknown>, ignoreMetadata = false): string {
  const parts: string[] = []
  for (const [key, value] of Object.entries(data)) {
    if (ignoreMetadata && ERROR_METADATA_KEYS.has(key)) continue
    const text = messageFrom(value)
    if (!text) continue
    const label = FIELD_LABELS[key]
    parts.push(label ? `${label}: ${text}` : text)
  }
  return parts.join(" ")
}

export function formatApiError(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "No se pudo completar la acción."
  const data = payload as Record<string, unknown>
  if (data.tipo_error === "VALIDATION_ERROR" && data.errores !== undefined) {
    const formattedErrors =
      typeof data.errores === "object" && data.errores !== null && !Array.isArray(data.errores)
        ? formatFieldEntries(data.errores as Record<string, unknown>)
        : messageFrom(data.errores)
    if (formattedErrors) return formattedErrors
  }
  if (typeof data.mensaje_usuario === "string" && data.mensaje_usuario.trim()) {
    return data.mensaje_usuario.trim()
  }
  if (typeof data.detail === "string" && data.detail.trim()) return data.detail.trim()
  return formatFieldEntries(data, true) || "No se pudo completar la acción."
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function extractDetalleAdmin(value: unknown): ErrorDetalleAdmin | undefined {
  const rec = asRecord(value)
  if (!rec) return undefined
  const ub = asRecord(rec.ubicacion)
  return {
    ...rec,
    endpoint: typeof rec.endpoint === "string" ? rec.endpoint : "N/A",
    excepcion: typeof rec.excepcion === "string" ? rec.excepcion : "N/A",
    ubicacion: {
      archivo: typeof ub?.archivo === "string" ? ub.archivo : "N/A",
      linea: typeof ub?.linea === "number" ? ub.linea : 0,
      funcion: typeof ub?.funcion === "string" ? ub.funcion : "N/A",
    },
    causa_probable: typeof rec.causa_probable === "string" ? rec.causa_probable : "N/A",
    accion_sugerida: typeof rec.accion_sugerida === "string" ? rec.accion_sugerida : "N/A",
  }
}

export function buildApiError(status: number, payload: unknown, fallbackMessage?: string): ApiError {
  const rec = asRecord(payload)
  const formatted = payload ? formatApiError(payload) : ""
  const message =
    formatted && formatted !== "No se pudo completar la acción."
      ? formatted
      : (fallbackMessage ?? (formatted || "No se pudo completar la acción."))

  return new ApiError(status, message, {
    errorId: typeof rec?.error_id === "string" ? rec.error_id : undefined,
    tipoError: typeof rec?.tipo_error === "string" ? rec.tipo_error : undefined,
    mensajeUsuario:
      typeof rec?.mensaje_usuario === "string" && rec.mensaje_usuario.trim()
        ? rec.mensaje_usuario.trim()
        : message,
    reintentable: Boolean(rec?.reintentable),
    detalleAdmin: extractDetalleAdmin(rec?.detalle_admin),
    errores: rec?.errores,
    payload,
  })
}

export function classifyNetworkError(): ApiError {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return new ApiError(0, "Sin conexión a internet en tu dispositivo.", {
      tipoError: "OFFLINE",
      reintentable: true,
    })
  }
  return new ApiError(0, "No se pudo conectar con el servidor. Verifica que el sistema esté en línea.", {
    tipoError: "SERVER_UNREACHABLE",
    reintentable: true,
  })
}

export function resolveError(cause: unknown, fallback: string): ApiError | string {
  if (cause instanceof ApiError) return cause
  return fallback
}

let refreshPromise: Promise<string | null> | null = null

const GET_RETRY_DELAYS_MS = [400, 1000] as const
const SESSION_EXPIRED_MSG = "Tu sesión venció. Inicia sesión nuevamente."
export const SESSION_REPLACED_NOTICE_KEY = "pollo_session_replaced_notice"
const SESSION_REPLACED_MSG =
  "Tu sesión se cerró automáticamente porque alguien inició sesión en esta cuenta. Si no fuiste tú, avisa al administrador para que revise el acceso y decida si cambiar la contraseña."

function isAuthExcludedPath(path: string): boolean {
  const lower = path.toLowerCase()
  return (
    lower.includes("/auth/login") ||
    lower.includes("/auth/refresh") ||
    lower.includes("/token/") ||
    lower.includes("/token/refresh")
  )
}

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError"
}

function sleep(ms: number, signal?: AbortSignal | null): Promise<void> {
  if (signal?.aborted) {
    return Promise.reject(new DOMException("Aborted", "AbortError"))
  }
  return new Promise((resolve, reject) => {
    const timer = globalThis.setTimeout(() => {
      signal?.removeEventListener("abort", onAbort)
      resolve()
    }, ms)
    function onAbort() {
      globalThis.clearTimeout(timer)
      reject(new DOMException("Aborted", "AbortError"))
    }
    signal?.addEventListener("abort", onAbort, { once: true })
  })
}

async function refreshAccess(): Promise<string | null> {
  const refresh = localStorage.getItem(REFRESH_KEY)
  if (!refresh) return null
  try {
    const response = await fetch(resolveApiUrl("/api/auth/refresh/"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh }),
    })
    if (!response.ok) return null
    const data = (await response.json()) as { access?: string; refresh?: string }
    if (!data.access) return null
    localStorage.setItem(ACCESS_KEY, data.access)
    if (data.refresh) localStorage.setItem(REFRESH_KEY, data.refresh)
    return data.access
  } catch {
    return null
  }
}

export async function api<T>(path: string, init: RequestInit = {}, _retry = false): Promise<T> {
  const isGet = (init.method || "GET").toUpperCase() === "GET"
  const maxAttempts = isGet ? GET_RETRY_DELAYS_MS.length : 0

  for (let attempt = 0; attempt <= maxAttempts; attempt++) {
    const headers = new Headers(init.headers)
    if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json")
    }
    const access = localStorage.getItem(ACCESS_KEY)
    if (access) headers.set("Authorization", `Bearer ${access}`)

    let response: Response
    try {
      response = await fetch(resolveApiUrl(path), { ...init, headers })
    } catch (err: unknown) {
      if (isAbortError(err) || init.signal?.aborted) throw err
      const canRetryNetwork = isGet && attempt < maxAttempts && (typeof navigator === "undefined" || navigator.onLine)
      if (canRetryNetwork) {
        await sleep(GET_RETRY_DELAYS_MS[attempt], init.signal)
        continue
      }
      throw classifyNetworkError()
    }

    if (response.status === 401 && !_retry && !isAuthExcludedPath(path)) {
      let raw401Text = ""
      let data401: unknown = null
      try {
        raw401Text = await response.clone().text()
        data401 = raw401Text ? (JSON.parse(raw401Text) as unknown) : null
      } catch {
        data401 = null
      }
      const isSessionReplaced =
        typeof data401 === "object" &&
        data401 !== null &&
        "code" in data401 &&
        (data401 as { code?: unknown }).code === "SESSION_REPLACED"

      if (isSessionReplaced) {
        clearSession()
        if (typeof window !== "undefined") {
          try {
            sessionStorage.setItem(SESSION_REPLACED_NOTICE_KEY, SESSION_REPLACED_MSG)
          } catch {
            // ignore storage errors
          }
          window.dispatchEvent(new Event("pollo:unauthorized"))
          if (window.location.pathname !== "/login") {
            window.location.assign("/login")
          }
        }
        throw buildApiError(401, data401, SESSION_REPLACED_MSG)
      }

      refreshPromise ??= refreshAccess().finally(() => {
        refreshPromise = null
      })
      const next = await refreshPromise
      if (next) return api<T>(path, init, true)
      clearSession()
      window.dispatchEvent(new Event("pollo:unauthorized"))
      if (typeof window !== "undefined" && window.location.pathname !== "/login") {
        window.location.assign("/login")
      }
      throw buildApiError(401, data401, SESSION_EXPIRED_MSG)
    }

    const text = await response.text()
    let data: unknown = null
    try {
      data = text ? (JSON.parse(text) as unknown) : null
    } catch {
      data = null
    }
    if (!response.ok) {
      if (response.status === 401 && !isAuthExcludedPath(path)) {
        throw buildApiError(401, data, SESSION_EXPIRED_MSG)
      }
      const payloadRec = asRecord(data)
      const isRetryableResponse =
        response.status !== 429 &&
        (response.status === 503 || payloadRec?.reintentable === true || payloadRec?.tipo_error === "DB_LOCKED")
      if (isGet && isRetryableResponse && attempt < maxAttempts) {
        await sleep(GET_RETRY_DELAYS_MS[attempt], init.signal)
        continue
      }
      throw buildApiError(response.status, data)
    }
    return data as T
  }

  throw classifyNetworkError()
}

export async function downloadAuthorized(path: string, filename: string) {
  const headers = new Headers()
  const access = localStorage.getItem(ACCESS_KEY)
  if (access) headers.set("Authorization", `Bearer ${access}`)
  let response: Response
  try {
    response = await fetch(resolveApiUrl(path), { headers })
  } catch {
    throw classifyNetworkError()
  }
  if (!response.ok) {
    const text = await response.text()
    let payload: unknown = null
    try {
      payload = text ? JSON.parse(text) : null
    } catch {
      payload = null
    }
    throw buildApiError(response.status, payload)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

export function saveSession(session: LoginResponse) {
  localStorage.setItem(ACCESS_KEY, session.access)
  localStorage.setItem(REFRESH_KEY, session.refresh)
}

export function clearSession() {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

export interface VehiculoMantenimientoResumen {
  id: number
  codigo: string
  nombre: string
  tipo: string
  tipo_label: string
  kilometraje_actual: number
  en_mantenimiento: boolean
  motivo_mantenimiento: string
  mantenimiento_desde: string | null
  ordenes_abiertas: number
  alertas_count: number
  tiene_vencidas: boolean
}

export interface PlanMantenimientoItem {
  id: number
  vehiculo: number
  vehiculo_codigo: string
  vehiculo_nombre: string
  kilometraje_actual: number
  nombre_servicio: string
  cada_km: number | null
  cada_dias: number | null
  ultimo_km: number
  ultima_fecha: string | null
  proximo_km: number | null
  proxima_fecha: string | null
  alerta_km_previo: number
  alerta_dias_previo: number
  activo: boolean
  estado_alerta: "vencido" | "proximo" | "al_dia"
  km_restantes: number | null
  dias_restantes: number | null
  motivo: string
}

export interface OrdenMantenimientoItem {
  id: number
  codigo: string
  vehiculo: number
  vehiculo_codigo: string
  vehiculo_nombre: string
  vehiculo_en_mantenimiento: boolean
  plan_preventivo: number | null
  plan_nombre: string | null
  tipo: "preventivo" | "correctivo"
  tipo_label: string
  descripcion: string
  taller_proveedor: number | null
  taller_nombre: string
  fecha_ingreso: string
  fecha_salida: string | null
  kilometraje_ingreso: number
  estado: "abierta" | "en_proceso" | "completada" | "cancelada"
  estado_label: string
  costo_mano_obra: string
  costo_repuestos: string
  costo_total: string
  compra_vinculada: number | null
  compra_codigo: string | null
  compra_factura: string | null
  creado_en: string
}

export interface RegistroKilometrajeItem {
  id: number
  vehiculo: number
  vehiculo_codigo: string
  vehiculo_nombre: string
  fecha: string
  kilometraje: number
  origen: "ruta" | "manual"
  origen_label: string
  observaciones: string
  registrado_por_nombre: string
  creado_en: string
}

export interface MantenimientoResumenResponse {
  vehiculos: VehiculoMantenimientoResumen[]
  alertas: PlanMantenimientoItem[]
  planes: PlanMantenimientoItem[]
  ordenes: OrdenMantenimientoItem[]
  kilometrajes: RegistroKilometrajeItem[]
  proveedores: Array<{ id: number; nombre: string }>
  compras: Array<{
    id: number
    codigo: string
    numero_factura: string
    proveedor_nombre: string
    total: string
    fecha: string
  }>
}

export interface ReporteCostosMantenimientoResponse {
  filtros: {
    mes: string | null
    fecha_desde: string | null
    fecha_hasta: string | null
  }
  totales: {
    total_ordenes: number
    total_mano_obra: string
    total_repuestos: string
    total_costo: string
  }
  vehiculos: Array<{
    vehiculo_id: number
    vehiculo_codigo: string
    vehiculo_nombre: string
    kilometraje_actual: number
    ordenes_count: number
    costo_mano_obra: string
    costo_repuestos: string
    costo_total: string
    km_recorridos: number
    costo_por_km: string
  }>
}

export function fetchMantenimientoResumen() {
  return api<MantenimientoResumenResponse>("/distribucion/mantenimiento/resumen/")
}

export function registrarKilometrajeFlota(payload: {
  vehiculo: number
  kilometraje: number
  origen: "ruta" | "manual"
  fecha?: string
  observaciones?: string
}) {
  return api<RegistroKilometrajeItem>("/distribucion/mantenimiento/kilometraje/", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function crearPlanMantenimiento(payload: {
  vehiculo: number
  nombre_servicio: string
  cada_km?: number | null
  cada_dias?: number | null
  ultimo_km?: number
  ultima_fecha?: string
  alerta_km_previo?: number
  alerta_dias_previo?: number
}) {
  return api<PlanMantenimientoItem>("/distribucion/mantenimiento/planes/", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function eliminarPlanMantenimiento(planId: number) {
  return api<void>(`/distribucion/mantenimiento/planes/${planId}/`, {
    method: "DELETE",
  })
}

export function fetchAlertasMantenimiento() {
  return api<{ count: number; items: PlanMantenimientoItem[] }>("/distribucion/mantenimiento/alertas/")
}

export function crearOrdenMantenimiento(payload: {
  vehiculo: number
  tipo: "preventivo" | "correctivo"
  plan_preventivo?: number | null
  descripcion: string
  taller_proveedor?: number | null
  compra_vinculada?: number | null
  fecha_ingreso?: string
  kilometraje_ingreso?: number
  costo_mano_obra?: string
  costo_repuestos?: string
  estado?: "abierta" | "en_proceso" | "completada" | "cancelada"
}) {
  return api<OrdenMantenimientoItem>("/distribucion/mantenimiento/ordenes/", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function actualizarOrdenMantenimiento(
  ordenId: number,
  payload: Partial<{
    estado: "abierta" | "en_proceso" | "completada" | "cancelada"
    fecha_salida: string | null
    costo_mano_obra: string
    costo_repuestos: string
    descripcion: string
    taller_proveedor: number | null
    compra_vinculada: number | null
  }>
) {
  return api<OrdenMantenimientoItem>(`/distribucion/mantenimiento/ordenes/${ordenId}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  })
}

export function fetchReporteCostosMantenimiento(params: {
  mes?: string
  fecha_desde?: string
  fecha_hasta?: string
  vehiculo_id?: number
}) {
  const sp = new URLSearchParams()
  if (params.mes) sp.set("mes", params.mes)
  if (params.fecha_desde) sp.set("fecha_desde", params.fecha_desde)
  if (params.fecha_hasta) sp.set("fecha_hasta", params.fecha_hasta)
  if (params.vehiculo_id) sp.set("vehiculo_id", String(params.vehiculo_id))
  const qs = sp.toString()
  return api<ReporteCostosMantenimientoResponse>(
    `/distribucion/mantenimiento/reporte-costos/${qs ? `?${qs}` : ""}`
  )
}

export interface CuentaContablePresupuestoOpt {
  id: number
  codigo: string
  nombre: string
  tipo: string
  naturaleza: string
}

export interface PresupuestoLineaItem {
  id: number
  cuenta_contable: number
  cuenta_codigo: string
  cuenta_nombre: string
  cuenta_tipo: string
  mes: number
  monto_presupuestado: string
  notas: string
}

export interface PresupuestoAnualItem {
  id: number
  anio: number
  nombre: string
  version: number
  estado: "borrador" | "aprobado" | "cerrado"
  estado_label: string
  notas: string
  version_origen: number | null
  creado_por_nombre: string
  aprobado_por_nombre: string
  aprobado_en: string | null
  creado_en: string
  actualizado_en: string
  lineas?: PresupuestoLineaItem[]
}

export interface PresupuestosListResponse {
  presupuestos: PresupuestoAnualItem[]
  cuentas_contables: CuentaContablePresupuestoOpt[]
}

export interface ComparativoMesItem {
  mes: number
  mes_nombre: string
  presupuestado: string
  real: string
  variacion_monto: string
  variacion_porcentaje: string
}

export interface ComparativoCuentaItem {
  cuenta_id: number
  cuenta_codigo: string
  cuenta_nombre: string
  tipo: string
  naturaleza: string
  presupuestado: string
  real: string
  variacion_monto: string
  variacion_porcentaje: string
  semaforo: "verde" | "amarillo" | "rojo"
  meses: ComparativoMesItem[]
}

export interface PresupuestoComparativoResponse {
  presupuesto: {
    id: number
    anio: number
    nombre: string
    version: number
    estado: string
  }
  filtros: {
    mes_desde: number
    mes_hasta: number
    tipo_cuenta: string | null
  }
  totales: {
    presupuestado: string
    real: string
    variacion_monto: string
    variacion_porcentaje: string
    ejecucion_porcentaje: string
  }
  por_mes: ComparativoMesItem[]
  por_cuenta: ComparativoCuentaItem[]
}

export interface FlujoCajaProyectadoResponse {
  anio: number
  mes: number
  mes_nombre: string
  presupuesto: {
    id: number
    anio: number
    nombre: string
    version: number
    estado: string
  } | null
  totales: {
    entradas_cxc_total: string
    salidas_cxp_programadas_total: string
    gastos_presupuestados_total: string
    flujo_neto_proyectado: string
  }
  cxc_detalle: Array<{
    factura_id: number
    codigo: string
    cliente_nombre: string
    fecha: string
    fecha_vencimiento: string
    saldo_pendiente: string
  }>
  cxp_detalle: Array<{
    programacion_id: number
    codigo: string
    fecha_programada: string
    estado: string
    estado_label: string
    forma_pago: string
    monto_total: string
    nota: string
  }>
  gastos_detalle: Array<{
    cuenta_id: number
    cuenta_codigo: string
    cuenta_nombre: string
    tipo: string
    monto_presupuestado: string
  }>
}

export function fetchPresupuestos(anio?: number) {
  const qs = anio ? `?anio=${anio}` : ""
  return api<PresupuestosListResponse>(`/presupuestos/${qs}`)
}

export function fetchPresupuestoDetalle(id: number) {
  return api<PresupuestoAnualItem>(`/presupuestos/${id}/`)
}

export function crearPresupuesto(payload: { anio: number; nombre: string; notas?: string }) {
  return api<PresupuestoAnualItem>("/presupuestos/", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function actualizarPresupuesto(
  id: number,
  payload: Partial<{ nombre: string; notas: string; estado: "borrador" | "aprobado" | "cerrado" }>
) {
  return api<PresupuestoAnualItem>(`/presupuestos/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  })
}

export function guardarLineasPresupuesto(
  id: number,
  lineas: Array<{ cuenta_contable: number; mes: number; monto_presupuestado: string; notas?: string }>
) {
  return api<PresupuestoAnualItem>(`/presupuestos/${id}/lineas/`, {
    method: "POST",
    body: JSON.stringify({ lineas }),
  })
}

export function clonarPresupuestoVersion(id: number, nombre?: string) {
  return api<PresupuestoAnualItem>(`/presupuestos/${id}/clonar/`, {
    method: "POST",
    body: JSON.stringify(nombre ? { nombre } : {}),
  })
}

export function fetchComparativoPresupuesto(
  id: number,
  params?: { mes_desde?: number; mes_hasta?: number; tipo_cuenta?: string }
) {
  const sp = new URLSearchParams()
  if (params?.mes_desde) sp.set("mes_desde", String(params.mes_desde))
  if (params?.mes_hasta) sp.set("mes_hasta", String(params.mes_hasta))
  if (params?.tipo_cuenta) sp.set("tipo_cuenta", params.tipo_cuenta)
  const qs = sp.toString()
  return api<PresupuestoComparativoResponse>(`/presupuestos/${id}/comparativo/${qs ? `?${qs}` : ""}`)
}

export function fetchFlujoCajaProyectado(params: { anio: number; mes: number; presupuesto_id?: number }) {
  const sp = new URLSearchParams({ anio: String(params.anio), mes: String(params.mes) })
  if (params.presupuesto_id) sp.set("presupuesto_id", String(params.presupuesto_id))
  return api<FlujoCajaProyectadoResponse>(`/presupuestos/flujo-proyectado/?${sp.toString()}`)
}

// --- Módulo 18: Rentabilidad y Costos de Operación ---

export type RentabilidadFiltrosParams = {
  desde?: string
  hasta?: string
  mes?: string
  zona?: string
  bodega?: string
  vendedor?: string
  ruta?: string
  punto?: string
}

export type RentabilidadKpis = {
  facturas_count: number
  ventas_netas: string
  costo_ventas: string
  descuentos_cedidos: string
  descuentos_precio_especial: string
  margen_bruto: string
  margen_bruto_porcentaje: string
  gastos_directos_ruta: string
  margen_operativo: string
  margen_operativo_porcentaje: string
  costo_mermas: string
  porcentaje_utilidad_perdida_merma: string
  utilidad_bruta_post_mermas: string
}

export type RentabilidadProductoRow = {
  producto_id: number
  codigo: string
  nombre: string
  categoria: string
  unidad: string
  unidades_vendidas: string
  ventas_netas: string
  costo_ventas: string
  descuentos_cedidos: string
  margen_bruto: string
  margen_porcentaje: string
  lineas_count: number
}

export type RentabilidadClienteRow = {
  cliente_id: number
  codigo: string
  nombre: string
  zona: string
  ruta: string
  categoria_precio: number
  facturas_count: number
  venta_lista: string
  descuento_precio_especial: string
  descuento_manual: string
  descuentos_cedidos: string
  ventas_netas: string
  costo_ventas: string
  margen_bruto: string
  margen_porcentaje: string
}

export type RentabilidadRutaRow = {
  ruta_codigo: string
  ruta_nombre: string
  vendedor_id: number | null
  vendedor_nombre: string
  facturas_count: number
  unidades_vendidas: string
  ventas_netas: string
  costo_ventas: string
  descuentos_cedidos: string
  margen_bruto: string
  margen_bruto_porcentaje: string
  gastos_directos: string
  gastos_count: number
  margen_operativo: string
  margen_operativo_porcentaje: string
}

export type RentabilidadPuntoVentaRow = {
  punto_id: number
  codigo: string
  nombre: string
  turnos_caja_count: number
  facturas_count: number
  unidades_vendidas: string
  ventas_netas: string
  costo_ventas: string
  descuentos_cedidos: string
  margen_bruto: string
  margen_porcentaje: string
}

export type RentabilidadMermaProductoRow = {
  producto_id: number
  codigo: string
  nombre: string
  unidad: string
  cantidad_merma: string
  costo_merma: string
  margen_bruto_producto: string
  pct_utilidad_producto_perdida: string
  pct_utilidad_total_perdida: string
  pct_del_total_merma: string
  movimientos_count: number
}

export type RentabilidadMermaBodegaRow = {
  ubicacion_id: number
  ubicacion_nombre: string
  ubicacion_tipo: string
  cantidad_merma: string
  costo_merma: string
  pct_utilidad_total_perdida: string
  pct_del_total_merma: string
  movimientos_count: number
}

export type RentabilidadMermaMovimiento = {
  fecha: string
  documento: string
  origen: string
  producto_codigo: string
  producto_nombre: string
  unidad: string
  ubicacion_nombre: string
  cantidad: string
  costo_total: string
  nota: string
}

export type RentabilidadImpactoMermas = {
  resumen: {
    utilidad_bruta_total: string
    costo_total_mermas: string
    cantidad_total_mermas: string
    porcentaje_utilidad_perdida: string
    utilidad_bruta_post_mermas: string
    movimientos_count: number
  }
  por_producto: RentabilidadMermaProductoRow[]
  por_bodega: RentabilidadMermaBodegaRow[]
  movimientos: RentabilidadMermaMovimiento[]
}

export type GastoDirectoRutaItem = {
  id: number
  fecha: string
  tipo: string
  tipo_label: string
  monto: string
  ruta_codigo: string
  vehiculo_id: number | null
  vehiculo_nombre: string
  vendedor_id: number | null
  vendedor_nombre: string
  carga_id: number | null
  comprobante_ref: string
  observaciones: string
}

export type RentabilidadCatalogos = {
  zonas: Array<{ codigo: string; nombre: string }>
  bodegas: Array<{ id: number; codigo: string; nombre: string; tipo: string }>
  vendedores: Array<{ id: number; nombre: string; username: string }>
  rutas: Array<{ id: number; codigo: string; nombre: string }>
  vehiculos: Array<{ id: number; codigo: string; nombre: string; ruta_predeterminada: string; vendedor_id: number | null }>
  cargas_recientes: Array<{ id: number; fecha: string; vehiculo_id: number; vehiculo_nombre: string; ruta_autorizada: string }>
}

export type RentabilidadResumenResponse = {
  filtros_aplicados: {
    desde: string
    hasta: string
    mes: string
    zona: string
    bodega: number | null
    vendedor: number | null
    ruta: string
    punto: number | null
  }
  kpis: RentabilidadKpis
  por_producto: RentabilidadProductoRow[]
  por_cliente: RentabilidadClienteRow[]
  por_ruta: RentabilidadRutaRow[]
  por_punto_venta: RentabilidadPuntoVentaRow[]
  impacto_mermas: RentabilidadImpactoMermas
  gastos_directos_detalle: GastoDirectoRutaItem[]
  catalogos: RentabilidadCatalogos
}

function buildRentabilidadQuery(params?: RentabilidadFiltrosParams): string {
  if (!params) return ""
  const sp = new URLSearchParams()
  if (params.desde) sp.set("desde", params.desde)
  if (params.hasta) sp.set("hasta", params.hasta)
  if (params.mes) sp.set("mes", params.mes)
  if (params.zona) sp.set("zona", params.zona)
  if (params.bodega) sp.set("bodega", params.bodega)
  if (params.vendedor) sp.set("vendedor", params.vendedor)
  if (params.ruta) sp.set("ruta", params.ruta)
  if (params.punto) sp.set("punto", params.punto)
  const qs = sp.toString()
  return qs ? `?${qs}` : ""
}

export function fetchRentabilidadResumen(params?: RentabilidadFiltrosParams) {
  return api<RentabilidadResumenResponse>(`/rentabilidad/resumen/${buildRentabilidadQuery(params)}`)
}

export function crearGastoDirectoRuta(payload: {
  carga?: number | null
  vehiculo?: number | null
  ruta_codigo?: string
  vendedor?: number | null
  fecha: string
  tipo: string
  monto: string
  comprobante_ref?: string
  observaciones?: string
}) {
  return api<GastoDirectoRutaItem>("/distribucion/gastos-ruta/", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function eliminarGastoDirectoRuta(id: number) {
  return api<void>(`/distribucion/gastos-ruta/${id}/`, {
    method: "DELETE",
  })
}

export type EmisorFiscalSAR = {
  id?: number
  nombre_emisor: string
  nombre_comercial: string
  propietario: string
  direccion: string
  telefono: string
  rtn: string
  correo: string
  actualizado_en?: string | null
}

export type AlertaRangoSAR = {
  codigo: string
  severidad: "critica" | "advertencia" | string
  mensaje: string
  punto_id?: number
  punto_nombre?: string
}

export type RangoFiscalSAR = {
  id: number
  punto_id: number
  punto_codigo: string
  punto_nombre: string
  tipo: string
  serie: string
  cai: string
  fecha_limite: string | null
  fecha_limite_emision: string | null
  desde: number
  hasta: number
  siguiente: number
  rango_desde: string
  rango_hasta: string
  correlativo_actual: number
  correlativo_actual_formateado: string
  activo: boolean
  facturas_restantes: number
  alerta_vencido: boolean
  alerta_pocas_facturas: boolean
  alerta_agotado: boolean
  alertas: AlertaRangoSAR[]
}

export type PuntoVentaFiscalSAR = {
  id: number
  code: string
  name: string
  rango: RangoFiscalSAR | null
}

export type ConfiguracionFiscalSARResponse = {
  emisor: EmisorFiscalSAR
  puntos: PuntoVentaFiscalSAR[]
  rangos: RangoFiscalSAR[]
  alertas: AlertaRangoSAR[]
}

export type GuardarRangoSARPayload = {
  tipo?: string
  cai: string
  rango_desde: string
  rango_hasta: string
  correlativo_actual: string | number
  fecha_limite_emision: string
}

export type GuardarRangoSARResponse = {
  punto_id: number
  punto_codigo: string
  punto_nombre: string
  rango: RangoFiscalSAR | null
}

export const DEFAULT_EMISOR_FISCAL_SAR: EmisorFiscalSAR = {
  nombre_emisor: "DEPOSITO OLANCHITO",
  nombre_comercial: "POLLO REY",
  propietario: "PROP. ELICEO CASTRO Y FAMILIA",
  direccion: "BO. EL CENTRO, CALLE PRINCIPAL, LOCAL DE ESQUINA, 1 CUADRA AL NORTE DE LA COTOL, OLANCHITO, YORO",
  telefono: "2446-2493",
  rtn: "07051954000776",
  correo: "tamar_1963@yahoo.es",
}

export function fetchConfiguracionFiscalSAR() {
  return api<ConfiguracionFiscalSARResponse>("/api/facturacion/configuracion-fiscal/")
}

export function updateEmisorFiscalSAR(payload: Partial<EmisorFiscalSAR>) {
  return api<ConfiguracionFiscalSARResponse>("/api/facturacion/configuracion-fiscal/", {
    method: "PATCH",
    body: JSON.stringify(payload),
  })
}

export function fetchPuntoRangoSAR(puntoId: number) {
  return api<GuardarRangoSARResponse>(`/api/facturacion/configuracion-fiscal/puntos/${puntoId}/`)
}

export function savePuntoRangoSAR(puntoId: number, payload: GuardarRangoSARPayload) {
  return api<GuardarRangoSARResponse>(`/api/facturacion/configuracion-fiscal/puntos/${puntoId}/`, {
    method: "PUT",
    body: JSON.stringify(payload),
  })
}

export type ResolucionCodigoBarra =
  | {
      encontrado: false
      codigo: string
      tipo_match?: undefined
      producto?: undefined
      tipo_empaque?: undefined
      factor_conversion?: undefined
      peso_detectado?: undefined
      regla_nombre?: undefined
    }
  | {
      encontrado: true
      tipo_match: "exacto" | "peso_variable"
      codigo: string
      producto: Producto
      tipo_empaque: TipoEmpaque
      factor_conversion: string
      peso_detectado: string | null
      regla_nombre?: string
    }

export async function resolverCodigoBarra(codigo: string): Promise<ResolucionCodigoBarra> {
  const cleaned = codigo.trim()
  if (!cleaned) {
    return { encontrado: false, codigo: "" }
  }
  const params = new URLSearchParams({ codigo: cleaned })
  return api<ResolucionCodigoBarra>(`/api/productos/resolver-codigo/?${params.toString()}`)
}

export function crearCodigoBarraProducto(
  productoId: number,
  payload: {
    codigo: string
    tipo_empaque: TipoEmpaque
    factor_conversion: string
    es_principal?: boolean
    activo?: boolean
  },
) {
  return api<ProductoCodigoBarra>(`/api/productos/${productoId}/codigos-barra/`, {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function actualizarCodigoBarraProducto(
  productoId: number,
  codigoId: number,
  payload: Partial<{
    codigo: string
    tipo_empaque: TipoEmpaque
    factor_conversion: string
    es_principal: boolean
    activo: boolean
  }>,
) {
  return api<ProductoCodigoBarra>(`/api/productos/${productoId}/codigos-barra/${codigoId}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  })
}

export function eliminarCodigoBarraProducto(productoId: number, codigoId: number) {
  return api<void>(`/api/productos/${productoId}/codigos-barra/${codigoId}/`, {
    method: "DELETE",
  })
}

export function crearReglaPesoProducto(
  productoId: number,
  payload: {
    nombre: string
    prefijo: string
    longitud_total: number | null
    peso_inicio: number
    peso_longitud: number
    peso_decimales: number
    activo?: boolean
  },
) {
  return api<ReglaCodigoPesoVariable>(`/api/productos/${productoId}/reglas-peso/`, {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function eliminarReglaPesoProducto(productoId: number, reglaId: number) {
  return api<void>(`/api/productos/${productoId}/reglas-peso/${reglaId}/`, {
    method: "DELETE",
  })
}

export type CuentaBancariaPayload = {
  nombre: string
  banco: string
  numero_cuenta: string
  moneda?: string
  cuenta_contable_id?: number | null
  activa?: boolean
}

export function fetchCuentasBancarias(params?: { todas?: boolean }) {
  const qs = params?.todas ? "?todas=true" : ""
  return api<CuentasBancariasListResponse>(`/api/cuentas-bancarias/${qs}`)
}

export function crearCuentaBancaria(payload: CuentaBancariaPayload) {
  return api<CuentaBancaria>("/api/cuentas-bancarias/", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function actualizarCuentaBancaria(id: number, payload: Partial<CuentaBancariaPayload>) {
  return api<CuentaBancaria>(`/api/cuentas-bancarias/${id}/`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  })
}

export function eliminarCuentaBancaria(id: number) {
  return api<{ action: "deleted" | "deactivated"; detail: string; cuenta?: CuentaBancaria }>(
    `/api/cuentas-bancarias/${id}/`,
    {
      method: "DELETE",
    },
  )
}

export function fetchEstadoCuentaCliente(
  clienteId: number,
  params?: {
    desde?: string
    hasta?: string
    solo_pendientes?: boolean
    vencidas?: boolean
  },
) {
  const sp = new URLSearchParams()
  if (params?.desde) sp.set("desde", params.desde)
  if (params?.hasta) sp.set("hasta", params.hasta)
  if (params?.solo_pendientes) sp.set("solo_pendientes", "true")
  if (params?.vencidas) sp.set("vencidas", "true")
  const qs = sp.toString()
  return api<EstadoCuentaClienteResponse>(`/api/clientes/${clienteId}/estado-cuenta/${qs ? `?${qs}` : ""}`)
}
