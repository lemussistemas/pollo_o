import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { useSearchParams } from "react-router-dom"

import { ApiError, SESSION_REPLACED_NOTICE_KEY, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import type { LoginResponse, TakeoverPendingResponse } from "../types.ts"

const PILLARS = [
  {
    title: "Inventario y Bodega",
    description: "Control de lotes, Kárdex valorizado y trazabilidad por ubicación.",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" />
        <path d="m3.3 7 8.7 5 8.7-5" />
        <path d="M12 22V12" />
      </svg>
    ),
  },
  {
    title: "Facturación SAR y Rutas",
    description: "Emisión fiscal con CAI, puntos de venta y seguimiento de flota.",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2" />
        <path d="M15 18H9" />
        <path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14" />
        <circle cx="17" cy="18" r="2" />
        <circle cx="7" cy="18" r="2" />
      </svg>
    ),
  },
  {
    title: "Contabilidad y Caja",
    description: "Libro Diario automático, arqueo de billetes, vouchers y cierres.",
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 3v18h18" />
        <path d="m19 9-5 5-4-4-3 3" />
      </svg>
    ),
  },
]

export function LoginPage() {
  const { login, completeTakeoverLogin } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const urlResetToken = searchParams.get("reset_token") || ""
  const [mode, setMode] = useState<"login" | "forgot" | "reset">(urlResetToken ? "reset" : "login")
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [showPassword, setShowPassword] = useState(false)
  const [resetIdentifier, setResetIdentifier] = useState("")
  const [resetToken, setResetToken] = useState(urlResetToken)
  const [newPassword, setNewPassword] = useState("")
  const [confirmPassword, setConfirmPassword] = useState("")
  const [resetInfo, setResetInfo] = useState("")
  const [error, setError] = useState("")
  const [sessionNotice, setSessionNotice] = useState("")
  const [pending, setPending] = useState(false)
  const [takeoverWait, setTakeoverWait] = useState<{
    requestId: string
    challengeToken: string
    remainingSeconds: number
  } | null>(null)

  useEffect(() => {
    try {
      const msg = sessionStorage.getItem(SESSION_REPLACED_NOTICE_KEY)
      if (msg) {
        setSessionNotice(msg)
        sessionStorage.removeItem(SESSION_REPLACED_NOTICE_KEY)
      }
    } catch {
      // ignore storage errors
    }
  }, [])

  const takeoverRequestId = takeoverWait?.requestId ?? null
  const takeoverChallengeToken = takeoverWait?.challengeToken ?? null

  useEffect(() => {
    if (!takeoverRequestId) return
    const tick = window.setInterval(() => {
      setTakeoverWait((prev) =>
        prev ? { ...prev, remainingSeconds: Math.max(0, prev.remainingSeconds - 1) } : null,
      )
    }, 1000)
    return () => window.clearInterval(tick)
  }, [takeoverRequestId])

  useEffect(() => {
    if (!takeoverRequestId || !takeoverChallengeToken) return
    let cancelled = false
    const startedAt = Date.now()
    const poll = async () => {
      if (Date.now() - startedAt >= 15000) {
        if (!cancelled) {
          setTakeoverWait(null)
          setError("Tiempo de espera agotado. Intenta iniciar sesión nuevamente.")
        }
        return
      }
      try {
        const res = await api<LoginResponse | { status: "TAKEOVER_PENDING"; remaining_seconds: number }>(
          "/api/auth/login/takeover-status/",
          {
            method: "POST",
            body: JSON.stringify({
              request_id: takeoverRequestId,
              challenge_token: takeoverChallengeToken,
            }),
          },
        )
        if (cancelled) return
        if ("access" in res && res.access) {
          setTakeoverWait(null)
          await completeTakeoverLogin(res)
        } else if ("remaining_seconds" in res) {
          setTakeoverWait((prev) =>
            prev ? { ...prev, remainingSeconds: res.remaining_seconds } : null,
          )
        }
      } catch (err) {
        if (cancelled) return
        setTakeoverWait(null)
        setError(err instanceof ApiError ? err.message : "No se pudo completar el inicio de sesión.")
      }
    }
    const interval = window.setInterval(() => {
      void poll()
    }, 1500)
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [takeoverRequestId, takeoverChallengeToken, completeTakeoverLogin])

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setPending(true)
    try {
      const pendingTakeover: TakeoverPendingResponse | null = await login(username, password)
      if (pendingTakeover) {
        setTakeoverWait({
          requestId: pendingTakeover.request_id,
          challengeToken: pendingTakeover.challenge_token,
          remainingSeconds: pendingTakeover.expires_in,
        })
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo iniciar sesión.")
    } finally {
      setPending(false)
    }
  }

  async function onRequestReset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setResetInfo("")
    setPending(true)
    try {
      const res = await api<{ ok: boolean; smtp_configured: boolean; email_sent: boolean; detail: string }>(
        "/api/auth/password-reset/request/",
        {
          method: "POST",
          body: JSON.stringify({ identifier: resetIdentifier }),
        },
      )
      setResetInfo(res.detail)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo procesar la solicitud.")
    } finally {
      setPending(false)
    }
  }

  async function onConfirmReset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setResetInfo("")
    if (newPassword !== confirmPassword) {
      setError("La confirmación de contraseña no coincide.")
      return
    }
    setPending(true)
    try {
      const res = await api<{ ok: boolean; detail: string }>("/api/auth/password-reset/confirm/", {
        method: "POST",
        body: JSON.stringify({
          token: resetToken,
          new_password: newPassword,
          confirm_password: confirmPassword,
        }),
      })
      setSessionNotice(res.detail)
      setNewPassword("")
      setConfirmPassword("")
      setResetToken("")
      if (urlResetToken) {
        setSearchParams({})
      }
      setMode("login")
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo restablecer la contraseña.")
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="login-shell">
      <section className="login-hero">
        <div className="login-hero-texture" aria-hidden="true" />
        <div className="login-halo login-halo-cobalt" aria-hidden="true" />
        <div className="login-halo login-halo-gold" aria-hidden="true" />

        <div className="login-hero-inner">
          <div className="login-hero-top">
            <div className="login-logo-card">
              <img src="/logos/deposito-olanchito.jpg" alt="Depósito Olanchito" className="login-logo-img" />
            </div>

            <div className="login-status-pill">
              <span className="login-status-dot" aria-hidden="true" />
              <span>PORTAL OPERATIVO Y CONTABLE · EN LÍNEA</span>
            </div>

            <h1 className="login-hero-title">
              Gestión integral de distribución, ventas y finanzas.
            </h1>

            <div className="login-pillars">
              {PILLARS.map((item) => (
                <div key={item.title} className="login-pillar-card">
                  <div className="login-pillar-icon">{item.icon}</div>
                  <div className="login-pillar-body">
                    <h2 className="login-pillar-title">{item.title}</h2>
                    <p className="login-pillar-desc">{item.description}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <footer className="login-hero-footer">
            <div className="login-partner-badges">
              <span className="login-partner-badge">
                <img src="/logos/pollo-rey.jpg" alt="Pollo Rey" />
              </span>
              <span className="login-partner-badge">
                <img src="/logos/toledo.jpg" alt="Toledo" />
              </span>
            </div>
            <p className="login-location-text">Depósito Olanchito · Yoro, Honduras</p>
          </footer>
        </div>
      </section>

      <section className="login-form-side">
        <div className="login-form-wrapper">
          {mode === "forgot" ? (
            <form className="login-access-card" onSubmit={onRequestReset}>
              <div className="login-card-header">
                <span className="login-welcome-eyebrow">Seguridad</span>
                <h2 className="login-card-title">¿Olvidaste tu contraseña?</h2>
                <p className="login-card-subtitle">
                  Ingresa tu usuario o correo electrónico para solicitar un enlace de recuperación.
                </p>
              </div>
              <div className="login-field-group">
                <label className="login-field-label" htmlFor="reset-identifier">
                  Usuario o correo
                </label>
                <div className="login-input-wrap">
                  <input
                    id="reset-identifier"
                    value={resetIdentifier}
                    onChange={(e) => setResetIdentifier(e.target.value)}
                    placeholder="Ej. vendedor1 o usuario@empresa.hn"
                    className="login-input"
                    required
                  />
                </div>
              </div>
              {error ? (
                <div className="login-error-alert" role="alert">
                  {error}
                </div>
              ) : null}
              {resetInfo ? (
                <div className="notice" role="status" style={{ marginBottom: "0.75rem" }}>
                  {resetInfo}
                </div>
              ) : null}
              <button className="login-submit-btn" type="submit" disabled={pending}>
                <span>{pending ? "Enviando solicitud…" : "Solicitar recuperación"}</span>
              </button>
              <div style={{ display: "flex", justifyContent: "space-between", marginTop: "0.85rem", fontSize: "0.85rem" }}>
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={() => {
                    setError("")
                    setMode("login")
                  }}
                >
                  Volver al inicio
                </button>
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={() => {
                    setError("")
                    setMode("reset")
                  }}
                >
                  Ya tengo un token
                </button>
              </div>
            </form>
          ) : mode === "reset" ? (
            <form className="login-access-card" onSubmit={onConfirmReset}>
              <div className="login-card-header">
                <span className="login-welcome-eyebrow">Restablecimiento</span>
                <h2 className="login-card-title">Nueva contraseña</h2>
                <p className="login-card-subtitle">
                  Define una contraseña segura (mínimo 8 caracteres, al menos una letra y un número). Todas las sesiones activas se cerrarán.
                </p>
              </div>
              <div className="login-field-group">
                <label className="login-field-label" htmlFor="reset-token-input">
                  Token de recuperación
                </label>
                <div className="login-input-wrap">
                  <input
                    id="reset-token-input"
                    value={resetToken}
                    onChange={(e) => setResetToken(e.target.value)}
                    placeholder="Pega el token o usa el enlace"
                    className="login-input"
                    required
                  />
                </div>
              </div>
              <div className="login-field-group">
                <label className="login-field-label" htmlFor="reset-new-pw">
                  Nueva contraseña
                </label>
                <div className="login-input-wrap">
                  <input
                    id="reset-new-pw"
                    type="password"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="••••••••"
                    className="login-input"
                    required
                  />
                </div>
              </div>
              <div className="login-field-group">
                <label className="login-field-label" htmlFor="reset-confirm-pw">
                  Confirmar contraseña
                </label>
                <div className="login-input-wrap">
                  <input
                    id="reset-confirm-pw"
                    type="password"
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="••••••••"
                    className="login-input"
                    required
                  />
                </div>
              </div>
              {error ? (
                <div className="login-error-alert" role="alert">
                  {error}
                </div>
              ) : null}
              <button className="login-submit-btn" type="submit" disabled={pending}>
                <span>{pending ? "Actualizando…" : "Restablecer contraseña"}</span>
              </button>
              <div style={{ marginTop: "0.85rem", textAlign: "center" }}>
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={() => {
                    setError("")
                    setMode("login")
                  }}
                >
                  Volver al inicio de sesión
                </button>
              </div>
            </form>
          ) : (
          <form className="login-access-card" onSubmit={onSubmit}>
            <div className="login-card-header">
              <span className="login-welcome-eyebrow">Bienvenido</span>
              <h2 className="login-card-title">Iniciar sesión</h2>
              <p className="login-card-subtitle">
                Ingresa tu usuario y contraseña para continuar.
              </p>
            </div>

            <div className="login-field-group">
              <label className="login-field-label" htmlFor="login-username">
                Usuario
              </label>
              <div className="login-input-wrap">
                <span className="login-input-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
                    <circle cx="12" cy="7" r="4" />
                  </svg>
                </span>
                <input
                  id="login-username"
                  name="username"
                  autoComplete="username"
                  placeholder="Ej. gerencia"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  className="login-input"
                  required
                />
              </div>
            </div>

            <div className="login-field-group">
              <label className="login-field-label" htmlFor="login-password">
                Contraseña
              </label>
              <div className="login-input-wrap">
                <span className="login-input-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
                    <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                  </svg>
                </span>
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  placeholder="••••••••"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="login-input login-input-password"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="login-eye-btn"
                  aria-label={showPassword ? "Ocultar contraseña" : "Mostrar contraseña"}
                  title={showPassword ? "Ocultar contraseña" : "Mostrar contraseña"}
                >
                  {showPassword ? (
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49" />
                      <path d="M14.084 14.158a3 3 0 0 1-4.242-4.242" />
                      <path d="M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143" />
                      <path d="m2 2 20 20" />
                    </svg>
                  ) : (
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                      <path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0" />
                      <circle cx="12" cy="12" r="3" />
                    </svg>
                  )}
                </button>
              </div>
            </div>

            {sessionNotice ? (
              <div className="login-error-alert" role="alert">
                {sessionNotice}
              </div>
            ) : null}

            {error ? (
              <div className="login-error-alert" role="alert">
                {error}
              </div>
            ) : null}

            {takeoverWait ? (
              <div className="notice" role="status" style={{ marginBottom: "0.75rem" }}>
                Esta cuenta tiene una sesión abierta. Esperando confirmación ({takeoverWait.remainingSeconds}s)...
              </div>
            ) : null}

            <button className="login-submit-btn" type="submit" disabled={pending || Boolean(takeoverWait)}>
              {pending ? (
                <>
                  <span className="login-spinner" aria-hidden="true" />
                  <span>Iniciando sesión…</span>
                </>
              ) : (
                <span>Iniciar sesión</span>
              )}
            </button>
            <div style={{ marginTop: "0.75rem", textAlign: "center" }}>
              <button
                type="button"
                className="button button-quiet"
                style={{ fontSize: "0.85rem" }}
                onClick={() => {
                  setError("")
                  setResetInfo("")
                  setMode("forgot")
                }}
              >
                ¿Olvidaste tu contraseña?
              </button>
            </div>
          </form>
          )}

          <p className="login-security-footnote">
            Acceso exclusivo para personal autorizado de Depósito Olanchito.
          </p>
          <p
            style={{
              marginTop: "0.65rem",
              textAlign: "center",
              fontSize: "0.82rem",
            }}
          >
            <a
              href="https://github.com/Gustavo1490/pollo-o-vendedor-apk/releases/latest/download/pollo-o-vendedor.apk"
              target="_blank"
              rel="noopener noreferrer"
              style={{
                color: "var(--muted, #64748b)",
                textDecoration: "underline",
              }}
            >
              Descargar App Vendedores (Android)
            </a>
          </p>
        </div>
      </section>
    </div>
  )
}
