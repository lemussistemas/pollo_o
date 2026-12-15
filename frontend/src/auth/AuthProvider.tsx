import { useCallback, useEffect, useMemo, useState } from "react"
import type { ReactNode } from "react"

import { ACCESS_KEY, ApiError, api, clearSession, saveSession } from "../api.ts"
import { useOfflinePreload } from "../offline/preload.ts"
import { checkOfflineSession, clearOfflineSession, saveOfflineSession } from "../offline/session.ts"
import { useOfflineSync } from "../offline/sync.ts"
import { allows } from "../types.ts"
import type { AccessLevel, LoginResponse, User } from "../types.ts"
import { AuthContext } from "./context.ts"

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(() => !localStorage.getItem(ACCESS_KEY))

  const refreshUser = useCallback(async () => {
    const next = await api<User>("/api/auth/me/")
    setUser(next)
    await saveOfflineSession(next)
  }, [])

  useEffect(() => {
    const onLost = () => setUser(null)
    window.addEventListener("pollo:unauthorized", onLost)
    return () => window.removeEventListener("pollo:unauthorized", onLost)
  }, [])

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
  }, [])

  const logout = useCallback(() => {
    clearSession()
    void clearOfflineSession()
    setUser(null)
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

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
