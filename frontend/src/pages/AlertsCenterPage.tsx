import { useCallback, useEffect, useState } from "react"
import { Link } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import type { AlertaCategoria, AlertaSeveridad, AlertaSistemaItem, AlertasCentroResponse } from "../types.ts"

const CATEGORIA_OPTIONS: { value: "" | AlertaCategoria; label: string }[] = [
  { value: "", label: "Todas las categorías" },
  { value: "inventario", label: "Inventario" },
  { value: "vencimiento", label: "Vencimiento de lotes" },
  { value: "temperatura", label: "Temperatura" },
  { value: "cxc", label: "Cuentas por Cobrar" },
  { value: "cxp", label: "Cuentas por Pagar" },
  { value: "rutas", label: "Rutas y Flota" },
  { value: "rrhh", label: "Recursos Humanos" },
  { value: "seguridad", label: "Seguridad" },
]

const SEVERIDAD_OPTIONS: { value: "" | AlertaSeveridad; label: string }[] = [
  { value: "", label: "Todas las severidades" },
  { value: "critica", label: "Crítica" },
  { value: "advertencia", label: "Advertencia" },
  { value: "info", label: "Informativa" },
]

function notifyAlertsChanged() {
  window.dispatchEvent(new Event("pollo:alertas-changed"))
}

