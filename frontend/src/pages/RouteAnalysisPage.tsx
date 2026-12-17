import { useCallback, useEffect, useState } from "react"
import { Navigate } from "react-router-dom"

import { api, resolveError } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"

type Hallazgo = {
  tipo: string
  severidad: "critica" | "advertencia" | "positiva" | string
  titulo: string
  descripcion: string
  variacion_pct?: number
  clientes?: { id: number; nombre: string; jornadas_previas: number }[]
}

type JornadaAnalisis = {
  carga_id: number
  fecha: string
  vehiculo_id: number
  vehiculo_nombre: string
  vendedor_id: number | null
  vendedor_nombre: string
  zona_codigo: string
  zona_nombre: string
  ruta_autorizada: string
  estado: string
  estado_label: string
  jornadas_historicas: number
  metricas: {
    facturas_count: number
    clientes_atendidos: number
    monto_total: string
    ticket_promedio: string
    volumen_total: string
    descuento_total: string
    descuento_pct: string
    cantidad_cargada: string
    cantidad_devuelta: string
    tasa_devolucion_pct: string
  }
  historico: {
    monto_total: string
    ticket_promedio: string
    volumen_total: string
    descuento_pct: string
    tasa_devolucion_pct: string
  }
  variaciones: {
    monto_pct: number | null
    ticket_pct: number | null
    volumen_pct: number | null
  }
  hallazgos: Hallazgo[]
  es_diferente: boolean
}

type AnalisisResponse = {
  zonas: { code: string; name: string }[]
  vendedores: { id: number; nombre: string }[]
  resumen_global: {
    total_jornadas: number
    jornadas_con_desviaciones: number
    total_hallazgos: number
  }
  jornadas: JornadaAnalisis[]
}

