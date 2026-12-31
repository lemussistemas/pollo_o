import { useCallback, useEffect, useState } from "react"
import { Link, Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ClientesMap } from "../components/ClientesMap.tsx"
import { EstadoCuentaClienteModal } from "../components/EstadoCuentaClienteModal.tsx"
import { GerenciaClientesPanel } from "../components/GerenciaClientesPanel.tsx"
import { GerenciaClientesRankingPanel } from "../components/GerenciaClientesRankingPanel.tsx"
import {
  BitacoraGananciasBrutas,
  formatLempiras,
  type SnapshotInicioDia,
} from "../components/GerenciaResumenEjecutivo.tsx"

type UsuarioEnLinea = {
  id: number
  username: string
  nombre: string
  rol_code: string
  rol_nombre: string
  last_seen_at: string
  estado_operativo: string
}

type CajaVivo = {
  punto_id: number
  punto_nombre: string
  conectado: boolean
  estado: "ABIERTA" | "CERRADA" | string
  abierta_desde: string | null
  turno_id: number | null
  usuario_nombre: string
}

type BodegaUsuario = {
  id: number
  username: string
  nombre: string
  conectado: boolean
  last_seen_at: string | null
}

type BodegaVivo = {
  conectado: boolean
  estado: "ABIERTA" | "CERRADA" | string
  jornada: {
    id: number
    fecha: string
    estado: string
    abierta_por: string
    abierta_en: string
    cerrada_por: string
    cerrada_en: string | null
  } | null
  usuarios: BodegaUsuario[]
}

type VendedorVivo = {
  id: number
  username: string
  nombre: string
  conectado: boolean
  ultima_sincronizacion: string | null
  vehiculo: string
  carga_id: number | null
  estado_ruta: string
}

type FlotaViva = {
  id: number
  codigo: string
  nombre: string
  vendedor: string
  estado_codigo: string
  estado_etiqueta: string
  estado_color: string
  ruta_autorizada: string
}

type ResumenEjecutivoHoy = {
  fecha: string
  caja_inicial: string
  caja_ingresos_efectivo: string
  caja_egresos_efectivo: string
  caja_transferencias_cheques?: string
  caja_final: string
  ventas_contado: string
  ventas_credito: string
  ventas_totales: string
  facturas_hoy_count?: number
  inventario_inicial_unidades: string
  inventario_inicial_valor: string
  inventario_actual_unidades: string
  inventario_actual_valor: string
  mermas_unidades: string
  mermas_valor: string
}

type NovedadDetalle = Record<string, string | number | boolean | null | undefined>

type NovedadItem = {
  id: string
  categoria: "operacion" | "control_dia" | "inventario" | "clientes_cobros" | string
  prioridad: "critica" | "advertencia" | "info" | string
  titulo: string
  accion_label: string
  accion_ruta: string
  detalles: NovedadDetalle[]
}

type ResumenAyer = {
  fecha: string
  fecha_label: string
  resumen_linea: string
  ventas_totales: string
  ventas_contado: string
  ventas_credito: string
  facturas_count: number
  tuvo_cierre_automatico: boolean
  cajas_auto_cerradas: { turno_id: number; punto: string }[]
  camiones_auto_cerrados: { carga_id: number; vehiculo: string }[]
  bodega_dejada_abierta: boolean
  diferencias_arqueo_caja: { turno_id: number; punto: string; usuario: string; diferencia: string }[]
  diferencias_liquidacion_ruta: {
    liquidacion_id: number
    carga_id: number
    vehiculo: string
    usuario: string
    diferencia_monetaria: string
    tiene_diferencia_fisica: boolean
    detalle_diferencia_fisica: string
  }[]
  facturas_anuladas: {
    numero: string
    cliente: string
    usuario: string
    motivo: string
    monto: string
  }[]
  anulaciones_total: string
  mermas_unidades: string
  mermas_valor: string
  accion_label: string
  accion_ruta: string
}

type NovedadesGerencia = {
  fecha: string
  fecha_ayer: string
  total_pendientes: number
  criticas: number
  advertencias: number
  items: NovedadItem[]
  resumen_ayer: ResumenAyer | null
}

type OperacionVivoPayload = {
  timestamp: string
  inicio_dia?: SnapshotInicioDia | null
  resumen_ejecutivo_hoy?: ResumenEjecutivoHoy | null
  ganancia_bruta_acumulada?: string
  novedades_gerencia?: NovedadesGerencia | null
  flota?: FlotaViva[]
  usuarios_en_linea: UsuarioEnLinea[]
  cajas: CajaVivo[]
  bodega: BodegaVivo
  vendedores: VendedorVivo[]
}

type AuditEvent = {
  id: number
  usuario_id: number | null
  usuario_nombre: string
  usuario_username: string
  rol: string
  modulo: string
  accion: string
  detalle: string
  referencia: string
  monto: string | null
  origen: "WEB" | "ANDROID" | string
  creado_en: string
}

type AuditPayload = {
  results: AuditEvent[]
  latest_id: number
}

type GerenciaTab = "resumen" | "rentabilidad" | "clientes" | "bitacora"
type ClientesSubView = "mensual" | "ranking" | "mapa"
type CardKey = "ventas" | "caja" | "inventario" | "ganancia"

const MODULOS = [
  "",
  "AUTH",
  "FACTURACION",
  "CAJA",
  "CXC",
  "COMPRAS",
  "CXP",
  "BODEGA",
  "DISTRIBUCION",
  "PRODUCTOS",
  "CONTABILIDAD",
]

function formatTime(iso: string | null): string {
  if (!iso) return "—"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleTimeString("es-HN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })
}

function formatDateTime(iso: string | null): string {
  if (!iso) return "—"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString("es-HN", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  })
}

function formatUnidades(val: string | number | null | undefined): string {
  const num = Number(val ?? 0)
  return (Number.isFinite(num) ? num : 0).toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  })
}

function Dot({ online }: { online: boolean }) {
  return (
    <span
      title={online ? "En línea" : "Desconectado"}
      style={{
        display: "inline-block",
        width: 9,
        height: 9,
        borderRadius: "999px",
        background: online ? "#16a34a" : "#94a3b8",
        flexShrink: 0,
      }}
    />
  )
}

