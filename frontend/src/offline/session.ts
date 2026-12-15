import type { User } from "../types.ts"
import { db, type OfflineSessionRecord } from "./db.ts"

export const OFFLINE_MAX_WINDOW_MS = 36 * 60 * 60 * 1000
const SESSION_KEY = "current"

export async function saveOfflineSession(user: User): Promise<void> {
  await db.session.put({
    id: SESSION_KEY,
    user,
    ultima_conexion_online: Date.now(),
  })
}

export async function getOfflineSession(): Promise<OfflineSessionRecord | undefined> {
  return db.session.get(SESSION_KEY)
}

export async function clearOfflineSession(): Promise<void> {
  await db.session.delete(SESSION_KEY)
}

export function isOfflineSessionValid(ultimaConexionOnline: number, now = Date.now()): boolean {
  if (!Number.isFinite(ultimaConexionOnline) || ultimaConexionOnline <= 0) return false
  const elapsed = now - ultimaConexionOnline
  return elapsed >= 0 && elapsed <= OFFLINE_MAX_WINDOW_MS
}

export type OfflineSessionCheck =
  | { valid: true; session: OfflineSessionRecord }
  | { valid: false; expired: boolean; session: null }

export async function checkOfflineSession(): Promise<OfflineSessionCheck> {
  const session = await getOfflineSession()
  if (!session) {
    return { valid: false, expired: false, session: null }
  }
  if (!isOfflineSessionValid(session.ultima_conexion_online)) {
    return { valid: false, expired: true, session: null }
  }
  return { valid: true, session }
}
