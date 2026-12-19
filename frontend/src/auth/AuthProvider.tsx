import { useCallback, useEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { ACCESS_KEY, ApiError, REFRESH_KEY, api, clearSession, saveSession } from "../api.ts"
import { useOfflinePreload } from "../offline/preload.ts"
import { checkOfflineSession, clearOfflineSession, saveOfflineSession } from "../offline/session.ts"
import { useOfflineSync } from "../offline/sync.ts"
import { allows } from "../types.ts"
import type { AccessLevel, LoginResponse, TakeoverPendingResponse, User } from "../types.ts"
import { AuthContext } from "./context.ts"

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(() => !localStorage.getItem(ACCESS_KEY))
  const [sessionToast, setSessionToast] = useState("")
  const [takeoverPrompt, setTakeoverPrompt] = useState<{
    requestId: string
    remainingSeconds: number
    ipAddress?: string
  } | null>(null)
  const [takeoverBusy, setTakeoverBusy] = useState(false)

  const refreshUser = useCallback(async () => {
    const next = await api<User>("/api/auth/me/")
    setUser(next)
    await saveOfflineSession(next)
  }, [])

  useEffect(() => {
    const onLost = () => {
      setUser(null)
      void clearOfflineSession()
    }
    window.addEventListener("pollo:unauthorized", onLost)
    return () => window.removeEventListener("pollo:unauthorized", onLost)
  }, [])

  useEffect(() => {
    if (!sessionToast) return
    const timer = window.setTimeout(() => setSessionToast(""), 8_000)
    return () => window.clearTimeout(timer)
  }, [sessionToast])

  useEffect(() => {
    if (!localStorage.getItem(ACCESS_KEY)) return
    let cancel = false

    const hydrate = async () => {
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        const offline = await checkOfflineSession()
        if (!cancel) {
          if (offline.valid) {
            setUser(offline.session.user)
          } else {
            clearSession()
            setUser(null)
          }
          setReady(true)
        }
        return
      }

      try {
        const next = await api<User>("/api/auth/me/")
        if (!cancel) {
          setUser(next)
          await saveOfflineSession(next)
        }
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          clearSession()
          await clearOfflineSession()
        } else {
          const offline = await checkOfflineSession()
          if (!cancel) {
            if (offline.valid) {
              setUser(offline.session.user)
            } else {
              clearSession()
              setUser(null)
            }
          }
        }
      } finally {
        if (!cancel) setReady(true)
      }
    }

    void hydrate()
    return () => {
      cancel = true
    }
  }, [])

  const login = useCallback(async (username: string, password: string): Promise<TakeoverPendingResponse | null> => {
    clearSession()
    const res = await api<LoginResponse | TakeoverPendingResponse>("/api/auth/login/", {
      method: "POST",
      body: JSON.stringify({ username: username.trim(), password }),
    })
    if ("status" in res && res.status === "TAKEOVER_PENDING") {
      return res
    }
    const session = res as LoginResponse
    saveSession(session)
    setUser(session.user)
    await saveOfflineSession(session.user)
    if (session.replaced_previous_session) {
      setSessionToast(
        "Ya existía una sesión abierta con esta cuenta. Se cerró automáticamente y ahora estás usando esta nueva sesión.",
      )
    }
    return null
  }, [])

  const completeTakeoverLogin = useCallback(async (session: LoginResponse) => {
    saveSession(session)
    setUser(session.user)
    await saveOfflineSession(session.user)
    setSessionToast("Se cerró la sesión anterior y ahora estás usando esta nueva sesión.")
  }, [])

  const logout = useCallback(async () => {
    try {
      const refresh = localStorage.getItem(REFRESH_KEY)
      if (localStorage.getItem(ACCESS_KEY)) {
        await api("/api/auth/logout/", {
          method: "POST",
          body: JSON.stringify(refresh ? { refresh } : {}),
        })
      }
    } catch {
      // Ignorar errores de red o token expirado al cerrar sesión
    } finally {
      clearSession()
      sessionStorage.clear()
      await clearOfflineSession()
      setUser(null)
      if (typeof window !== "undefined" && window.location.pathname !== "/login") {
        window.location.assign("/login")
      }
    }
  }, [])

  const can = useCallback(
    (code: string, minimum: AccessLevel = "view") => {
      const grant = user?.permissions.find((item) => item.code === code)
      return allows(grant?.level, minimum)
    },
    [user],
  )

  useOfflinePreload(Boolean(user), can("clientes.ver"))
  useOfflineSync(Boolean(user))

  useEffect(() => {
    if (!user) {
      setTakeoverPrompt(null)
      return
    }
    let cancelled = false
    const checkStatus = async () => {
      if (typeof navigator !== "undefined" && !navigator.onLine) return
      try {
        const res = await api<{
          pending: boolean
          request_id: string | null
          remaining_seconds: number
          ip_address?: string
        }>("/api/auth/session-status/")
        if (cancelled) return
        if (res.pending && res.request_id) {
          setTakeoverPrompt((prev) =>
            prev && prev.requestId === res.request_id
              ? { ...prev, remainingSeconds: Math.min(prev.remainingSeconds, res.remaining_seconds) }
              : {
                  requestId: res.request_id!,
                  remainingSeconds: res.remaining_seconds,
                  ipAddress: res.ip_address,
                },
          )
        } else {
          setTakeoverPrompt(null)
        }
      } catch {
        // Ignorar errores transitorios de polling
      }
    }
    const interval = window.setInterval(() => {
      void checkStatus()
    }, 2000)
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [user])

  useEffect(() => {
    if (!takeoverPrompt || takeoverPrompt.remainingSeconds <= 0) return
    const timer = window.setTimeout(() => {
      setTakeoverPrompt((prev) =>
        prev ? { ...prev, remainingSeconds: Math.max(0, prev.remainingSeconds - 1) } : null,
      )
    }, 1000)
    return () => window.clearTimeout(timer)
  }, [takeoverPrompt])

  const handleTakeoverDecision = useCallback(
    async (action: "KEEP_OLD" | "USE_NEW") => {
      if (!takeoverPrompt || takeoverBusy) return
      setTakeoverBusy(true)
      try {
        await api(`/api/auth/takeover/${takeoverPrompt.requestId}/respond/`, {
          method: "POST",
          body: JSON.stringify({ action }),
        })
        setTakeoverPrompt(null)
        if (action === "KEEP_OLD") {
          setSessionToast("Sesión mantenida y alerta enviada al administrador.")
        } else {
          await logout()
        }
      } catch {
        setTakeoverPrompt(null)
      } finally {
        setTakeoverBusy(false)
      }
    },
    [takeoverPrompt, takeoverBusy, logout],
  )

  const value = useMemo(
    () => ({ user, ready, login, completeTakeoverLogin, logout, refreshUser, can }),
    [user, ready, login, completeTakeoverLogin, logout, refreshUser, can],
  )

  return (
    <AuthContext.Provider value={value}>
      {sessionToast ? (
        <div
          role="status"
          style={{
            position: "fixed",
            top: "1rem",
            right: "1rem",
            zIndex: 9999,
            maxWidth: "26rem",
            background: "#fffbeb",
            color: "#92400e",
            border: "1px solid #f59e0b",
            borderRadius: "0.65rem",
            padding: "0.85rem 1rem",
            boxShadow: "0 10px 25px rgba(0,0,0,0.12)",
            display: "flex",
            alignItems: "flex-start",
            gap: "0.75rem",
            fontSize: "0.9rem",
            lineHeight: 1.4,
          }}
        >
          <span style={{ flex: 1 }}>{sessionToast}</span>
          <button
            type="button"
            onClick={() => setSessionToast("")}
            aria-label="Cerrar aviso"
            style={{
              background: "transparent",
              border: "none",
              color: "#92400e",
              cursor: "pointer",
              fontWeight: 700,
              fontSize: "1rem",
              lineHeight: 1,
              padding: 0,
            }}
          >
            ×
          </button>
        </div>
      ) : null}
      {takeoverPrompt ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="takeover-modal-title"
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 10000,
            background: "rgba(15, 23, 42, 0.65)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "1rem",
          }}
        >
          <div
            style={{
              background: "#ffffff",
              borderRadius: "0.9rem",
              maxWidth: "28rem",
              width: "100%",
              padding: "1.5rem",
              boxShadow: "0 20px 40px rgba(0,0,0,0.25)",
              border: "2px solid #f59e0b",
            }}
          >
            <h2 id="takeover-modal-title" style={{ margin: "0 0 0.75rem", fontSize: "1.15rem", color: "#0f172a" }}>
              Alguien está intentando iniciar sesión en tu cuenta
            </h2>
            <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem", marginTop: "1rem" }}>
              <button
                type="button"
                disabled={takeoverBusy}
                onClick={() => void handleTakeoverDecision("KEEP_OLD")}
                style={{
                  background: "#dc2626",
                  color: "#ffffff",
                  border: "none",
                  borderRadius: "0.55rem",
                  padding: "0.75rem 1rem",
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Mantener esta sesión y reportar al admin
              </button>
              <button
                type="button"
                disabled={takeoverBusy}
                onClick={() => void handleTakeoverDecision("USE_NEW")}
                style={{
                  background: "#f1f5f9",
                  color: "#0f172a",
                  border: "1px solid #cbd5e1",
                  borderRadius: "0.55rem",
                  padding: "0.7rem 1rem",
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Soy yo, usar la nueva sesión
              </button>
            </div>
            <p style={{ margin: "1rem 0 0", fontSize: "0.88rem", color: "#475569", textAlign: "center" }}>
              Si no respondes en {takeoverPrompt.remainingSeconds} segundos, esta sesión se cerrará y se abrirá la nueva.
            </p>
          </div>
        </div>
      ) : null}
      {children}
    </AuthContext.Provider>
  )
}