function StatusBadge({
  label,
  tone,
}: {
  label: string
  tone: "green" | "gray" | "amber" | "blue" | "red"
}) {
  const styles: Record<typeof tone, { bg: string; color: string; border: string }> = {
    green: { bg: "var(--alert-success-bg)", color: "var(--alert-success-amount)", border: "var(--alert-success-border)" },
    gray: { bg: "var(--badge-neutral-bg)", color: "var(--badge-neutral-text)", border: "var(--badge-neutral-border)" },
    amber: { bg: "var(--alert-warning-bg)", color: "var(--alert-warning-text)", border: "var(--alert-warning-border)" },
    blue: { bg: "var(--alert-info-bg)", color: "var(--alert-info-text)", border: "var(--alert-info-border)" },
    red: { bg: "var(--alert-danger-bg)", color: "var(--alert-danger-text)", border: "var(--alert-danger-border)" },
  }
  const s = styles[tone]
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        padding: "0.15rem 0.55rem",
        borderRadius: "999px",
        fontSize: "0.78rem",
        fontWeight: 600,
        background: s.bg,
        color: s.color,
        border: `1px solid ${s.border}`,
        whiteSpace: "nowrap",
      }}
    >
      {label}
    </span>
  )
}

function routeTone(estado: string): "green" | "amber" | "blue" | "gray" {
  if (estado === "Liquidado correctamente") return "green"
  if (estado === "Pendiente de liquidar") return "amber"
  if (estado === "En ruta") return "blue"
  return "gray"
}

function novedadVisual(prioridad: string) {
  if (prioridad === "critica") {
    return {
      bg: "var(--alert-danger-bg)",
      border: "var(--alert-danger-border)",
      accent: "#dc2626",
      text: "var(--alert-danger-text)",
      tone: "red" as const,
      label: "Urgente",
    }
  }
  if (prioridad === "advertencia") {
    return {
      bg: "var(--alert-warning-bg)",
      border: "var(--alert-warning-border)",
      accent: "#d97706",
      text: "var(--alert-warning-text)",
      tone: "amber" as const,
      label: "Atención",
    }
  }
  return {
    bg: "var(--alert-info-bg)",
    border: "var(--alert-info-border)",
    accent: "#2563eb",
    text: "var(--alert-info-text)",
    tone: "blue" as const,
    label: "Seguimiento",
  }
}

