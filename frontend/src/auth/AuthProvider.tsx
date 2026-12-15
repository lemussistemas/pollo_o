import { useCallback, useEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { ACCESS_KEY, ApiError, REFRESH_KEY, api, clearSession, saveSession } from "../api.ts"
import { useOfflinePreload } from "../offline/preload.ts"
import { checkOfflineSession, clearOfflineSession, saveOfflineSession } from "../offline/session.ts"
import { useOfflineSync } from "../offline/sync.ts"
import { allows } from "../types.ts"
import type { AccessLevel, LoginResponse, User } from "../types.ts"
import { AuthContext } from "./context.ts"

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(() => !localStorage.getItem(ACCESS_KEY))
  const [sessionToast, setSessionToast] = useState("")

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

  const login = useCallback(async (username: string, password: string) => {
    clearSession()
    const session = await api<LoginResponse>("/api/auth/login/", {
      method: "POST",
      body: JSON.stringify({ username: username.trim(), password }),
    })
    saveSession(session)
    setUser(session.user)
    await saveOfflineSession(session.user)
    if (session.replaced_previous_session) {
      setSessionToast(
        "Ya existía una sesión abierta con esta cuenta. Se cerró automáticamente y ahora estás usando esta nueva sesión.",
      )
    }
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

  useOfflinePreload(Boolean(user))
  useOfflineSync(Boolean(user))

  const can = useCallback(
    (code: string, minimum: AccessLevel = "view") => {
      const grant = user?.permissions.find((item) => item.code === code)
      return allows(grant?.level, minimum)
    },
    [user],
  )

  const value = useMemo(
    () => ({ user, ready, login, logout, refreshUser, can }),
    [user, ready, login, logout, refreshUser, can],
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
      {children}
    </AuthContext.Provider>
  )
}