function lempiras(val: string | number) {
  const num = Number(val)
  if (Number.isNaN(num)) return String(val)
  return num.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fechaCorta(iso: string) {
  if (!iso) return ""
  const [y, m, d] = iso.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function variacionBadge(pct: number | null) {
  if (pct === null || pct === undefined) return <span className="muted">—</span>
  const isBig = Math.abs(pct) > 20
  const color = pct < 0 ? (isBig ? "#b91c1c" : "#64748b") : isBig ? "#15803d" : "#64748b"
  const bg = pct < 0 ? (isBig ? "#fef2f2" : "#f1f5f9") : isBig ? "#f0fdf4" : "#f1f5f9"
  return (
    <span
      style={{
        display: "inline-block",
        padding: "0.1rem 0.45rem",
        borderRadius: "999px",
        fontSize: "0.78rem",
        fontWeight: isBig ? 700 : 500,
        color,
        background: bg,
      }}
    >
      {pct > 0 ? `+${pct.toFixed(1)}%` : `${pct.toFixed(1)}%`}
    </span>
  )
}

function hallazgoStyle(severidad: string) {
  if (severidad === "critica") {
    return { borderLeft: "4px solid #dc2626", background: "#fef2f2", badgeBg: "#dc2626", badgeText: "#fff", label: "Alerta crítica" }
  }
  if (severidad === "positiva") {
    return { borderLeft: "4px solid #16a34a", background: "#f0fdf4", badgeBg: "#16a34a", badgeText: "#fff", label: "Desempeño destacado" }
  }
  return { borderLeft: "4px solid #d97706", background: "#fffbeb", badgeBg: "#d97706", badgeText: "#fff", label: "Desviación detectada" }
}

export function RouteAnalysisPage() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code || ""
  const allowed =
    Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia") ||
    can("reportes.operacion") ||
    can("reportes.finanzas") ||
    can("distribucion.carga")

  const [zona, setZona] = useState("")
  const [vendedorId, setVendedorId] = useState("")
  const [fechaDesde, setFechaDesde] = useState("")
  const [fechaHasta, setFechaHasta] = useState("")
  const [soloDiferentes, setSoloDiferentes] = useState(false)
  const [data, setData] = useState<AnalisisResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<ErrorAlertValue>(null)

  const cargar = useCallback(async () => {
    if (!allowed) return
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams()
      if (zona) params.set("zona", zona)
      if (vendedorId) params.set("vendedor_id", vendedorId)
      if (fechaDesde) params.set("fecha_desde", fechaDesde)
      if (fechaHasta) params.set("fecha_hasta", fechaHasta)
      const q = params.toString()
      const res = await api<AnalisisResponse>(`/api/distribucion/rutas/analisis/${q ? `?${q}` : ""}`)
      setData(res)
    } catch (cause) {
      setError(resolveError(cause, "No se pudo cargar el análisis de rutas."))
    } finally {
      setLoading(false)
    }
  }, [allowed, zona, vendedorId, fechaDesde, fechaHasta])

  useEffect(() => {
    void cargar()
  }, [cargar])

  if (!allowed) return <Navigate to="/" replace />

  const jornadasFiltradas = (data?.jornadas ?? []).filter((j) => (soloDiferentes ? j.es_diferente : true))

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Gerencia · Inteligencia de Rutas</p>
          <h1>Historial y Análisis de Rutas</h1>
          <p className="lede">
            Compara cada jornada contra el promedio histórico de su misma zona y vendedor para explicar por qué una ruta fue diferente.
          </p>
        </div>
        <button type="button" className="button button-quiet" onClick={() => void cargar()} disabled={loading}>
          {loading ? "Analizando..." : "Actualizar análisis"}
        </button>
      </header>

      <ErrorAlert error={error} onDismiss={() => setError(null)} />

      <form className="filters" onSubmit={(e) => e.preventDefault()}>
        <label>
          Zona
          <select value={zona} onChange={(e) => setZona(e.target.value)}>
            <option value="">Todas las zonas</option>
            {(data?.zonas ?? []).map((z) => (
              <option key={z.code} value={z.code}>
                {z.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Vendedor
          <select value={vendedorId} onChange={(e) => setVendedorId(e.target.value)}>
            <option value="">Todos los vendedores</option>
            {(data?.vendedores ?? []).map((v) => (
              <option key={v.id} value={v.id}>
                {v.nombre}
              </option>
            ))}
          </select>
        </label>
        <label>
          Desde
          <input type="date" value={fechaDesde} onChange={(e) => setFechaDesde(e.target.value)} />
        </label>
        <label>
          Hasta
          <input type="date" value={fechaHasta} onChange={(e) => setFechaHasta(e.target.value)} />
        </label>
        <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", paddingTop: "1.3rem" }}>
          <input type="checkbox" checked={soloDiferentes} onChange={(e) => setSoloDiferentes(e.target.checked)} />
          <span>Solo rutas con diferencias</span>
        </label>
      </form>

      {data ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "0.75rem", marginBottom: "1.25rem" }}>
          <div className="panel" style={{ padding: "0.85rem 1rem" }}>
            <span className="muted" style={{ fontSize: "0.8rem" }}>Jornadas analizadas</span>
            <p style={{ fontSize: "1.5rem", fontWeight: 700, margin: "0.2rem 0 0" }}>{data.resumen_global.total_jornadas}</p>
          </div>
          <div className="panel" style={{ padding: "0.85rem 1rem", borderLeft: "4px solid #d97706" }}>
            <span className="muted" style={{ fontSize: "0.8rem" }}>Rutas con desviaciones</span>
            <p style={{ fontSize: "1.5rem", fontWeight: 700, margin: "0.2rem 0 0", color: "#b45309" }}>
              {data.resumen_global.jornadas_con_desviaciones}
            </p>
          </div>
          <div className="panel" style={{ padding: "0.85rem 1rem", borderLeft: "4px solid #0f766e" }}>
            <span className="muted" style={{ fontSize: "0.8rem" }}>Hallazgos detectados</span>
            <p style={{ fontSize: "1.5rem", fontWeight: 700, margin: "0.2rem 0 0" }}>{data.resumen_global.total_hallazgos}</p>
          </div>
        </div>
      ) : null}

      {jornadasFiltradas.length === 0 && !loading ? (
        <div className="panel" style={{ padding: "1.25rem" }}>
          <p className="muted">No hay jornadas de ruta que coincidan con los filtros seleccionados.</p>
        </div>
      ) : (
        <div className="stack" style={{ gap: "1rem" }}>
          {jornadasFiltradas.map((j) => (
            <article key={j.carga_id} className="panel stack" style={{ padding: "1rem 1.2rem", gap: "0.85rem" }}>
              <header style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: "0.5rem" }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                    <h2 style={{ margin: 0, fontSize: "1.08rem" }}>
                      {fechaCorta(j.fecha)} · {j.vehiculo_nombre}
                    </h2>
                    <span style={{ background: "#f1f5f9", padding: "0.15rem 0.55rem", borderRadius: "999px", fontSize: "0.78rem", fontWeight: 600 }}>
                      Zona: {j.zona_nombre}
                    </span>
                    <span
                      style={{
                        background: j.es_diferente ? "#fef3c7" : "#dcfce7",
                        color: j.es_diferente ? "#92400e" : "#166534",
                        padding: "0.15rem 0.55rem",
                        borderRadius: "999px",
                        fontSize: "0.78rem",
                        fontWeight: 700,
                      }}
                    >
                      {j.es_diferente ? `${j.hallazgos.length} diferencia(s)` : "Dentro del promedio"}
                    </span>
                  </div>
                  <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.85rem" }}>
                    Vendedor: <strong>{j.vendedor_nombre}</strong> · Estado: {j.estado_label} · Base histórica: {j.jornadas_historicas} jornada(s)
                  </p>
                </div>
              </header>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Indicador</th>
                      <th className="money">Jornada</th>
                      <th className="money">Promedio histórico</th>
                      <th className="money">Variación</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>Ventas totales ({j.metricas.facturas_count} fac · {j.metricas.clientes_atendidos} clientes)</td>
                      <td className="money"><strong>{lempiras(j.metricas.monto_total)}</strong></td>
                      <td className="money muted">{j.jornadas_historicas > 0 ? lempiras(j.historico.monto_total) : "—"}</td>
                      <td className="money">{variacionBadge(j.variaciones.monto_pct)}</td>
                    </tr>
                    <tr>
                      <td>Ticket promedio</td>
                      <td className="money"><strong>{lempiras(j.metricas.ticket_promedio)}</strong></td>
                      <td className="money muted">{j.jornadas_historicas > 0 ? lempiras(j.historico.ticket_promedio) : "—"}</td>
                      <td className="money">{variacionBadge(j.variaciones.ticket_pct)}</td>
                    </tr>
                    <tr>
                      <td>Volumen vendido</td>
                      <td className="money"><strong>{Number(j.metricas.volumen_total).toLocaleString("es-HN", { maximumFractionDigits: 2 })} und/lb</strong></td>
                      <td className="money muted">{j.jornadas_historicas > 0 ? `${Number(j.historico.volumen_total).toLocaleString("es-HN", { maximumFractionDigits: 2 })} und/lb` : "—"}</td>
                      <td className="money">{variacionBadge(j.variaciones.volumen_pct)}</td>
                    </tr>
                    <tr>
                      <td>Descuentos otorgados</td>
                      <td className="money">{j.metricas.descuento_pct}% ({lempiras(j.metricas.descuento_total)})</td>
                      <td className="money muted">{j.jornadas_historicas > 0 ? `${j.historico.descuento_pct}%` : "—"}</td>
                      <td className="money muted">—</td>
                    </tr>
                    <tr>
                      <td>Retorno / no vendido</td>
                      <td className="money">{j.metricas.tasa_devolucion_pct}% ({Number(j.metricas.cantidad_devuelta).toLocaleString("es-HN", { maximumFractionDigits: 2 })} / {Number(j.metricas.cantidad_cargada).toLocaleString("es-HN", { maximumFractionDigits: 2 })})</td>
                      <td className="money muted">{j.jornadas_historicas > 0 ? `${j.historico.tasa_devolucion_pct}%` : "—"}</td>
                      <td className="money muted">—</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              {j.hallazgos.length > 0 ? (
                <div className="stack" style={{ gap: "0.5rem" }}>
                  <p style={{ margin: 0, fontWeight: 700, fontSize: "0.9rem" }}>Por qué esta ruta fue diferente</p>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "0.65rem" }}>
                    {j.hallazgos.map((h, idx) => {
                      const st = hallazgoStyle(h.severidad)
                      return (
                        <div
                          key={`${j.carga_id}-${h.tipo}-${idx}`}
                          style={{
                            borderLeft: st.borderLeft,
                            background: st.background,
                            padding: "0.7rem 0.85rem",
                            borderRadius: "8px",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.4rem", marginBottom: "0.25rem" }}>
                            <strong style={{ fontSize: "0.88rem" }}>{h.titulo}</strong>
                            <span style={{ background: st.badgeBg, color: st.badgeText, fontSize: "0.7rem", fontWeight: 700, padding: "0.1rem 0.45rem", borderRadius: "999px" }}>
                              {st.label}
                            </span>
                          </div>
                          <p style={{ margin: 0, fontSize: "0.83rem", lineHeight: 1.4 }}>{h.descripcion}</p>
                          {h.clientes && h.clientes.length > 0 ? (
                            <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", marginTop: "0.45rem" }}>
                              {h.clientes.map((c) => (
                                <span
                                  key={c.id}
                                  style={{
                                    background: "#fff",
                                    border: "1px solid #e2e8f0",
                                    borderRadius: "6px",
                                    padding: "0.15rem 0.45rem",
                                    fontSize: "0.75rem",
                                  }}
                                >
                                  {c.nombre} ({c.jornadas_previas}x)
                                </span>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      )
                    })}
                  </div>
                </div>
              ) : null}
            </article>
          ))}
        </div>
      )}
    </div>
  )
}