export function AlertsCenterPage() {
  const { user } = useAuth()
  const isChequeo = (user?.role?.code || "") === "chequeo" && !user?.is_admin
  const [data, setData] = useState<AlertasCentroResponse | null>(null)
  const [categoria, setCategoria] = useState<"" | AlertaCategoria>("")
  const [severidad, setSeveridad] = useState<"" | AlertaSeveridad>("")
  const [estado, setEstado] = useState<"activas" | "resueltas" | "todas">("activas")
  const [soloNoLeidas, setSoloNoLeidas] = useState(false)
  const [notaResolucion, setNotaResolucion] = useState<Record<number, string>>({})
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  const cargar = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const params = new URLSearchParams()
      params.set("estado", estado)
      if (categoria) params.set("categoria", categoria)
      if (severidad) params.set("severidad", severidad)
      if (soloNoLeidas) params.set("solo_no_leidas", "1")
      const res = await api<AlertasCentroResponse>(`/api/alertas/centro/?${params.toString()}`)
      setData(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el Centro de Alertas.")
    } finally {
      setLoading(false)
    }
  }, [estado, categoria, severidad, soloNoLeidas])

  useEffect(() => {
    void cargar()
  }, [cargar])

  async function evaluarAhora() {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      const res = await api<{
        resultado: { creadas: number; actualizadas: number; autoresueltas: number; activas_total: number }
      }>("/api/alertas/centro/evaluar/", { method: "POST" })
      setNotice(
        `Evaluación completada: ${res.resultado.creadas} nueva(s), ${res.resultado.actualizadas} actualizada(s), ${res.resultado.autoresueltas} autoresuelta(s).`,
      )
      notifyAlertsChanged()
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo evaluar el sistema.")
    } finally {
      setBusy(false)
    }
  }

  async function marcarTodasLeidas() {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      const res = await api<{ marcadas: number }>("/api/alertas/centro/leer-todas/", { method: "POST" })
      setNotice(`Se marcaron ${res.marcadas} alerta(s) como leídas.`)
      notifyAlertsChanged()
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron marcar las alertas.")
    } finally {
      setBusy(false)
    }
  }

  async function marcarLeida(alerta: AlertaSistemaItem) {
    setError("")
    try {
      await api(`/api/alertas/centro/${alerta.id}/leer/`, { method: "POST" })
      notifyAlertsChanged()
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo marcar como leída.")
    }
  }

  async function resolverAlerta(alerta: AlertaSistemaItem) {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      await api(`/api/alertas/centro/${alerta.id}/resolver/`, {
        method: "POST",
        body: JSON.stringify({ nota: notaResolucion[alerta.id] || "" }),
      })
      setNotice(`Alerta "${alerta.titulo}" marcada como resuelta.`)
      notifyAlertsChanged()
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo resolver la alerta.")
    } finally {
      setBusy(false)
    }
  }

  const resumen = data?.resumen ?? {
    total_activas: 0,
    no_leidas: 0,
    criticas: 0,
    advertencias: 0,
    info: 0,
  }
  const alertas = data?.alertas ?? []

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Módulo 21 · Automatizaciones y Alertas</p>
          <h1>Centro Unificado de Alertas</h1>
          <p className="lede">
            Supervisión consolidada de stock mínimo, lotes próximos a vencer, temperaturas, CxC/CxP, rutas abiertas, flota y RRHH.
          </p>
        </div>
        <div className="actions">
          <button type="button" className="button button-quiet" disabled={busy} onClick={marcarTodasLeidas}>
            Marcar todas leídas
          </button>
          <button type="button" className="button" disabled={busy} onClick={evaluarAhora}>
            {busy ? "Evaluando…" : "Evaluar ahora"}
          </button>
        </div>
      </div>

      {error ? <p className="notice notice-error">{error}</p> : null}
      {notice ? <p className="notice notice-ok">{notice}</p> : null}

      <section className="kpi-strip" style={{ marginBottom: "1rem" }}>
        <div className="kpi-box">
          <p className="kpi-label">Alertas activas</p>
          <p className="kpi-value">{resumen.total_activas}</p>
        </div>
        <div className="kpi-box kpi-red">
          <p className="kpi-label">Críticas</p>
          <p className="kpi-value" style={{ color: "#dc2626" }}>{resumen.criticas}</p>
        </div>
        <div className="kpi-box kpi-gold">
          <p className="kpi-label">Advertencias</p>
          <p className="kpi-value" style={{ color: "#d97706" }}>{resumen.advertencias}</p>
        </div>
        <div className="kpi-box">
          <p className="kpi-label">Sin leer</p>
          <p className="kpi-value">{resumen.no_leidas}</p>
        </div>
      </section>

      <section className="card" style={{ marginBottom: "1rem" }}>
        <div className="toolbar" style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", alignItems: "center" }}>
          <select
            value={categoria}
            onChange={(e) => setCategoria(e.target.value as "" | AlertaCategoria)}
            style={{ width: "auto", minWidth: "180px", flex: "1 1 180px" }}
          >
            {CATEGORIA_OPTIONS.map((opt) => (
              <option key={opt.value || "all"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <select
            value={severidad}
            onChange={(e) => setSeveridad(e.target.value as "" | AlertaSeveridad)}
            style={{ width: "auto", minWidth: "170px", flex: "1 1 170px" }}
          >
            {SEVERIDAD_OPTIONS.map((opt) => (
              <option key={opt.value || "all"} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <select
            value={estado}
            onChange={(e) => setEstado(e.target.value as "activas" | "resueltas" | "todas")}
            style={{ width: "auto", minWidth: "150px", flex: "1 1 150px" }}
          >
            <option value="activas">Solo activas</option>
            <option value="resueltas">Solo resueltas</option>
            <option value="todas">Todas</option>
          </select>

          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "0.45rem",
              cursor: "pointer",
              whiteSpace: "nowrap",
              flexShrink: 0,
              margin: 0,
            }}
          >
            <input
              type="checkbox"
              checked={soloNoLeidas}
              onChange={(e) => setSoloNoLeidas(e.target.checked)}
              style={{ width: "auto", margin: 0, flexShrink: 0 }}
            />
            <span>Solo no leídas</span>
          </label>
        </div>
      </section>

      <section className="card">
        {loading ? (
          <p className="muted">Cargando alertas del sistema…</p>
        ) : alertas.length === 0 ? (
          <p className="muted">No hay alertas que coincidan con los filtros seleccionados.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            {alertas.map((a) => {
              const sevColor =
                a.severidad === "critica"
                  ? "#dc2626"
                  : a.severidad === "advertencia"
                    ? "#d97706"
                    : "#2563eb"
              return (
                <div
                  key={a.id}
                  style={{
                    border: "1px solid var(--line, #e2e8f0)",
                    borderLeft: `4px solid ${sevColor}`,
                    borderRadius: "8px",
                    padding: "0.85rem 1rem",
                    background: a.leida ? "transparent" : "rgba(37, 99, 235, 0.04)",
                  }}
                >
                  <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "0.5rem" }}>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", alignItems: "center" }}>
                      <span
                        className="pill"
                        style={{ background: sevColor, color: "#fff", fontWeight: 700, fontSize: "0.72rem" }}
                      >
                        {a.severidad_label}
                      </span>
                      <span className="pill">{a.categoria_label}</span>
                      {!a.leida && !a.resuelta ? <span className="pill">Nueva</span> : null}
                      {a.resuelta ? <span className="pill">Resuelta</span> : null}
                      <strong>{a.titulo}</strong>
                    </div>
                    <span className="muted" style={{ fontSize: "0.8rem" }}>
                      {new Date(a.creada_en).toLocaleString()}
                    </span>
                  </div>

                  <p style={{ margin: "0.45rem 0 0.65rem" }}>{a.mensaje}</p>
                  {a.nota_resolucion ? (
                    <p className="muted" style={{ fontSize: "0.85rem", marginBottom: "0.5rem" }}>
                      Resolución: {a.nota_resolucion}
                    </p>
                  ) : null}

                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center" }}>
                    {a.enlace ? (
                      <Link className="button button-quiet" to={a.enlace}>
                        Ir al módulo
                      </Link>
                    ) : null}
                    {!a.leida && !a.resuelta ? (
                      <button type="button" className="button button-quiet" onClick={() => marcarLeida(a)}>
                        Marcar leída
                      </button>
                    ) : null}
                    {!a.resuelta && !isChequeo ? (
                      <>
                        <input
                          type="text"
                          placeholder="Nota de resolución (opcional)"
                          value={notaResolucion[a.id] ?? ""}
                          onChange={(e) =>
                            setNotaResolucion((prev) => ({ ...prev, [a.id]: e.target.value }))
                          }
                          style={{ maxWidth: "240px" }}
                        />
                        <button
                          type="button"
                          className="button"
                          disabled={busy}
                          onClick={() => resolverAlerta(a)}
                        >
                          Resolver
                        </button>
                      </>
                    ) : null}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
