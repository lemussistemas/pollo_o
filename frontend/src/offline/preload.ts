import { useEffect } from "react"
import { api } from "../api.ts"
import {
  db,
  type OfflineCliente,
  type OfflineConfigFiscalCai,
  type OfflinePrecioEspecial,
  type OfflineProducto,
} from "./db.ts"

function normalizeList<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[]
  if (data && typeof data === "object" && Array.isArray((data as { results?: unknown }).results)) {
    return (data as { results: T[] }).results
  }
  return []
}

async function fetchSilent<T>(endpoint: string): Promise<T[] | null> {
  try {
    const res = await api<unknown>(endpoint)
    return normalizeList<T>(res)
  } catch {
    return null
  }
}

/**
 * Precarga silenciosa en segundo plano de catálogo de productos,
 * clientes, precios especiales y configuración fiscal/CAI.
 */
export async function preloadOfflineData(canClientes = true): Promise<void> {
  if (typeof navigator !== "undefined" && !navigator.onLine) return

  const [productos, clientes, preciosEspeciales, configFiscal] = await Promise.all([
    fetchSilent<OfflineProducto>("/api/productos/"),
    canClientes ? fetchSilent<OfflineCliente>("/api/clientes/") : Promise.resolve(null),
    fetchSilent<OfflinePrecioEspecial>("/api/precios-especiales/"),
    fetchSilent<OfflineConfigFiscalCai>("/api/config-fiscal-cai/"),
  ])

  if (productos) {
    await db.transaction("rw", db.productos, async () => {
      await db.productos.clear()
      if (productos.length > 0) await db.productos.bulkPut(productos)
    })
  }

  if (clientes) {
    await db.transaction("rw", db.clientes, async () => {
      await db.clientes.clear()
      if (clientes.length > 0) await db.clientes.bulkPut(clientes)
    })
  }

  if (preciosEspeciales) {
    await db.transaction("rw", db.precios_especiales, async () => {
      await db.precios_especiales.clear()
      if (preciosEspeciales.length > 0) await db.precios_especiales.bulkPut(preciosEspeciales)
    })
  }

  if (configFiscal) {
    await db.transaction("rw", db.config_fiscal_cai, async () => {
      await db.config_fiscal_cai.clear()
      if (configFiscal.length > 0) await db.config_fiscal_cai.bulkPut(configFiscal)
    })
  }
}

export function useOfflinePreload(enabled: boolean, canClientes = true, intervalMs = 5 * 60 * 1000): void {
  useEffect(() => {
    if (!enabled) return

    void preloadOfflineData(canClientes)

    const onOnline = () => {
      void preloadOfflineData(canClientes)
    }
    window.addEventListener("online", onOnline)
    const timer = window.setInterval(() => {
      void preloadOfflineData(canClientes)
    }, intervalMs)

    return () => {
      window.removeEventListener("online", onOnline)
      window.clearInterval(timer)
    }
  }, [enabled, canClientes, intervalMs])
}