export function LiveOperationsPage() {
  const { user } = useAuth()
  const isGerencia = user?.role?.code === "admin" || user?.role?.code === "gerencia" || user?.role?.code === "chequeo"

  const [activeTab, setActiveTab] = useState<GerenciaTab>("resumen")
  const [clientesSubView, setClientesSubView] = useState<ClientesSubView>("mensual")

  const [operacion, setOperacion] = useState<OperacionVivoPayload | null>(null)
  const [eventos, setEventos] = useState<AuditEvent[]>([])
  const [modulo, setModulo] = useState("")
  const [usuarioFiltro, setUsuarioFiltro] = useState("")
  const [initialLoading, setInitialLoading] = useState(true)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [error, setError] = useState("")
  const [lastUpdated, setLastUpdated] = useState<string>("")

  // Estados colapsados por defecto
  const [expandedCards, setExpandedCards] = useState<Record<CardKey, boolean>>({
    ventas: false,
    caja: false,
    inventario: false,
    ganancia: false,
  })
  const [expandedNovedades, setExpandedNovedades] = useState<Record<string, boolean>>({})
  const [ayerExpanded, setAyerExpanded] = useState(false)
  const [estadoOperativoOpen, setEstadoOperativoOpen] = useState(false)

  // Modal Estado de Cuenta directo desde Novedades
  const [estadoCuentaTarget, setEstadoCuentaTarget] = useState<{ id: number; nombre: string } | null>(null)

  const fetchOperacion = useCallback(async () => {
    if (!isGerencia) return
    const opRes = await api<OperacionVivoPayload>("/api/gerencia/operacion-vivo/")
    setOperacion(opRes)
  }, [isGerencia])

  const fetchAuditoria = useCallback(async () => {
    if (!isGerencia) return
    const params = new URLSearchParams()
    if (modulo) params.set("modulo", modulo)
    if (usuarioFiltro.trim()) params.set("usuario", usuarioFiltro.trim())
    const qs = params.toString()
    const audRes = await api<AuditPayload>(`/api/auditoria/en-vivo/${qs ? `?${qs}` : ""}`)
    setEventos(audRes.results || [])
  }, [isGerencia, modulo, usuarioFiltro])

  const fetchAll = useCallback(
    async (silent = false) => {
      if (!isGerencia) return
      if (!silent) setIsRefreshing(true)
      setError("")
      try {
        await Promise.all([fetchOperacion(), fetchAuditoria()])
        setLastUpdated(new Date().toISOString())
      } catch (e: unknown) {
        setError(e instanceof ApiError ? e.message : "No se pudo cargar el Panel de Gerencia.")
      } finally {
        setInitialLoading(false)
        setIsRefreshing(false)
      }
    },
    [isGerencia, fetchOperacion, fetchAuditoria],
  )

  useEffect(() => {
    void fetchAll(false)
  }, [fetchAll])

  useEffect(() => {
    if (!isGerencia) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void fetchAll(true)
      }
    }, 12000)

    const onVisChange = () => {
      if (document.visibilityState === "visible") {
        void fetchAll(true)
      }
    }
    document.addEventListener("visibilitychange", onVisChange)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", onVisChange)
    }
  }, [isGerencia, fetchAll])

  if (!isGerencia) {
    return <Navigate to="/" replace />
  }

  const toggleCard = (key: CardKey) => {
    setExpandedCards((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  const toggleNovedad = (id: string) => {
    setExpandedNovedades((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  const resHoy = operacion?.resumen_ejecutivo_hoy
  const inicioDia = operacion?.inicio_dia
  const novedades = operacion?.novedades_gerencia
  const novedadItems = novedades?.items ?? []
  const resumenAyer = novedades?.resumen_ayer ?? null

  const onlineList = operacion?.usuarios_en_linea ?? []
  const cajasAbiertas = (operacion?.cajas ?? []).filter((c) => c.estado === "ABIERTA").length
  const cajasTotal = (operacion?.cajas ?? []).length
  const flota = operacion?.flota ?? []

  const renderNovedadDetalles = (item: NovedadItem) => {
    if (item.id === "stock_bajo") {
      return (
        <div className="table-scroll" style={{ marginTop: "0.55rem" }}>
          <table className="table-compact" style={{ fontSize: "0.82rem" }}>
            <thead>
              <tr>
                <th>Producto</th>
                <th>Ubicación</th>
                <th style={{ textAlign: "right" }}>Existencia</th>
                <th style={{ textAlign: "right" }}>Mínimo</th>
              </tr>
            </thead>
            <tbody>
              {item.detalles.map((d, idx) => (
                <tr key={`${d.producto_id ?? idx}-${idx}`}>
                  <td>
                    <strong>{String(d.producto_nombre ?? "")}</strong>{" "}
                    <span className="perm-help" style={{ margin: 0 }}>
                      {String(d.producto_codigo ?? "")}
                    </span>
                  </td>
                  <td>{String(d.ubicacion ?? "—")}</td>
                  <td style={{ textAlign: "right", color: "var(--alert-danger-text)", fontWeight: 700 }}>
                    {formatUnidades(d.existencia_actual as string)}
                  </td>
                  <td style={{ textAlign: "right" }}>{formatUnidades(d.stock_minimo as string)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
    }

    if (item.id === "proximos_vencer") {
      return (
        <div className="table-scroll" style={{ marginTop: "0.55rem" }}>
          <table className="table-compact" style={{ fontSize: "0.82rem" }}>
            <thead>
              <tr>
                <th>Producto</th>
                <th>Lote</th>
                <th>Ubicación</th>
                <th>Vencimiento</th>
                <th style={{ textAlign: "right" }}>Cant.</th>
              </tr>
            </thead>
            <tbody>
              {item.detalles.map((d, idx) => {
                const dias = Number(d.dias_restantes ?? 0)
                const venceLabel =
                  dias < 0 ? `Vencido (${Math.abs(dias)}d)` : dias === 0 ? "Vence hoy" : `En ${dias}d`
                return (
                  <tr key={`${d.producto_id ?? idx}-${idx}`}>
                    <td>
                      <strong>{String(d.producto_nombre ?? "")}</strong>
                    </td>
                    <td>{String(d.lote ?? "Sin lote")}</td>
                    <td>{String(d.ubicacion ?? "—")}</td>
                    <td>
                      {String(d.fecha_vencimiento ?? "—")}{" "}
                      <span className="perm-help" style={{ margin: 0 }}>
                        ({venceLabel})
                      </span>
                    </td>
                    <td style={{ textAlign: "right" }}>{formatUnidades(d.cantidad as string)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )
    }

    if (item.id === "pagos_vencidos") {
      return (
        <div className="table-scroll" style={{ marginTop: "0.55rem" }}>
          <table className="table-compact" style={{ fontSize: "0.82rem" }}>
            <thead>
              <tr>
                <th>Cliente</th>
                <th style={{ textAlign: "right" }}>Facturas</th>
                <th style={{ textAlign: "right" }}>Mora máx.</th>
                <th style={{ textAlign: "right" }}>Saldo vencido</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {item.detalles.map((d, idx) => {
                const cid = Number(d.cliente_id)
                const cnombre = String(d.cliente_nombre ?? "")
                return (
                  <tr key={`${cid || idx}`}>
                    <td>
                      <strong>{cnombre}</strong>{" "}
                      <span className="perm-help" style={{ margin: 0 }}>
                        {String(d.cliente_codigo ?? "")}
                      </span>
                    </td>
                    <td style={{ textAlign: "right" }}>{String(d.facturas_vencidas ?? 0)}</td>
                    <td style={{ textAlign: "right" }}>{String(d.dias_mora_max ?? 0)} d</td>
                    <td style={{ textAlign: "right", fontWeight: 700, color: "var(--alert-danger-text)" }}>
                      {formatLempiras(d.saldo_vencido as string)}
                    </td>
                    <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                      {cid > 0 ? (
                        <button
                          type="button"
                          className="button button-quiet"
                          style={{ fontSize: "0.76rem", padding: "0.2rem 0.55rem" }}
                          onClick={() => setEstadoCuentaTarget({ id: cid, nombre: cnombre })}
                        >
                          Estado de cuenta
                        </button>
                      ) : null}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )
    }

    if (item.id === "clientes_inactividad_cat1") {
      return (
        <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.1rem", fontSize: "0.83rem", display: "grid", gap: "0.25rem" }}>
          {item.detalles.map((d, idx) => (
            <li key={`${d.cliente_id ?? idx}`}>
              <strong>{String(d.cliente_nombre ?? "")}</strong> ({String(d.cliente_codigo ?? "")}) —{" "}
              <span className="perm-help" style={{ margin: 0 }}>
                {String(d.detalle ?? "Regresó a Cat 1")}
              </span>
            </li>
          ))}
        </ul>
      )
    }

    if (item.id === "clientes_cerca_limite_credito") {
      return (
        <div className="table-scroll" style={{ marginTop: "0.55rem" }}>
          <table className="table-compact" style={{ fontSize: "0.82rem" }}>
            <thead>
              <tr>
                <th>Cliente</th>
                <th style={{ textAlign: "right" }}>Saldo</th>
                <th style={{ textAlign: "right" }}>Límite</th>
                <th style={{ textAlign: "right" }}>Uso</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {item.detalles.map((d, idx) => {
                const cid = Number(d.cliente_id)
                const cnombre = String(d.cliente_nombre ?? "")
                return (
                  <tr key={`${cid || idx}`}>
                    <td>
                      <strong>{cnombre}</strong>
                    </td>
                    <td style={{ textAlign: "right" }}>{formatLempiras(d.saldo_actual as string)}</td>
                    <td style={{ textAlign: "right" }}>{formatLempiras(d.limite_credito as string)}</td>
                    <td style={{ textAlign: "right", fontWeight: 700 }}>{String(d.porcentaje_uso ?? "0")}%</td>
                    <td style={{ textAlign: "right" }}>
                      {cid > 0 ? (
                        <button
                          type="button"
                          className="button button-quiet"
                          style={{ fontSize: "0.76rem", padding: "0.2rem 0.55rem" }}
                          onClick={() => setEstadoCuentaTarget({ id: cid, nombre: cnombre })}
                        >
                          Estado de cuenta
                        </button>
                      ) : null}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )
    }

    if (item.id === "facturas_anuladas_hoy") {
      return (
        <div className="table-scroll" style={{ marginTop: "0.55rem" }}>
          <table className="table-compact" style={{ fontSize: "0.82rem" }}>
            <thead>
              <tr>
                <th>Factura</th>
                <th>Cliente</th>
                <th>Usuario</th>
                <th>Motivo</th>
                <th style={{ textAlign: "right" }}>Monto</th>
              </tr>
            </thead>
            <tbody>
              {item.detalles.map((d, idx) => (
                <tr key={`${d.numero ?? idx}-${idx}`}>
                  <td><strong>{String(d.numero ?? "—")}</strong></td>
                  <td>{String(d.cliente ?? "—")}</td>
                  <td>{String(d.usuario ?? "—")}</td>
                  <td>{String(d.motivo ?? "—")}</td>
                  <td style={{ textAlign: "right" }}>{formatLempiras(d.monto as string)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
    }

    if (item.id === "diferencia_arqueo_liquidacion") {
      return (
        <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.1rem", fontSize: "0.83rem", display: "grid", gap: "0.25rem" }}>
          {item.detalles.map((d, idx) => (
            <li key={idx}>
              <strong>{String(d.tipo ?? "")}</strong> · {String(d.referencia ?? "")} ({String(d.usuario ?? "")}):{" "}
              {String(d.detalle ?? "")}
            </li>
          ))}
        </ul>
      )
    }

    if (item.id === "cai_alerta") {
      return (
        <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.1rem", fontSize: "0.83rem", display: "grid", gap: "0.25rem" }}>
          {item.detalles.map((d, idx) => (
            <li key={idx}>{String(d.mensaje ?? "")}</li>
          ))}
        </ul>
      )
    }

    return (
      <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.1rem", fontSize: "0.83rem", display: "grid", gap: "0.25rem" }}>
        {item.detalles.map((d, idx) => (
          <li key={idx}>
            <strong>{String(d.titulo ?? d.modulo ?? "Detalle")}</strong>
            {d.usuario ? ` · ${String(d.usuario)}` : ""}: {String(d.detalle ?? "")}
          </li>
        ))}
      </ul>
    )
  }

  return (
    <div className="page">
      <header className="page-head" style={{ marginBottom: "0.75rem" }}>
        <div>
          <p className="eyebrow">Panel Principal de Gerencia</p>
          <h1>Centro de Control Operativo</h1>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
          <Link to="/cierre-dia" className="button button-quiet">
            Cierre del Día
          </Link>
          <Link to="/reportes" className="button button-quiet">
            Reportes
          </Link>
          <Link to="/rentabilidad" className="button button-quiet">
            Rentabilidad y Costos
          </Link>
          {lastUpdated ? (
            <span className="perm-help" style={{ margin: 0 }}>
              {formatTime(lastUpdated)}
            </span>
          ) : null}
          <button
            type="button"
            className="button"
            disabled={isRefreshing || initialLoading}
            onClick={() => void fetchAll(false)}
          >
            {isRefreshing ? "Actualizando…" : "Actualizar"}
          </button>
        </div>
      </header>

      {/* 4 PESTAÑAS SUPERIORES LIMPIAS */}
      <nav className="account-tabs" aria-label="Secciones del Panel de Gerencia" style={{ marginBottom: "1rem" }}>
        <button
          type="button"
          className={activeTab === "resumen" ? "active" : ""}
          onClick={() => setActiveTab("resumen")}
        >
          Resumen
          {novedades && novedades.total_pendientes > 0 ? (
            <span
              style={{
                marginLeft: "0.4rem",
                padding: "0.08rem 0.45rem",
                borderRadius: "999px",
                fontSize: "0.72rem",
                background: novedades.criticas > 0 ? "#dc2626" : "#d97706",
                color: "#ffffff",
              }}
            >
              {novedades.total_pendientes}
            </span>
          ) : null}
        </button>
        <button
          type="button"
          className={activeTab === "rentabilidad" ? "active" : ""}
          onClick={() => setActiveTab("rentabilidad")}
        >
          Rentabilidad
        </button>
        <button
          type="button"
          className={activeTab === "clientes" ? "active" : ""}
          onClick={() => setActiveTab("clientes")}
        >
          Clientes
        </button>
        <button
          type="button"
          className={activeTab === "bitacora" ? "active" : ""}
          onClick={() => setActiveTab("bitacora")}
        >
          Bitácora
        </button>
      </nav>

      {error ? <p className="error-banner">{error}</p> : null}

      {/* PESTAÑA 1: RESUMEN */}
      {activeTab === "resumen" ? (
        <div className="stack" style={{ gap: "1rem" }}>
          {/* 4 TARJETAS EJECUTIVAS DESPLEGABLES */}
          <section
            aria-label="Indicadores ejecutivos de hoy"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(225px, 1fr))",
              gap: "0.85rem",
            }}
          >
            {/* 1. Ventas de Hoy */}
            <div
              className="panel"
              style={{
                padding: "0.95rem 1.05rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.5rem",
                cursor: "pointer",
              }}
              onClick={() => toggleCard("ventas")}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <span style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text-muted)" }}>
                  Ventas de Hoy
                </span>
                <button
                  type="button"
                  aria-expanded={expandedCards.ventas}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggleCard("ventas")
                  }}
                  style={{
                    background: "transparent",
                    border: "none",
                    padding: 0,
                    color: "var(--text-accent-blue)",
                    fontSize: "0.78rem",
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  {expandedCards.ventas ? "Ocultar detalle ▴" : "Ver detalle ▾"}
                </button>
              </div>
              <div style={{ fontSize: "1.65rem", fontWeight: 800, color: "var(--text-primary)", lineHeight: 1.15 }}>
                {formatLempiras(resHoy?.ventas_totales ?? 0)}
              </div>
              {expandedCards.ventas ? (
                <div
                  style={{
                    marginTop: "0.35rem",
                    paddingTop: "0.5rem",
                    borderTop: "1px solid var(--border-subtle)",
                    fontSize: "0.82rem",
                    display: "grid",
                    gap: "0.25rem",
                    color: "var(--text-secondary)",
                  }}
                  onClick={(e) => e.stopPropagation()}
                >
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Contado:</span>
                    <strong>{formatLempiras(resHoy?.ventas_contado ?? 0)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Crédito:</span>
                    <strong>{formatLempiras(resHoy?.ventas_credito ?? 0)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Facturas emitidas:</span>
                    <strong>{resHoy?.facturas_hoy_count ?? 0}</strong>
                  </div>
                </div>
              ) : null}
            </div>

            {/* 2. Caja del Día */}
            <div
              className="panel"
              style={{
                padding: "0.95rem 1.05rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.5rem",
                cursor: "pointer",
              }}
              onClick={() => toggleCard("caja")}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <span style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text-muted)" }}>
                  Caja del Día
                </span>
                <button
                  type="button"
                  aria-expanded={expandedCards.caja}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggleCard("caja")
                  }}
                  style={{
                    background: "transparent",
                    border: "none",
                    padding: 0,
                    color: "var(--text-accent-blue)",
                    fontSize: "0.78rem",
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  {expandedCards.caja ? "Ocultar detalle ▴" : "Ver detalle ▾"}
                </button>
              </div>
              <div style={{ fontSize: "1.65rem", fontWeight: 800, color: "var(--text-primary)", lineHeight: 1.15 }}>
                {formatLempiras(resHoy?.caja_final ?? 0)}
              </div>
              {expandedCards.caja ? (
                <div
                  style={{
                    marginTop: "0.35rem",
                    paddingTop: "0.5rem",
                    borderTop: "1px solid var(--border-subtle)",
                    fontSize: "0.82rem",
                    display: "grid",
                    gap: "0.25rem",
                    color: "var(--text-secondary)",
                  }}
                  onClick={(e) => e.stopPropagation()}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                    <span>Inicial → Final:</span>
                    <strong>
                      {formatLempiras(resHoy?.caja_inicial ?? 0)} → {formatLempiras(resHoy?.caja_final ?? 0)}
                    </strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Ingresos en efectivo:</span>
                    <strong>{formatLempiras(resHoy?.caja_ingresos_efectivo ?? 0)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Egresos:</span>
                    <strong>{formatLempiras(resHoy?.caja_egresos_efectivo ?? 0)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Transferencias / cheques:</span>
                    <strong>{formatLempiras(resHoy?.caja_transferencias_cheques ?? 0)}</strong>
                  </div>
                </div>
              ) : null}
            </div>

            {/* 3. Inventario */}
            <div
              className="panel"
              style={{
                padding: "0.95rem 1.05rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.5rem",
                cursor: "pointer",
              }}
              onClick={() => toggleCard("inventario")}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <span style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text-muted)" }}>
                  Inventario
                </span>
                <button
                  type="button"
                  aria-expanded={expandedCards.inventario}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggleCard("inventario")
                  }}
                  style={{
                    background: "transparent",
                    border: "none",
                    padding: 0,
                    color: "var(--text-accent-blue)",
                    fontSize: "0.78rem",
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  {expandedCards.inventario ? "Ocultar detalle ▴" : "Ver detalle ▾"}
                </button>
              </div>
              <div style={{ fontSize: "1.65rem", fontWeight: 800, color: "var(--text-primary)", lineHeight: 1.15 }}>
                {formatLempiras(resHoy?.inventario_actual_valor ?? 0)}
              </div>
              {expandedCards.inventario ? (
                <div
                  style={{
                    marginTop: "0.35rem",
                    paddingTop: "0.5rem",
                    borderTop: "1px solid var(--border-subtle)",
                    fontSize: "0.82rem",
                    display: "grid",
                    gap: "0.25rem",
                    color: "var(--text-secondary)",
                  }}
                  onClick={(e) => e.stopPropagation()}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                    <span>Inicial → Actual (L):</span>
                    <strong>
                      {formatLempiras(resHoy?.inventario_inicial_valor ?? 0)} →{" "}
                      {formatLempiras(resHoy?.inventario_actual_valor ?? 0)}
                    </strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                    <span>Unidades (Ini → Act):</span>
                    <strong>
                      {formatUnidades(resHoy?.inventario_inicial_unidades ?? 0)} u →{" "}
                      {formatUnidades(resHoy?.inventario_actual_unidades ?? 0)} u
                    </strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>SKUs con existencia:</span>
                    <strong>{inicioDia?.total_productos_skus ?? 0}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Costo total inicial:</span>
                    <strong>{formatLempiras(inicioDia?.costo_total_inventario ?? resHoy?.inventario_inicial_valor ?? 0)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Venta esperada:</span>
                    <strong>{formatLempiras(inicioDia?.valor_venta_esperado ?? 0)}</strong>
                  </div>
                </div>
              ) : null}
            </div>

            {/* 4. Ganancia y Mermas */}
            <div
              className="panel"
              style={{
                padding: "0.95rem 1.05rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.5rem",
                cursor: "pointer",
              }}
              onClick={() => toggleCard("ganancia")}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <span style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text-muted)" }}>
                  Ganancia y Mermas
                </span>
                <button
                  type="button"
                  aria-expanded={expandedCards.ganancia}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggleCard("ganancia")
                  }}
                  style={{
                    background: "transparent",
                    border: "none",
                    padding: 0,
                    color: "var(--text-accent-blue)",
                    fontSize: "0.78rem",
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  {expandedCards.ganancia ? "Ocultar detalle ▴" : "Ver detalle ▾"}
                </button>
              </div>
              <div
                style={{
                  fontSize: "1.65rem",
                  fontWeight: 800,
                  color: "var(--alert-success-amount)",
                  lineHeight: 1.15,
                }}
              >
                {formatLempiras(operacion?.ganancia_bruta_acumulada ?? 0)}
              </div>
              {expandedCards.ganancia ? (
                <div
                  style={{
                    marginTop: "0.35rem",
                    paddingTop: "0.5rem",
                    borderTop: "1px solid var(--border-subtle)",
                    fontSize: "0.82rem",
                    display: "grid",
                    gap: "0.25rem",
                    color: "var(--text-secondary)",
                  }}
                  onClick={(e) => e.stopPropagation()}
                >
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Ganancia bruta hoy:</span>
                    <strong style={{ color: "var(--alert-success-amount)" }}>
                      {formatLempiras(operacion?.ganancia_bruta_acumulada ?? 0)}
                    </strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Ganancia esperada (sin desc.):</span>
                    <strong>{formatLempiras(inicioDia?.ganancia_esperada_sin_descuento ?? 0)}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between" }}>
                    <span>Mermas del día:</span>
                    <strong style={{ color: Number(resHoy?.mermas_valor ?? 0) > 0 ? "var(--alert-danger-text)" : undefined }}>
                      {formatUnidades(resHoy?.mermas_unidades ?? 0)} u ({formatLempiras(resHoy?.mermas_valor ?? 0)})
                    </strong>
                  </div>
                </div>
              ) : null}
            </div>
          </section>

          {/* PANEL UNIFICADO: NOVEDADES */}
          <section className="panel stack" style={{ gap: "0.65rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
              <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Novedades</h2>
              {novedadItems.length === 0 ? (
                <StatusBadge label="Al día" tone="green" />
              ) : (
                <StatusBadge
                  label={
                    (novedades?.criticas ?? 0) > 0
                      ? `${novedades?.criticas} urgente(s) · ${novedadItems.length} total`
                      : `${novedadItems.length} pendiente(s)`
                  }
                  tone={(novedades?.criticas ?? 0) > 0 ? "red" : "amber"}
                />
              )}
            </div>

            {novedadItems.length === 0 ? (
              <div
                style={{
                  padding: "0.7rem 0.95rem",
                  borderRadius: 8,
                  background: "var(--alert-success-bg)",
                  border: "1px solid var(--alert-success-border)",
                  color: "var(--alert-success-text)",
                  fontSize: "0.9rem",
                  fontWeight: 600,
                }}
              >
                Todo al día — sin novedades pendientes
              </div>
            ) : null}

            <div className="stack" style={{ gap: "0.45rem" }}>
              {novedadItems.map((item) => {
                const vis = novedadVisual(item.prioridad)
                const hasDetails = item.detalles && item.detalles.length > 0
                const isOpen = Boolean(expandedNovedades[item.id])

                return (
                  <div
                    key={item.id}
                    style={{
                      borderRadius: 8,
                      background: vis.bg,
                      border: `1px solid ${vis.border}`,
                      borderLeft: `4px solid ${vis.accent}`,
                      padding: "0.55rem 0.8rem",
                    }}
                  >
                    <div
                      onClick={() => {
                        if (hasDetails) toggleNovedad(item.id)
                      }}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "0.75rem",
                        flexWrap: "wrap",
                        cursor: hasDetails ? "pointer" : "default",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flex: 1, minWidth: 220 }}>
                        <StatusBadge label={vis.label} tone={vis.tone} />
                        <span style={{ fontSize: "0.9rem", fontWeight: 600, color: vis.text }}>
                          {item.titulo}
                        </span>
                        {hasDetails ? (
                          <span style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>
                            {isOpen ? "▴" : "▾"}
                          </span>
                        ) : null}
                      </div>

                      <div onClick={(e) => e.stopPropagation()} style={{ flexShrink: 0 }}>
                        {item.accion_ruta === "tab:clientes" ? (
                          <button
                            type="button"
                            className="button button-quiet"
                            style={{ fontSize: "0.8rem", padding: "0.28rem 0.65rem" }}
                            onClick={() => setActiveTab("clientes")}
                          >
                            {item.accion_label} →
                          </button>
                        ) : (
                          <Link
                            to={item.accion_ruta}
                            className={item.prioridad === "critica" ? "button" : "button button-quiet"}
                            style={{ fontSize: "0.8rem", padding: "0.28rem 0.65rem" }}
                          >
                            {item.accion_label} →
                          </Link>
                        )}
                      </div>
                    </div>

                    {hasDetails && isOpen ? renderNovedadDetalles(item) : null}
                  </div>
                )
              })}

              {/* RESUMEN DE AYER (solo si hubo algo relevante en la jornada anterior) */}
              {resumenAyer ? (
                <div
                  style={{
                    borderRadius: 8,
                    background: "var(--alert-info-bg)",
                    border: "1px solid var(--alert-info-border)",
                    borderLeft: "4px solid #2563eb",
                    padding: "0.55rem 0.8rem",
                  }}
                >
                  <div
                    onClick={() => setAyerExpanded((v) => !v)}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.75rem",
                      flexWrap: "wrap",
                      cursor: "pointer",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", flex: 1, minWidth: 220 }}>
                      <StatusBadge label="Ayer" tone="blue" />
                      <span style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--alert-info-text)" }}>
                        {resumenAyer.resumen_linea}
                      </span>
                      <span style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>
                        {ayerExpanded ? "▴" : "▾"}
                      </span>
                    </div>
                    <div onClick={(e) => e.stopPropagation()} style={{ flexShrink: 0 }}>
                      <Link
                        to={resumenAyer.accion_ruta}
                        className="button button-quiet"
                        style={{ fontSize: "0.8rem", padding: "0.28rem 0.65rem" }}
                      >
                        {resumenAyer.accion_label} →
                      </Link>
                    </div>
                  </div>

                  {ayerExpanded ? (
                    <div
                      style={{
                        marginTop: "0.6rem",
                        paddingTop: "0.55rem",
                        borderTop: "1px solid var(--alert-info-border)",
                        fontSize: "0.84rem",
                        display: "grid",
                        gap: "0.45rem",
                      }}
                    >
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem" }}>
                        <span>
                          <strong>Ventas totales:</strong> {formatLempiras(resumenAyer.ventas_totales)} (
                          {resumenAyer.facturas_count} fac.)
                        </span>
                        <span>
                          <strong>Contado:</strong> {formatLempiras(resumenAyer.ventas_contado)}
                        </span>
                        <span>
                          <strong>Crédito:</strong> {formatLempiras(resumenAyer.ventas_credito)}
                        </span>
                        {Number(resumenAyer.mermas_valor) > 0 || Number(resumenAyer.mermas_unidades) > 0 ? (
                          <span>
                            <strong>Mermas:</strong> {formatUnidades(resumenAyer.mermas_unidades)} u (
                            {formatLempiras(resumenAyer.mermas_valor)})
                          </span>
                        ) : null}
                      </div>

                      {resumenAyer.tuvo_cierre_automatico ? (
                        <div>
                          <strong>Cierre automático ejecutado:</strong>{" "}
                          {[
                            resumenAyer.cajas_auto_cerradas.length > 0
                              ? `Cajas dejadas abiertas (${resumenAyer.cajas_auto_cerradas.map((c) => c.punto).join(", ")})`
                              : null,
                            resumenAyer.camiones_auto_cerrados.length > 0
                              ? `Camiones en ruta (${resumenAyer.camiones_auto_cerrados.map((c) => c.vehiculo).join(", ")})`
                              : null,
                            resumenAyer.bodega_dejada_abierta ? "Bodega dejada abierta" : null,
                          ]
                            .filter(Boolean)
                            .join(" · ") || "Cierre diario generado automáticamente."}
                        </div>
                      ) : null}

                      {resumenAyer.diferencias_arqueo_caja.length > 0 ? (
                        <div>
                          <strong>Diferencias en arqueos de caja:</strong>
                          <ul style={{ margin: "0.2rem 0 0", paddingLeft: "1.1rem" }}>
                            {resumenAyer.diferencias_arqueo_caja.map((d) => (
                              <li key={d.turno_id}>
                                {d.punto} ({d.usuario}): {formatLempiras(d.diferencia)}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {resumenAyer.diferencias_liquidacion_ruta.length > 0 ? (
                        <div>
                          <strong>Diferencias en liquidaciones de ruta:</strong>
                          <ul style={{ margin: "0.2rem 0 0", paddingLeft: "1.1rem" }}>
                            {resumenAyer.diferencias_liquidacion_ruta.map((d) => (
                              <li key={d.liquidacion_id}>
                                {d.vehiculo} ({d.usuario}): {formatLempiras(d.diferencia_monetaria)}
                                {d.tiene_diferencia_fisica && d.detalle_diferencia_fisica
                                  ? ` · ${d.detalle_diferencia_fisica}`
                                  : ""}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {resumenAyer.facturas_anuladas.length > 0 ? (
                        <div>
                          <strong>Facturas anuladas ayer ({resumenAyer.facturas_anuladas.length} · {formatLempiras(resumenAyer.anulaciones_total)}):</strong>
                          <ul style={{ margin: "0.2rem 0 0", paddingLeft: "1.1rem" }}>
                            {resumenAyer.facturas_anuladas.map((f, idx) => (
                              <li key={`${f.numero}-${idx}`}>
                                {f.numero} · {f.cliente} · {f.usuario} · {f.motivo} ({formatLempiras(f.monto)})
                              </li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </section>

          {/* ACORDEÓN COLAPSABLE DE ESTADO OPERATIVO */}
          <section className="panel" style={{ padding: "0.75rem 1rem" }}>
            <button
              type="button"
              aria-expanded={estadoOperativoOpen}
              onClick={() => setEstadoOperativoOpen((v) => !v)}
              style={{
                width: "100%",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "0.75rem",
                flexWrap: "wrap",
                background: "transparent",
                border: "none",
                padding: 0,
                cursor: "pointer",
                textAlign: "left",
                color: "var(--text-primary)",
              }}
            >
              <span style={{ fontWeight: 700, fontSize: "0.95rem" }}>
                {estadoOperativoOpen
                  ? "Ocultar estado de Bodega, Cajas y Flota ▴"
                  : "Ver estado de Bodega, Cajas y Flota ▾"}
              </span>
              <span style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", alignItems: "center" }}>
                <StatusBadge
                  label={operacion?.bodega?.estado === "ABIERTA" ? "Bodega Abierta" : "Bodega Cerrada"}
                  tone={operacion?.bodega?.estado === "ABIERTA" ? "green" : "amber"}
                />
                <StatusBadge
                  label={`Cajas ${cajasAbiertas}/${cajasTotal}`}
                  tone={cajasAbiertas > 0 ? "green" : "amber"}
                />
                <StatusBadge
                  label={`Flota ${flota.length || (operacion?.vendedores ?? []).length}`}
                  tone="blue"
                />
                <StatusBadge
                  label={`${onlineList.length} en línea`}
                  tone={onlineList.length > 0 ? "green" : "gray"}
                />
              </span>
            </button>

            {estadoOperativoOpen ? (
              <div
                style={{
                  marginTop: "0.9rem",
                  paddingTop: "0.9rem",
                  borderTop: "1px solid var(--border-subtle)",
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(270px, 1fr))",
                  gap: "1rem",
                }}
              >
                {/* Bodega */}
                <div className="stack" style={{ gap: "0.55rem" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem" }}>
                      <Dot online={Boolean(operacion?.bodega?.conectado)} />
                      <h3 style={{ margin: 0, fontSize: "0.96rem" }}>Bodega Principal</h3>
                    </span>
                    <StatusBadge
                      label={operacion?.bodega?.estado === "ABIERTA" ? "Abierta" : "Cerrada"}
                      tone={operacion?.bodega?.estado === "ABIERTA" ? "green" : "amber"}
                    />
                  </div>
                  {operacion?.bodega?.jornada ? (
                    <p className="perm-help" style={{ margin: 0, fontSize: "0.82rem" }}>
                      Jornada {operacion.bodega.jornada.fecha} · {operacion.bodega.jornada.abierta_por || "Bodega"} (
                      {formatTime(operacion.bodega.jornada.abierta_en)})
                    </p>
                  ) : (
                    <p className="perm-help" style={{ margin: 0, fontSize: "0.82rem", color: "var(--alert-warning-text)" }}>
                      Sin jornada abierta hoy.
                    </p>
                  )}
                  <div className="stack" style={{ gap: "0.3rem" }}>
                    {(operacion?.bodega?.usuarios ?? []).map((bu) => (
                      <div key={bu.id} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.84rem" }}>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                          <Dot online={bu.conectado} />
                          <span>{bu.nombre}</span>
                        </span>
                        <span className="perm-help" style={{ margin: 0 }}>
                          {bu.last_seen_at ? formatTime(bu.last_seen_at) : "Sin conexión"}
                        </span>
                      </div>
                    ))}
                  </div>
                  <div>
                    <Link to="/bodega" className="button button-quiet" style={{ fontSize: "0.8rem" }}>
                      Ir a Bodega →
                    </Link>
                  </div>
                </div>

                {/* Cajas */}
                <div className="stack" style={{ gap: "0.55rem" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <h3 style={{ margin: 0, fontSize: "0.96rem" }}>
                      Cajas ({cajasAbiertas}/{cajasTotal})
                    </h3>
                    <StatusBadge
                      label={cajasAbiertas > 0 ? `${cajasAbiertas} activa(s)` : "Cerradas"}
                      tone={cajasAbiertas > 0 ? "green" : "amber"}
                    />
                  </div>
                  {(operacion?.cajas ?? []).length === 0 ? (
                    <p className="perm-help" style={{ margin: 0 }}>Sin puntos de venta configurados.</p>
                  ) : (
                    <div className="stack" style={{ gap: "0.4rem" }}>
                      {(operacion?.cajas ?? []).map((c) => (
                        <div
                          key={c.punto_id}
                          style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}
                        >
                          <div>
                            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.86rem" }}>
                              <Dot online={c.conectado} />
                              <strong>{c.punto_nombre}</strong>
                            </span>
                            {c.estado === "ABIERTA" && c.abierta_desde ? (
                              <p className="perm-help" style={{ margin: "0.05rem 0 0", fontSize: "0.75rem" }}>
                                {c.usuario_nombre || "Cajero"} · {formatTime(c.abierta_desde)}
                              </p>
                            ) : null}
                          </div>
                          <StatusBadge
                            label={c.estado === "ABIERTA" ? "Abierta" : "Cerrada"}
                            tone={c.estado === "ABIERTA" ? "green" : "gray"}
                          />
                        </div>
                      ))}
                    </div>
                  )}
                  <div>
                    <Link to="/caja" className="button button-quiet" style={{ fontSize: "0.8rem" }}>
                      Ir a Caja y CxC →
                    </Link>
                  </div>
                </div>

                {/* Flota y Vendedores */}
                <div className="stack" style={{ gap: "0.55rem" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <h3 style={{ margin: 0, fontSize: "0.96rem" }}>Flota y Vendedores</h3>
                    <Link to="/despacho" className="button button-quiet" style={{ fontSize: "0.76rem", padding: "0.2rem 0.5rem" }}>
                      Despacho
                    </Link>
                  </div>
                  {flota.length > 0 ? (
                    <div className="stack" style={{ gap: "0.4rem" }}>
                      {flota.map((f) => {
                        const tone: "green" | "amber" | "blue" | "gray" =
                          f.estado_color === "green"
                            ? "green"
                            : f.estado_color === "blue"
                              ? "blue"
                              : f.estado_color === "amber" || f.estado_color === "purple"
                                ? "amber"
                                : "gray"
                        return (
                          <div key={f.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                            <div>
                              <strong style={{ fontSize: "0.86rem" }}>{f.nombre}</strong>
                              <div className="perm-help" style={{ margin: 0, fontSize: "0.75rem" }}>
                                {f.vendedor}
                              </div>
                            </div>
                            <StatusBadge label={f.estado_etiqueta} tone={tone} />
                          </div>
                        )
                      })}
                    </div>
                  ) : (
                    <div className="stack" style={{ gap: "0.4rem" }}>
                      {(operacion?.vendedores ?? []).map((v) => (
                        <div key={v.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                          <div>
                            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                              <Dot online={v.conectado} />
                              <strong>{v.nombre}</strong>
                            </span>
                            <p className="perm-help" style={{ margin: "0.05rem 0 0", fontSize: "0.75rem" }}>
                              {v.vehiculo ? `${v.vehiculo} · ` : ""}Sync: {v.ultima_sincronizacion ? formatTime(v.ultima_sincronizacion) : "—"}
                            </p>
                          </div>
                          <StatusBadge label={v.estado_ruta} tone={routeTone(v.estado_ruta)} />
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Usuarios en línea */}
                <div className="stack" style={{ gap: "0.55rem" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <h3 style={{ margin: 0, fontSize: "0.96rem" }}>Usuarios en línea ({onlineList.length})</h3>
                    <Dot online={onlineList.length > 0} />
                  </div>
                  {onlineList.length === 0 ? (
                    <p className="perm-help" style={{ margin: 0 }}>Sin actividad reciente (&lt; 3 min).</p>
                  ) : (
                    <div className="stack" style={{ gap: "0.35rem" }}>
                      {onlineList.map((u) => (
                        <div
                          key={u.id}
                          style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", fontSize: "0.84rem" }}
                        >
                          <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                            <Dot online />
                            <strong>{u.nombre}</strong>
                            <span className="perm-help" style={{ margin: 0 }}>({u.rol_nombre})</span>
                          </span>
                          <span className="perm-help" style={{ margin: 0 }}>{u.estado_operativo}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ) : null}
          </section>
        </div>
      ) : null}

      {/* PESTAÑA 2: RENTABILIDAD */}
      {activeTab === "rentabilidad" ? <BitacoraGananciasBrutas /> : null}

      {/* PESTAÑA 3: CLIENTES */}
      {activeTab === "clientes" ? (
        <div className="stack" style={{ gap: "0.85rem" }}>
          <div className="tabs-bar" style={{ marginBottom: 0 }}>
            <button
              type="button"
              className={clientesSubView === "mensual" ? "tab-btn active" : "tab-btn"}
              onClick={() => setClientesSubView("mensual")}
            >
              Panel Mensual
            </button>
            <button
              type="button"
              className={clientesSubView === "ranking" ? "tab-btn active" : "tab-btn"}
              onClick={() => setClientesSubView("ranking")}
            >
              Ranking de Clientes
            </button>
            <button
              type="button"
              className={clientesSubView === "mapa" ? "tab-btn active" : "tab-btn"}
              onClick={() => setClientesSubView("mapa")}
            >
              Mapa GPS
            </button>
          </div>

          {clientesSubView === "mensual" ? <GerenciaClientesPanel /> : null}
          {clientesSubView === "ranking" ? <GerenciaClientesRankingPanel /> : null}
          {clientesSubView === "mapa" ? <ClientesMap /> : null}
        </div>
      ) : null}

      {/* PESTAÑA 4: BITÁCORA */}
      {activeTab === "bitacora" ? (
        <section className="panel stack">
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "end",
              gap: "0.75rem",
              flexWrap: "wrap",
            }}
          >
            <div>
              <h2 style={{ margin: 0 }}>Bitácora en tiempo real</h2>
              <p className="perm-help" style={{ marginBottom: 0 }}>
                Últimos 50 eventos operativos registrados en Web y Android.
              </p>
            </div>
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <label style={{ margin: 0 }}>
                Módulo
                <select value={modulo} onChange={(e) => setModulo(e.target.value)}>
                  {MODULOS.map((m) => (
                    <option key={m || "all"} value={m}>
                      {m || "Todos los módulos"}
                    </option>
                  ))}
                </select>
              </label>
              <label style={{ margin: 0 }}>
                Usuario
                <input
                  type="text"
                  value={usuarioFiltro}
                  onChange={(e) => setUsuarioFiltro(e.target.value)}
                  placeholder="Buscar usuario…"
                  style={{ width: "100%" }}
                />
              </label>
            </div>
          </div>

          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Fecha / Hora</th>
                  <th>Usuario</th>
                  <th>Módulo</th>
                  <th>Acción</th>
                  <th>Referencia</th>
                  <th>Detalle</th>
                  <th>Monto</th>
                  <th>Origen</th>
                </tr>
              </thead>
              <tbody>
                {eventos.length === 0 ? (
                  <tr>
                    <td colSpan={8} style={{ textAlign: "center", opacity: 0.7 }}>
                      Sin eventos registrados para los filtros actuales.
                    </td>
                  </tr>
                ) : (
                  eventos.map((ev) => (
                    <tr key={ev.id}>
                      <td style={{ whiteSpace: "nowrap" }}>{formatDateTime(ev.creado_en)}</td>
                      <td>
                        <strong>{ev.usuario_nombre}</strong>
                        {ev.rol ? (
                          <div className="perm-help" style={{ margin: 0, fontSize: "0.75rem" }}>
                            {ev.rol}
                          </div>
                        ) : null}
                      </td>
                      <td>{ev.modulo}</td>
                      <td>{ev.accion}</td>
                      <td>{ev.referencia || "—"}</td>
                      <td>{ev.detalle || "—"}</td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        {ev.monto !== null ? `L ${Number(ev.monto).toFixed(2)}` : "—"}
                      </td>
                      <td>
                        <StatusBadge
                          label={ev.origen === "ANDROID" ? "Android" : "Web"}
                          tone={ev.origen === "ANDROID" ? "amber" : "blue"}
                        />
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <EstadoCuentaClienteModal
        open={Boolean(estadoCuentaTarget)}
        clienteId={estadoCuentaTarget?.id ?? null}
        clienteNombreFallback={estadoCuentaTarget?.nombre}
        onClose={() => setEstadoCuentaTarget(null)}
      />
    </div>
  )
}
