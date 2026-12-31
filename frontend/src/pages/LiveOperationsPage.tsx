import { useCallback, useEffect, useState } from "react"
import { Link, Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import {
  BitacoraGananciasBrutas,
  InicioDelDiaCards,
  type SnapshotInicioDia,
} from "../components/GerenciaResumenEjecutivo.tsx"
import { ClientesMap } from "../components/ClientesMap.tsx"
import { GerenciaClientesPanel } from "../components/GerenciaClientesPanel.tsx"
import { GerenciaClientesRankingPanel } from "../components/GerenciaClientesRankingPanel.tsx"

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

type AlertaOperativa = {
  id: string
  severidad: "critica" | "advertencia" | "info" | string
  titulo: string
  afecta: string
  accion_label: string
  accion_ruta: string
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

type AlertaStockMinimo = {
  id: number
  producto_id: number
  producto_nombre: string
  producto_codigo: string
  ubicacion_id: number
  ubicacion_nombre: string
  ubicacion_tipo: string
  existencia_actual: string
  stock_minimo: string
  origen: string
  referencia: string
  mensaje: string
  creado_en: string
}

type AlertaPrecioBajoMinimo = {
  id: number
  usuario_nombre: string
  modulo: string
  detalle: string
  referencia: string
  monto: string | null
  creado_en: string
}

type ResumenEjecutivoHoy = {
  fecha: string
  caja_inicial: string
  caja_ingresos_efectivo: string
  caja_egresos_efectivo: string
  caja_final: string
  ventas_contado: string
  ventas_credito: string
  ventas_totales: string
  inventario_inicial_unidades: string
  inventario_inicial_valor: string
  inventario_actual_unidades: string
  inventario_actual_valor: string
  mermas_unidades: string
  mermas_valor: string
}

type OperacionVivoPayload = {
  timestamp: string
  inicio_dia?: SnapshotInicioDia | null
  resumen_ejecutivo_hoy?: ResumenEjecutivoHoy | null
  ganancia_bruta_acumulada?: string
  alertas_operativas?: AlertaOperativa[]
  alertas_stock_minimo?: AlertaStockMinimo[]
  alertas_precio_bajo_minimo?: AlertaPrecioBajoMinimo[]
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
  tone: "green" | "gray" | "amber" | "blue"
}) {
  const styles: Record<typeof tone, { bg: string; color: string; border: string }> = {
    green: { bg: "var(--alert-success-bg)", color: "var(--alert-success-amount)", border: "var(--alert-success-border)" },
    gray: { bg: "var(--badge-neutral-bg)", color: "var(--badge-neutral-text)", border: "var(--badge-neutral-border)" },
    amber: { bg: "var(--alert-warning-bg)", color: "var(--alert-warning-text)", border: "var(--alert-warning-border)" },
    blue: { bg: "var(--alert-info-bg)", color: "var(--alert-info-text)", border: "var(--alert-info-border)" },
  }
  const s = styles[tone]
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        padding: "0.15rem 0.5rem",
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

export function LiveOperationsPage() {
  const { user } = useAuth()
  const isGerencia = user?.role?.code === "admin" || user?.role?.code === "gerencia" || user?.role?.code === "chequeo"

  const [operacion, setOperacion] = useState<OperacionVivoPayload | null>(null)
  const [eventos, setEventos] = useState<AuditEvent[]>([])
  const [modulo, setModulo] = useState("")
  const [usuarioFiltro, setUsuarioFiltro] = useState("")
  const [initialLoading, setInitialLoading] = useState(true)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [error, setError] = useState("")
  const [lastUpdated, setLastUpdated] = useState<string>("")

  const fetchAll = useCallback(async (silent = false) => {
    if (!isGerencia) return
    if (!silent) {
      setIsRefreshing(true)
    }
    setError("")
    try {
      const params = new URLSearchParams()
      if (modulo) params.set("modulo", modulo)
      if (usuarioFiltro.trim()) params.set("usuario", usuarioFiltro.trim())
      const qs = params.toString()
      const [opRes, audRes] = await Promise.all([
        api<OperacionVivoPayload>("/api/gerencia/operacion-vivo/"),
        api<AuditPayload>(`/api/auditoria/en-vivo/${qs ? `?${qs}` : ""}`),
      ])
      setOperacion(opRes)
      setEventos(audRes.results || [])
      setLastUpdated(new Date().toISOString())
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "No se pudo cargar la operación en vivo.")
    } finally {
      setInitialLoading(false)
      setIsRefreshing(false)
    }
  }, [isGerencia, modulo, usuarioFiltro])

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

  const onlineList = operacion?.usuarios_en_linea ?? []
  const alertas = operacion?.alertas_operativas ?? []
  const alertasStockMinimo = operacion?.alertas_stock_minimo ?? []
  const alertasPrecioBajoMinimo = operacion?.alertas_precio_bajo_minimo ?? []
  const criticas = alertas.filter((a) => a.severidad === "critica")
  const cajasAbiertas = (operacion?.cajas ?? []).filter((c) => c.estado === "ABIERTA").length
  const cajasTotal = (operacion?.cajas ?? []).length
  const flota = operacion?.flota ?? []

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Panel Principal de Gerencia · Monitoreo en tiempo real</p>
          <h1>Centro de Control Operativo</h1>
          <p className="lede">
            Estado en vivo de bodega, cajas, flota, vendedores y bloqueos que afectan la operación (actualización cada 12 segundos).
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
          <Link to="/cierre-dia" className="button button-quiet">
            Cierre del Día
          </Link>
          <Link to="/reportes" className="button button-quiet">
            Reportes
          </Link>
          {lastUpdated ? (
            <span className="perm-help" style={{ margin: 0 }}>
              {formatTime(lastUpdated)}
            </span>
          ) : null}
          <Link to="/rentabilidad" className="button button-quiet">
            Rentabilidad y Costos
          </Link>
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

      {error ? <p className="error-banner">{error}</p> : null}

      {/* Inicio del Día (KPIs ejecutivos) */}
      <InicioDelDiaCards inicioDia={operacion?.inicio_dia} />

      {/* Resumen compacto Caja + Inventario del día (Inicio -> Actual/Final) */}
      {operacion?.resumen_ejecutivo_hoy ? (
        <section className="panel stack" style={{ gap: "0.75rem", marginBottom: "1rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: "0.5rem" }}>
            <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Resumen del Día · Dinero e Inventario (Inicio → Actual / Cierre)</h2>
            <span className="perm-help" style={{ margin: 0 }}>
              Jornada {operacion.resumen_ejecutivo_hoy.fecha}
            </span>
          </div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "0.85rem",
            }}
          >
            <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", fontWeight: 600 }}>Caja del día (Inicial → Final)</div>
              <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text-primary)", marginTop: "0.25rem" }}>
                L {Number(operacion.resumen_ejecutivo_hoy.caja_inicial).toLocaleString("es-HN", { minimumFractionDigits: 2 })} →{" "}
                L {Number(operacion.resumen_ejecutivo_hoy.caja_final).toLocaleString("es-HN", { minimumFractionDigits: 2 })}
              </div>
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", marginTop: "0.25rem" }}>
                Ingresos ef.: L {Number(operacion.resumen_ejecutivo_hoy.caja_ingresos_efectivo).toLocaleString("es-HN", { minimumFractionDigits: 2 })} ·
                Egresos: L {Number(operacion.resumen_ejecutivo_hoy.caja_egresos_efectivo).toLocaleString("es-HN", { minimumFractionDigits: 2 })}
              </div>
            </div>

            <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", fontWeight: 600 }}>Inventario (Inicial → Actual)</div>
              <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--text-primary)", marginTop: "0.25rem" }}>
                L {Number(operacion.resumen_ejecutivo_hoy.inventario_inicial_valor).toLocaleString("es-HN", { minimumFractionDigits: 2 })} →{" "}
                L {Number(operacion.resumen_ejecutivo_hoy.inventario_actual_valor).toLocaleString("es-HN", { minimumFractionDigits: 2 })}
              </div>
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", marginTop: "0.25rem" }}>
                {Number(operacion.resumen_ejecutivo_hoy.inventario_inicial_unidades).toLocaleString("es-HN", { maximumFractionDigits: 2 })} u →{" "}
                {Number(operacion.resumen_ejecutivo_hoy.inventario_actual_unidades).toLocaleString("es-HN", { maximumFractionDigits: 2 })} u
              </div>
            </div>

            <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", fontWeight: 600 }}>Ventas del día (Contado + Crédito)</div>
              <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text-accent-blue)", marginTop: "0.25rem" }}>
                L {Number(operacion.resumen_ejecutivo_hoy.ventas_totales).toLocaleString("es-HN", { minimumFractionDigits: 2 })}
              </div>
              <div style={{ fontSize: "0.8rem", color: "var(--text-muted)", marginTop: "0.25rem" }}>
                Contado: L {Number(operacion.resumen_ejecutivo_hoy.ventas_contado).toLocaleString("es-HN", { minimumFractionDigits: 2 })} ·
                Crédito: L {Number(operacion.resumen_ejecutivo_hoy.ventas_credito).toLocaleString("es-HN", { minimumFractionDigits: 2 })}
              </div>
            </div>

            <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--alert-danger-border)", background: "var(--alert-danger-bg)" }}>
              <div style={{ fontSize: "0.8rem", color: "var(--alert-danger-text)", fontWeight: 600 }}>Mermas y Ganancia Bruta Hoy</div>
              <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--alert-success-amount)", marginTop: "0.25rem" }}>
                Ganancia: L {Number(operacion.ganancia_bruta_acumulada || 0).toLocaleString("es-HN", { minimumFractionDigits: 2 })}
              </div>
              <div style={{ fontSize: "0.8rem", color: "var(--alert-danger-text)", marginTop: "0.25rem" }}>
                Mermas: {Number(operacion.resumen_ejecutivo_hoy.mermas_unidades).toLocaleString("es-HN", { maximumFractionDigits: 2 })} u (L{" "}
                {Number(operacion.resumen_ejecutivo_hoy.mermas_valor).toLocaleString("es-HN", { minimumFractionDigits: 2 })})
              </div>
            </div>
          </div>
        </section>
      ) : null}

      {/* CENTRO DE ALERTAS Y BLOQUEOS OPERATIVOS */}
      <section className="panel stack" style={{ gap: "0.75rem", marginBottom: "1rem" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
          <div>
            <h2 style={{ margin: 0, fontSize: "1.05rem" }}>
              Estado operativo y avisos de acción ({alertas.length})
            </h2>
            <p className="perm-help" style={{ margin: "0.15rem 0 0" }}>
              Detecta de inmediato qué área está cerrada o pendiente y qué procesos están bloqueados.
            </p>
          </div>
          {alertas.length === 0 ? (
            <StatusBadge label="Operación al día · Sin bloqueos" tone="green" />
          ) : (
            <StatusBadge
              label={criticas.length > 0 ? `${criticas.length} bloqueo(s) crítico(s)` : `${alertas.length} pendiente(s)`}
              tone="amber"
            />
          )}
        </div>

        {alertas.length === 0 ? (
          <div
            style={{
              padding: "0.75rem 1rem",
              borderRadius: 8,
              background: "var(--alert-success-bg)",
              border: "1px solid var(--alert-success-border)",
              color: "var(--alert-success-text)",
              fontSize: "0.9rem",
            }}
          >
            Todas las áreas operativas están habilitadas: Bodega y Cajas activas, sin retornos ni aprobaciones bloqueadas.
          </div>
        ) : (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 280px), 1fr))",
              gap: "0.75rem",
            }}
          >
            {alertas.map((al) => {
              const isCrit = al.severidad === "critica"
              const isWarn = al.severidad === "advertencia"
              const bg = isCrit ? "var(--alert-danger-bg)" : isWarn ? "var(--alert-warning-bg)" : "var(--alert-info-bg)"
              const border = isCrit ? "var(--alert-danger-border)" : isWarn ? "var(--alert-warning-border)" : "var(--alert-info-border)"
              const titleColor = isCrit ? "var(--alert-danger-text)" : isWarn ? "var(--alert-warning-text)" : "var(--alert-info-text)"
              const badgeBg = isCrit ? "var(--badge-danger-bg)" : isWarn ? "var(--badge-warning-bg)" : "var(--badge-info-bg)"
              const badgeText = isCrit ? "var(--badge-danger-text)" : isWarn ? "var(--badge-warning-text)" : "var(--badge-info-text)"
              return (
                <div
                  key={al.id}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    justifyContent: "space-between",
                    gap: "0.6rem",
                    padding: "0.8rem 0.9rem",
                    borderRadius: 8,
                    background: bg,
                    border: `1px solid ${border}`,
                  }}
                >
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", marginBottom: "0.25rem" }}>
                      <strong style={{ color: titleColor, fontSize: "0.95rem" }}>{al.titulo}</strong>
                      <span
                        className="badge-pill"
                        style={{
                          background: badgeBg,
                          color: badgeText,
                          border: `1px solid ${border}`,
                          fontSize: "0.7rem",
                        }}
                      >
                        {isCrit ? "BLOQUEA OPERACIÓN" : isWarn ? "ATENCIÓN" : "PENDIENTE"}
                      </span>
                    </div>
                    <p style={{ margin: 0, fontSize: "0.84rem", color: "var(--alert-danger-body)", lineHeight: 1.35 }}>
                      {al.afecta}
                    </p>
                  </div>
                  <div>
                    <Link
                      to={al.accion_ruta}
                      className={isCrit ? "button" : "button button-quiet"}
                      style={{ fontSize: "0.82rem", padding: "0.35rem 0.7rem" }}
                    >
                      {al.accion_label} →
                    </Link>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      {/* ALERTAS DE STOCK MÍNIMO Y PRECIOS BAJO MÍNIMO DE GANANCIA */}
      {(alertasStockMinimo.length > 0 || alertasPrecioBajoMinimo.length > 0) ? (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 300px), 1fr))",
            gap: "1rem",
            marginBottom: "1rem",
          }}
        >
          {alertasStockMinimo.length > 0 ? (
            <section className="panel stack" style={{ gap: "0.65rem", borderLeft: "4px solid #dc2626" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <h2 style={{ margin: 0, fontSize: "1rem" }}>Alertas de Stock Mínimo</h2>
                <span
                  className="badge-pill"
                  style={{
                    background: "var(--badge-danger-pill-bg)",
                    color: "var(--badge-danger-text)",
                    border: "1px solid var(--alert-danger-border)",
                    fontWeight: 700,
                  }}
                >
                  {alertasStockMinimo.length} crítico(s)
                </span>
              </div>
              <div style={{ display: "grid", gap: "0.45rem", maxHeight: 260, overflowY: "auto" }}>
                {alertasStockMinimo.map((al) => (
                  <div
                    key={al.id}
                    style={{
                      padding: "0.55rem 0.7rem",
                      borderRadius: 6,
                      background: "var(--alert-danger-bg)",
                      border: "1px solid var(--alert-danger-border)",
                      fontSize: "0.85rem",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.5rem",
                    }}
                  >
                    <div>
                      <strong>{al.producto_nombre}</strong>
                      <div className="perm-help" style={{ margin: "0.1rem 0 0" }}>
                        {al.ubicacion_nombre} · Ref: {al.referencia || "—"}
                      </div>
                    </div>
                    <div style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                      <strong style={{ color: "var(--alert-danger-text)" }}>{al.existencia_actual}</strong>
                      <div className="perm-help" style={{ margin: 0 }}>
                        Mín: {al.stock_minimo}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
              <div>
                <Link to="/bodega" className="button button-quiet" style={{ fontSize: "0.82rem" }}>
                  Gestionar en Bodega →
                </Link>
              </div>
            </section>
          ) : null}

          {alertasPrecioBajoMinimo.length > 0 ? (
            <section className="panel stack" style={{ gap: "0.65rem", borderLeft: "4px solid #d97706" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <h2 style={{ margin: 0, fontSize: "1rem" }}>Precios bajo Mínimo de Ganancia</h2>
                <span
                  className="badge-pill"
                  style={{
                    background: "var(--badge-warning-bg)",
                    color: "var(--badge-warning-text)",
                    border: "1px solid var(--alert-warning-border)",
                    fontWeight: 700,
                  }}
                >
                  {alertasPrecioBajoMinimo.length} auditoría(s)
                </span>
              </div>
              <div style={{ display: "grid", gap: "0.45rem", maxHeight: 260, overflowY: "auto" }}>
                {alertasPrecioBajoMinimo.map((al) => (
                  <div
                    key={al.id}
                    style={{
                      padding: "0.55rem 0.7rem",
                      borderRadius: 6,
                      background: "var(--alert-warning-bg)",
                      border: "1px solid var(--alert-warning-border)",
                      fontSize: "0.84rem",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                      <strong>{al.modulo} · {al.usuario_nombre}</strong>
                      <span className="perm-help" style={{ margin: 0 }}>{formatDateTime(al.creado_en)}</span>
                    </div>
                    <p style={{ margin: "0.2rem 0 0", color: "var(--alert-warning-body)" }}>{al.detalle}</p>
                  </div>
                ))}
              </div>
              <div>
                <Link to="/productos" className="button button-quiet" style={{ fontSize: "0.82rem" }}>
                  Revisar Productos y Precios →
                </Link>
              </div>
            </section>
          ) : null}
        </div>
      ) : null}

      {/* BLOQUES PRINCIPALES: BODEGA, CAJAS, FLOTA Y USUARIOS */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))",
          gap: "1rem",
          marginBottom: "1rem",
        }}
      >
        {/* Bodega */}
        <section className="panel stack" style={{ gap: "0.65rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem" }}>
              <Dot online={Boolean(operacion?.bodega?.conectado)} />
              <h2 style={{ margin: 0, fontSize: "1rem" }}>Bodega Principal</h2>
            </span>
            <StatusBadge
              label={operacion?.bodega?.estado === "ABIERTA" ? "Bodega Abierta" : "Bodega Cerrada"}
              tone={operacion?.bodega?.estado === "ABIERTA" ? "green" : "amber"}
            />
          </div>
          {operacion?.bodega?.jornada ? (
            <p className="perm-help" style={{ margin: 0, fontSize: "0.82rem" }}>
              Jornada {operacion.bodega.jornada.fecha} · {operacion.bodega.estado === "ABIERTA" ? "Abierta" : "Cerrada"} por{" "}
              {operacion.bodega.jornada.abierta_por || "Bodega"} ({formatTime(operacion.bodega.jornada.abierta_en)})
            </p>
          ) : (
            <p className="perm-help" style={{ margin: 0, fontSize: "0.82rem", color: "var(--alert-warning-text)" }}>
              Sin jornada abierta hoy: bloquea ingresos, despachos a camiones y retornos.
            </p>
          )}
          <div className="stack" style={{ gap: "0.35rem" }}>
            {(operacion?.bodega?.usuarios ?? []).map((bu) => (
              <div key={bu.id} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.85rem" }}>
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
          <div style={{ marginTop: "auto", paddingTop: "0.25rem" }}>
            <Link to="/bodega" className="button button-quiet" style={{ fontSize: "0.82rem" }}>
              Ir a Bodega →
            </Link>
          </div>
        </section>

        {/* Cajas */}
        <section className="panel stack" style={{ gap: "0.65rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0, fontSize: "1rem" }}>Cajas ({cajasAbiertas}/{cajasTotal} abiertas)</h2>
            <StatusBadge
              label={cajasAbiertas > 0 ? `${cajasAbiertas} activa(s)` : "Todas cerradas"}
              tone={cajasAbiertas > 0 ? "green" : "amber"}
            />
          </div>
          {(operacion?.cajas ?? []).length === 0 ? (
            <p className="perm-help" style={{ margin: 0 }}>Sin puntos de venta configurados.</p>
          ) : (
            <div className="stack" style={{ gap: "0.45rem" }}>
              {(operacion?.cajas ?? []).map((c) => (
                <div
                  key={c.punto_id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                  }}
                >
                  <div>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.88rem" }}>
                      <Dot online={c.conectado} />
                      <strong>{c.punto_nombre}</strong>
                    </span>
                    {c.estado === "ABIERTA" && c.abierta_desde ? (
                      <p className="perm-help" style={{ margin: "0.05rem 0 0", fontSize: "0.76rem" }}>
                        {c.usuario_nombre || "Cajero"} · desde {formatTime(c.abierta_desde)}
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
          <div style={{ marginTop: "auto", paddingTop: "0.25rem" }}>
            <Link to="/caja" className="button button-quiet" style={{ fontSize: "0.82rem" }}>
              Ir a Caja y CxC →
            </Link>
          </div>
        </section>

        {/* Flota y Vendedores */}
        <section className="panel stack" style={{ gap: "0.65rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0, fontSize: "1rem" }}>Flota y Vendedores en Ruta</h2>
            <Link to="/despacho" className="button button-quiet" style={{ fontSize: "0.78rem", padding: "0.2rem 0.5rem" }}>
              Despacho
            </Link>
          </div>
          {flota.length > 0 ? (
            <div className="stack" style={{ gap: "0.45rem" }}>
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
                  <div
                    key={f.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "0.5rem",
                    }}
                  >
                    <div>
                      <strong style={{ fontSize: "0.88rem" }}>{f.nombre}</strong>
                      <div className="perm-help" style={{ margin: 0, fontSize: "0.76rem" }}>
                        {f.vendedor}
                      </div>
                    </div>
                    <StatusBadge label={f.estado_etiqueta} tone={tone} />
                  </div>
                )
              })}
            </div>
          ) : (
            <div className="stack" style={{ gap: "0.45rem" }}>
              {(operacion?.vendedores ?? []).map((v) => (
                <div key={v.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                  <div>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                      <Dot online={v.conectado} />
                      <strong>{v.nombre}</strong>
                    </span>
                    <p className="perm-help" style={{ margin: "0.1rem 0 0", fontSize: "0.76rem" }}>
                      {v.vehiculo ? `${v.vehiculo} · ` : ""}Sync: {v.ultima_sincronizacion ? formatTime(v.ultima_sincronizacion) : "—"}
                    </p>
                  </div>
                  <StatusBadge label={v.estado_ruta} tone={routeTone(v.estado_ruta)} />
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Usuarios en línea */}
        <section className="panel stack" style={{ gap: "0.65rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0, fontSize: "1rem" }}>Usuarios en línea ({onlineList.length})</h2>
            <Dot online={onlineList.length > 0} />
          </div>
          {onlineList.length === 0 ? (
            <p className="perm-help" style={{ margin: 0 }}>Sin actividad reciente (&lt; 3 min).</p>
          ) : (
            <div className="stack" style={{ gap: "0.4rem" }}>
              {onlineList.map((u) => (
                <div
                  key={u.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                    fontSize: "0.86rem",
                  }}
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
        </section>
      </div>

      {/* Ganancias Brutas de Cierres Anteriores */}
      <BitacoraGananciasBrutas />

      {/* Bitácora en tiempo real */}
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

      <GerenciaClientesPanel />

      <GerenciaClientesRankingPanel />

      <ClientesMap />
    </div>
  )
}
