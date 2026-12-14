import { useCallback, useEffect, useState } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"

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

type OperacionVivoPayload = {
  timestamp: string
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
    green: { bg: "rgba(22, 163, 74, 0.12)", color: "#15803d", border: "rgba(22, 163, 74, 0.35)" },
    gray: { bg: "rgba(100, 116, 139, 0.12)", color: "#475569", border: "rgba(100, 116, 139, 0.3)" },
    amber: { bg: "rgba(217, 119, 6, 0.12)", color: "#b45309", border: "rgba(217, 119, 6, 0.35)" },
    blue: { bg: "rgba(37, 99, 235, 0.12)", color: "#1d4ed8", border: "rgba(37, 99, 235, 0.35)" },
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
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const [lastUpdated, setLastUpdated] = useState<string>("")

  const fetchAll = useCallback(async () => {
    if (!isGerencia) return
    setLoading(true)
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
      setLoading(false)
    }
  }, [isGerencia, modulo, usuarioFiltro])

  useEffect(() => {
    void fetchAll()
  }, [fetchAll])

  useEffect(() => {
    if (!isGerencia) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void fetchAll()
      }
    }, 12000)

    const onVisChange = () => {
      if (document.visibilityState === "visible") {
        void fetchAll()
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

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Gerencia · Monitoreo en tiempo real</p>
          <h1>Operación en Vivo y Bitácora</h1>
          <p className="lede">
            Estado operativo de cajas, bodega, vendedores en ruta y registro de eventos cada 12 segundos.
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
          {lastUpdated ? (
            <span className="perm-help" style={{ margin: 0 }}>
              Actualizado: {formatTime(lastUpdated)}
            </span>
          ) : null}
          <button
            type="button"
            className="button"
            disabled={loading}
            onClick={() => void fetchAll()}
          >
            {loading ? "Actualizando…" : "Actualizar"}
          </button>
        </div>
      </header>

      {error ? <p className="error-banner">{error}</p> : null}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
          gap: "1rem",
          marginBottom: "1rem",
        }}
      >
        {/* Usuarios en línea */}
        <section className="panel stack" style={{ gap: "0.6rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0, fontSize: "1rem" }}>
              Usuarios en línea ahora ({onlineList.length})
            </h2>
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
                    fontSize: "0.88rem",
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

        {/* Cajas */}
        <section className="panel stack" style={{ gap: "0.6rem" }}>
          <h2 style={{ margin: 0, fontSize: "1rem" }}>Cajas</h2>
          {(operacion?.cajas ?? []).length === 0 ? (
            <p className="perm-help" style={{ margin: 0 }}>Sin puntos de venta configurados.</p>
          ) : (
            <div className="stack" style={{ gap: "0.5rem" }}>
              {(operacion?.cajas ?? []).map((c) => (
                <div
                  key={c.punto_id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                    flexWrap: "wrap",
                  }}
                >
                  <div>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                      <Dot online={c.conectado} />
                      <strong>{c.punto_nombre}</strong>
                    </span>
                    {c.estado === "ABIERTA" && c.abierta_desde ? (
                      <p className="perm-help" style={{ margin: "0.1rem 0 0 0", fontSize: "0.78rem" }}>
                        {c.usuario_nombre || "Cajero"} · desde {formatTime(c.abierta_desde)}
                      </p>
                    ) : null}
                  </div>
                  <StatusBadge
                    label={c.estado === "ABIERTA" ? "Caja Abierta" : "Caja Cerrada"}
                    tone={c.estado === "ABIERTA" ? "green" : "gray"}
                  />
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Bodega */}
        <section className="panel stack" style={{ gap: "0.6rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem" }}>
              <Dot online={Boolean(operacion?.bodega?.conectado)} />
              <h2 style={{ margin: 0, fontSize: "1rem" }}>Bodega</h2>
            </span>
            <StatusBadge
              label={operacion?.bodega?.estado === "ABIERTA" ? "Bodega Abierta" : "Bodega Cerrada"}
              tone={operacion?.bodega?.estado === "ABIERTA" ? "green" : "gray"}
            />
          </div>
          {operacion?.bodega?.jornada ? (
            <p className="perm-help" style={{ margin: 0, fontSize: "0.82rem" }}>
              Jornada {operacion.bodega.jornada.fecha} · Abierta por{" "}
              {operacion.bodega.jornada.abierta_por || "Bodega"} ({formatTime(operacion.bodega.jornada.abierta_en)})
            </p>
          ) : (
            <p className="perm-help" style={{ margin: 0, fontSize: "0.82rem" }}>
              No hay jornada de bodega iniciada hoy.
            </p>
          )}
          {(operacion?.bodega?.usuarios ?? []).map((bu) => (
            <div
              key={bu.id}
              style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem" }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                <Dot online={bu.conectado} />
                <span>{bu.nombre}</span>
              </span>
              <span className="perm-help" style={{ margin: 0 }}>
                {bu.last_seen_at ? formatTime(bu.last_seen_at) : "Sin conexión"}
              </span>
            </div>
          ))}
        </section>

        {/* Vendedores en Ruta */}
        <section className="panel stack" style={{ gap: "0.6rem" }}>
          <h2 style={{ margin: 0, fontSize: "1rem" }}>Vendedores en Ruta</h2>
          {(operacion?.vendedores ?? []).length === 0 ? (
            <p className="perm-help" style={{ margin: 0 }}>Sin vendedores activos.</p>
          ) : (
            <div className="stack" style={{ gap: "0.5rem" }}>
              {(operacion?.vendedores ?? []).map((v) => (
                <div
                  key={v.id}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                    flexWrap: "wrap",
                  }}
                >
                  <div>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                      <Dot online={v.conectado} />
                      <strong>{v.nombre}</strong>
                    </span>
                    <p className="perm-help" style={{ margin: "0.1rem 0 0 0", fontSize: "0.78rem" }}>
                      {v.vehiculo ? `${v.vehiculo} · ` : ""}Sync:{" "}
                      {v.ultima_sincronizacion ? formatTime(v.ultima_sincronizacion) : "—"}
                    </p>
                  </div>
                  <StatusBadge label={v.estado_ruta} tone={routeTone(v.estado_ruta)} />
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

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
                style={{ minWidth: 180 }}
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
    </div>
  )
}
