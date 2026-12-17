import { useCallback, useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"

import { api } from "../api.ts"
import type { AlertasResumen } from "../types.ts"

const EMPTY_RESUMEN: AlertasResumen = {
  total_activas: 0,
  no_leidas: 0,
  criticas: 0,
  advertencias: 0,
  info: 0,
}

export function AlertsBell({ compact = false }: { compact?: boolean }) {
  const navigate = useNavigate()
  const [resumen, setResumen] = useState<AlertasResumen>(EMPTY_RESUMEN)

  const cargarConteo = useCallback(async () => {
    try {
      const data = await api<AlertasResumen>("/api/alertas/centro/?solo_conteo=1", { cache: "no-store" })
      setResumen(data)
    } catch {
      // Silencioso en cabecera
    }
  }, [])

  useEffect(() => {
    void cargarConteo()
    const onChanged = (ev: Event) => {
      const custom = ev as CustomEvent<AlertasResumen | undefined>
      if (custom.detail && typeof custom.detail.total_activas === "number") {
        setResumen(custom.detail)
      }
      void cargarConteo()
    }
    window.addEventListener("pollo:alertas-changed", onChanged)
    const timer = window.setInterval(() => {
      void cargarConteo()
    }, 45000)
    return () => {
      window.removeEventListener("pollo:alertas-changed", onChanged)
      window.clearInterval(timer)
    }
  }, [cargarConteo])

  const total = resumen.total_activas || 0
  const badgeTone =
    resumen.criticas > 0
      ? "alerts-bell-badge alerts-bell-badge-crit"
      : resumen.advertencias > 0 || resumen.no_leidas > 0
        ? "alerts-bell-badge alerts-bell-badge-warn"
        : "alerts-bell-badge"

  return (
    <button
      type="button"
      className={compact ? "alerts-bell-btn alerts-bell-btn-compact" : "alerts-bell-btn"}
      onClick={() => navigate("/alertas")}
      title={
        total > 0
          ? `${total} alerta(s) activa(s) (${resumen.criticas} crítica(s), ${resumen.no_leidas} sin leer)`
          : "Centro de Alertas (sin alertas activas)"
      }
      aria-label="Centro de Alertas"
    >
      <svg
        viewBox="0 0 24 24"
        width="18"
        height="18"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
        <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
      </svg>
      {!compact ? <span className="alerts-bell-label">Alertas</span> : null}
      {total > 0 ? <span className={badgeTone}>{total > 99 ? "99+" : total}</span> : null}
    </button>
  )
}
