import { useCallback, useEffect, useState } from "react"
import { ApiError, api } from "../api.ts"
import { db } from "./db.ts"

export interface SyncResult {
  processed: number
  synced: number
  stoppedByNetwork: boolean
}

let syncInFlight: Promise<SyncResult> | null = null

function isNetworkFailure(err: unknown): boolean {
  if (typeof navigator !== "undefined" && !navigator.onLine) return true
  if (err instanceof ApiError) {
    // 5xx o 0 indican problema de servidor/red; 4xx es rechazo de validación
    return err.status === 0 || err.status >= 500
  }
  return err instanceof TypeError
}

/**
 * Envía los registros de `outbox` con estado `PENDIENTE_SINCRONIZAR`
 * en orden cronológico estricto (FIFO) uno por uno usando su `client_uuid`.
 * Se detiene de forma segura si vuelve a caer la red.
 */
export async function syncOutboxFIFO(): Promise<SyncResult> {
  if (syncInFlight) return syncInFlight

  syncInFlight = (async (): Promise<SyncResult> => {
    if (typeof navigator !== "undefined" && !navigator.onLine) {
      return { processed: 0, synced: 0, stoppedByNetwork: true }
    }

    const pendientes = await db.outbox
      .where("estado")
      .equals("PENDIENTE_SINCRONIZAR")
      .sortBy("created_at")

    let processed = 0
    let synced = 0

    for (const item of pendientes) {
      if (typeof navigator !== "undefined" && !navigator.onLine) {
        return { processed, synced, stoppedByNetwork: true }
      }
      if (item.id === undefined) continue

      processed += 1
      try {
        await api<unknown>(item.endpoint, {
          method: item.method,
          body: JSON.stringify({
            ...item.payload,
            client_uuid: item.client_uuid,
          }),
        })

        await db.outbox.update(item.id, {
          estado: "SINCRONIZADO",
          synced_at: Date.now(),
          last_error: undefined,
        })
        synced += 1
      } catch (err) {
        if (isNetworkFailure(err)) {
          // Detener la cola de forma segura sin perder pendientes ni duplicar
          return { processed, synced, stoppedByNetwork: true }
        }
        const message = err instanceof Error ? err.message : "Error de sincronización"
        await db.outbox.update(item.id, {
          estado: "ERROR",
          last_error: message,
        })
      }
    }

    return { processed, synced, stoppedByNetwork: false }
  })()

  try {
    return await syncInFlight
  } finally {
    syncInFlight = null
  }
}

export function useOfflineSync(enabled = true) {
  const [syncing, setSyncing] = useState(false)
  const [pendingCount, setPendingCount] = useState(0)
  const [lastResult, setLastResult] = useState<SyncResult | null>(null)

  const refreshPendingCount = useCallback(async () => {
    const count = await db.outbox.where("estado").equals("PENDIENTE_SINCRONIZAR").count()
    setPendingCount(count)
  }, [])

  const runSync = useCallback(async () => {
    setSyncing(true)
    try {
      const result = await syncOutboxFIFO()
      setLastResult(result)
      await refreshPendingCount()
      return result
    } finally {
      setSyncing(false)
    }
  }, [refreshPendingCount])

  useEffect(() => {
    if (!enabled) return

    void refreshPendingCount()
    if (typeof navigator === "undefined" || navigator.onLine) {
      void runSync()
    }

    const onOnline = () => {
      void runSync()
    }
    window.addEventListener("online", onOnline)
    return () => {
      window.removeEventListener("online", onOnline)
    }
  }, [enabled, refreshPendingCount, runSync])

  return {
    syncing,
    pendingCount,
    lastResult,
    runSync,
    refreshPendingCount,
  }
}
