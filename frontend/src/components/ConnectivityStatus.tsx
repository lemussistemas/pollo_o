import { useCallback, useEffect, useRef, useState } from "react"
import { useOfflineSync } from "../offline/sync.ts"

const HEALTH_PING_INTERVAL_MS = 25_000
const HEALTH_PING_TIMEOUT_MS = 4_000
const OFFLINE_MAX_HOURS = 8
const OFFLINE_MAX_MS = OFFLINE_MAX_HOURS * 60 * 60 * 1000
const OFFLINE_SINCE_KEY = "offline_since"

function readOfflineSince(): number | null {
  try {
    const raw = localStorage.getItem(OFFLINE_SINCE_KEY)
    if (!raw) return null
    const parsed = Number(raw)
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null
  } catch {
    return null
  }
}

function writeOfflineSince(ts: number | null) {
  try {
    if (ts === null) {
      localStorage.removeItem(OFFLINE_SINCE_KEY)
    } else {
      localStorage.setItem(OFFLINE_SINCE_KEY, String(ts))
    }
  } catch {
    // Ignore storage errors
  }
}

async function pingHealth(): Promise<boolean> {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return false
  }
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), HEALTH_PING_TIMEOUT_MS)
  try {
    const res = await fetch("/api/health/", {
      method: "GET",
      cache: "no-store",
      signal: controller.signal,
    })
    return res.ok
  } catch {
    return false
  } finally {
    window.clearTimeout(timer)
  }
}

export function ConnectivityStatus() {
  const { syncing, pendingCount, runSync, refreshPendingCount } = useOfflineSync(true)
  const [isOnline, setIsOnline] = useState<boolean>(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true,
  )
  const [offlineSince, setOfflineSince] = useState<number | null>(() => readOfflineSince())
  const [showOfflineToast, setShowOfflineToast] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const wasOnlineRef = useRef<boolean>(isOnline)

  const handleTransition = useCallback(
    (onlineNow: boolean) => {
      const prev = wasOnlineRef.current
      if (prev === onlineNow) return
      wasOnlineRef.current = onlineNow
      setIsOnline(onlineNow)

      if (!onlineNow) {
        const existing = readOfflineSince()
        const since = existing ?? Date.now()
        if (!existing) {
          writeOfflineSince(since)
        }
        setOfflineSince(since)
        setShowOfflineToast(true)
        void refreshPendingCount()
      } else {
        writeOfflineSince(null)
        setOfflineSince(null)
        setShowOfflineToast(false)
        void runSync()
      }
    },
    [refreshPendingCount, runSync],
  )

  useEffect(() => {
    let active = true

    const check = async () => {
      const ok = await pingHealth()
      if (active) {
        handleTransition(ok)
      }
    }

    void check()
    const pingTimer = window.setInterval(() => {
      void check()
    }, HEALTH_PING_INTERVAL_MS)

    const onOnline = () => {
      void check()
    }
    const onOffline = () => {
      handleTransition(false)
    }

    window.addEventListener("online", onOnline)
    window.addEventListener("offline", onOffline)

    return () => {
      active = false
      window.clearInterval(pingTimer)
      window.removeEventListener("online", onOnline)
      window.removeEventListener("offline", onOffline)
    }
  }, [handleTransition])

  useEffect(() => {
    if (!showOfflineToast) return
    const timer = window.setTimeout(() => setShowOfflineToast(false), 6_000)
    return () => window.clearTimeout(timer)
  }, [showOfflineToast])

  useEffect(() => {
    if (isOnline) return
    const timer = window.setInterval(() => setNow(Date.now()), 60_000)
    return () => window.clearInterval(timer)
  }, [isOnline])

  const exceededOfflineLimit =
    !isOnline && offlineSince !== null && now - offlineSince >= OFFLINE_MAX_MS

  let dotColor = "#16a34a"
  let bgColor = "rgba(240, 253, 244, 0.96)"
  let borderColor = "#86efac"
  let textColor = "#166534"
  let label = syncing ? "Sincronizando..." : "En línea"

  if (!isOnline) {
    if (exceededOfflineLimit) {
      dotColor = "#dc2626"
      bgColor = "rgba(254, 242, 242, 0.96)"
      borderColor = "#fca5a5"
      textColor = "#991b1b"
      label = `Sin conexión (>${OFFLINE_MAX_HOURS}h) · Reconecta para sincronizar (${pendingCount} pendientes)`
    } else {
      dotColor = "#d97706"
      bgColor = "rgba(255, 251, 235, 0.96)"
      borderColor = "#fcd34d"
      textColor = "#92400e"
      label = `Sin conexión · ${pendingCount} pendientes`
    }
  }

  return (
    <>
      {showOfflineToast ? (
        <div
          role="status"
          aria-live="polite"
          style={{
            position: "fixed",
            bottom: "58px",
            right: "16px",
            zIndex: 9999,
            maxWidth: "360px",
            padding: "10px 14px",
            borderRadius: "10px",
            backgroundColor: "#1e293b",
            color: "#f8fafc",
            fontSize: "13px",
            lineHeight: 1.4,
            boxShadow: "0 10px 25px rgba(15, 23, 42, 0.22)",
            display: "flex",
            alignItems: "flex-start",
            gap: "10px",
          }}
        >
          <span style={{ flex: 1 }}>
            Trabajando sin conexión. Los cambios y facturas nuevas se enviarán automáticamente al volver el internet
          </span>
          <button
            type="button"
            aria-label="Cerrar aviso"
            onClick={() => setShowOfflineToast(false)}
            style={{
              background: "transparent",
              border: "none",
              color: "#94a3b8",
              cursor: "pointer",
              fontSize: "14px",
              lineHeight: 1,
              padding: "2px",
            }}
          >
            ×
          </button>
        </div>
      ) : null}

      <div
        role="status"
        aria-live="polite"
        style={{
          position: "fixed",
          bottom: "16px",
          right: "16px",
          zIndex: 9999,
          display: "inline-flex",
          alignItems: "center",
          gap: "8px",
          padding: "6px 12px",
          borderRadius: "999px",
          backgroundColor: bgColor,
          border: `1px solid ${borderColor}`,
          color: textColor,
          fontSize: "12.5px",
          fontWeight: 600,
          boxShadow: "0 4px 12px rgba(15, 23, 42, 0.12)",
          backdropFilter: "blur(6px)",
        }}
      >
        <span
          aria-hidden="true"
          style={{
            width: "8px",
            height: "8px",
            borderRadius: "50%",
            backgroundColor: dotColor,
            flexShrink: 0,
          }}
        />
        <span>{label}</span>
      </div>
    </>
  )
}
