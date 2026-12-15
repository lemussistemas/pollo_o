import { db, type OutboxRecord, type OutboxTipo } from "./db.ts"

export interface EnqueueOfflineInput {
  tipo: OutboxTipo
  endpoint: string
  method?: "POST" | "PUT" | "PATCH"
  payload: Record<string, unknown>
  /** ID de la configuración CAI / caja en `config_fiscal_cai` cuando aplica correlativo (ej. FACTURA). */
  caiConfigId?: number
}

export interface EnqueueOfflineResult {
  outboxId: number
  client_uuid: string
  correlativo_asignado?: string
  record: OutboxRecord
}

function formatCorrelativo(prefijo: string | undefined, numero: number): string {
  const padded = String(numero).padStart(8, "0")
  return prefijo ? `${prefijo}-${padded}` : padded
}

/**
 * Regla de Oro: Guarda atómicamente en IndexedDB (actualizando el correlativo CAI local
 * si aplica y escribiendo en `outbox` con estado `PENDIENTE_SINCRONIZAR`).
 */
export async function enqueueOfflineTransaction(
  input: EnqueueOfflineInput,
): Promise<EnqueueOfflineResult> {
  const client_uuid = crypto.randomUUID()
  const created_at = Date.now()

  return db.transaction("rw", db.config_fiscal_cai, db.outbox, async () => {
    let correlativo_asignado: string | undefined

    if (input.caiConfigId !== undefined) {
      const config = await db.config_fiscal_cai.get(input.caiConfigId)
      if (!config) {
        throw new Error("No hay configuración fiscal/CAI local disponible para esta caja.")
      }
      const nextNumber = (config.correlativo_actual ?? 0) + 1
      if (config.rango_final !== undefined && nextNumber > config.rango_final) {
        throw new Error("Se alcanzó el rango máximo de correlativos CAI asignados a esta caja.")
      }
      await db.config_fiscal_cai.update(config.id, {
        correlativo_actual: nextNumber,
      })
      correlativo_asignado = formatCorrelativo(config.prefijo, nextNumber)
    }

    const record: OutboxRecord = {
      client_uuid,
      tipo: input.tipo,
      endpoint: input.endpoint,
      method: input.method ?? "POST",
      payload: {
        ...input.payload,
        client_uuid,
        ...(correlativo_asignado ? { correlativo_local: correlativo_asignado } : {}),
      },
      correlativo_asignado,
      estado: "PENDIENTE_SINCRONIZAR",
      created_at,
    }

    const outboxId = await db.outbox.add(record)
    return {
      outboxId,
      client_uuid,
      correlativo_asignado,
      record: { ...record, id: outboxId },
    }
  })
}

/**
 * Regla de Oro: "GUARDAR EN DISCO ANTES DE IMPRIMIR".
 * Garantiza con `await` que la escritura en IndexedDB fue exitosa
 * ANTES de disparar la impresión física del comprobante.
 */
export async function saveAndPrintOfflineTransaction(
  input: EnqueueOfflineInput,
  onPrint: (saved: EnqueueOfflineResult) => void | Promise<void>,
): Promise<EnqueueOfflineResult> {
  const saved = await enqueueOfflineTransaction(input)
  await onPrint(saved)
  return saved
}
