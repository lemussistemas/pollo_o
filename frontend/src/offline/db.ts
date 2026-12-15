import Dexie, { type Table } from "dexie"
import type { User } from "../types.ts"

export interface OfflineSessionRecord {
  id: string // siempre "current"
  user: User
  ultima_conexion_online: number // epoch ms
}

export interface OfflineProducto {
  id: number
  codigo?: string
  nombre: string
  precio_base?: number | string
  precio_minimo?: number | string
  existencias?: number
  activo?: boolean
  updated_at?: string
  [key: string]: unknown
}

export interface OfflineCliente {
  id: number
  codigo?: string
  nombre: string
  rtn?: string
  telefono?: string
  zona?: string
  ruta?: string
  limite_credito?: number | string
  activo?: boolean
  [key: string]: unknown
}

export interface OfflinePrecioEspecial {
  id: number
  cliente_id: number
  producto_id: number
  precio_especial: number | string
  [key: string]: unknown
}

export interface OfflineConfigFiscalCai {
  id: number // id de la caja / punto de emisión o configuración CAI
  punto_emision_id?: number
  caja_id?: number
  cai?: string
  prefijo?: string
  rango_inicial?: number
  rango_final?: number
  correlativo_actual: number
  fecha_limite_emision?: string
  activo?: boolean
  [key: string]: unknown
}

export type OutboxEstado = "PENDIENTE_SINCRONIZAR" | "SINCRONIZADO" | "ERROR"

export type OutboxTipo = "FACTURA" | "MOVIMIENTO_BODEGA" | "MOVIMIENTO_CAJA"

export interface OutboxRecord {
  id?: number
  client_uuid: string
  tipo: OutboxTipo
  endpoint: string
  method: "POST" | "PUT" | "PATCH"
  payload: Record<string, unknown>
  correlativo_asignado?: string
  estado: OutboxEstado
  created_at: number // epoch ms, usado para orden cronológico FIFO
  synced_at?: number
  last_error?: string
}

export class PolloOfflineDB extends Dexie {
  session!: Table<OfflineSessionRecord, string>
  productos!: Table<OfflineProducto, number>
  clientes!: Table<OfflineCliente, number>
  precios_especiales!: Table<OfflinePrecioEspecial, number>
  config_fiscal_cai!: Table<OfflineConfigFiscalCai, number>
  outbox!: Table<OutboxRecord, number>

  constructor() {
    super("pollo_o_offline")
    this.version(1).stores({
      session: "id",
      productos: "id, codigo, nombre",
      clientes: "id, codigo, nombre, rtn",
      precios_especiales: "id, cliente_id, producto_id, [cliente_id+producto_id]",
      config_fiscal_cai: "id, punto_emision_id, caja_id",
      outbox: "++id, client_uuid, tipo, estado, created_at",
    })
  }
}

export const db = new PolloOfflineDB()
