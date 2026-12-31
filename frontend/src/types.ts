export type AccessLevel = "none" | "view" | "own" | "operate" | "full"

export type Grant = {
  code: string
  module: string
  module_label: string
  name: string
  description: string
  level: AccessLevel
  level_label: string
  role_level?: AccessLevel
  overridden?: boolean
  sort_order: number
}

export type RoleBrief = {
  id: number
  code: string
  name: string
  summary: string
}

export type Role = RoleBrief & {
  description: string
  sort_order: number
  active_users: number
  permissions: Grant[]
}

export type User = {
  id: number
  username: string
  first_name: string
  last_name: string
  full_name: string
  email: string
  phone: string
  is_active: boolean
  is_admin?: boolean
  role: RoleBrief | null
  vehiculo_asignado?: number | null
  vehiculo_asignado_nombre?: string
  permissions: Grant[]
  custom_permissions?: Record<string, AccessLevel>
  permisos_ubicacion?: PermisoUbicacionItem[]
  last_login: string | null
  date_joined: string
}

export type FlowStep = {
  order: number
  code: string
  title: string
  detail: string
  participa: boolean
  nivel: AccessLevel
  nivel_label: string
}

export type PuntoVenta = {
  id?: number
  code: string
  name: string
}

export type Sistema = {
  nombre: string
  puntos_de_venta: number
  puntos: PuntoVenta[]
  vehiculos: { camiones: number; motocarga: number }
  politica_devolucion: string
  flujo: FlowStep[]
}

export type Equipo = {
  id: number
  modelo: string
  placa: string
  foto: string
  ubicacion: string
  latitud: string | null
  longitud: string | null
  estado: "instalado" | "retirado"
  ubicacion_bloqueada: boolean
  retirado_en: string | null
}

export type Cliente = {
  id: number
  codigo: string
  nombre: string
  rtn: string
  telefono: string
  zona: string
  zona_label: string
  ruta: string
  ruta_label: string
  direccion: string
  punto: PuntoVenta
  dia_ruta: string
  dia_ruta_label: string
  vendedor: { id: number; full_name: string } | null
  creado_por?: { id: number; full_name: string } | null
  actualizado_por?: { id: number; full_name: string } | null
  latitud: string | null
  longitud: string | null
  categoria_precio?: number
  categoria_precio_label?: string
  credito_habilitado: boolean
  limite_credito: string | null
  dias_credito?: number
  credito_autorizado_por: { id: number; full_name: string } | null
  credito_autorizado_en: string | null
  notas: string
  activo: boolean
  es_nuevo: boolean
  creado_en: string
  actualizado_en?: string
  equipos: Equipo[]
  equipos_asignados?: AsignacionEquipoBrief[]
  advertencias?: string[]
}

export type AsignacionEquipoBrief = {
  id: number
  sku: string
  serie: string
  nombre: string
  descripcion: string
  tipo: string
  tipo_label: string
  marca: string
  modelo: string
  toma: string
  toma_label: string
  latitud: string | null
  longitud: string | null
  ubicacion: string
  cliente_id: number | null
  cliente_final: string
}

export type ClienteOpciones = {
  puntos: PuntoVenta[]
  dias: { code: string; name: string }[]
  zonas: { code: string; name: string }[]
  rutas: { code: string; name: string }[]
  vendedores?: { id: number; full_name: string }[]
  modelos?: string[]
  equipos_disponibles?: {
    id: number
    sku: string
    serie: string
    nombre: string
    descripcion: string
    tipo: string
    tipo_label: string
    toma: string
    latitud: string | null
    longitud: string | null
  }[]
  tipos_equipo?: { code: string; name: string }[]
  tomas_equipo?: { code: string; name: string }[]
  nuevos: number
  solicitudes_pendientes?: number
}

export type SolicitudCredito = {
  id: number
  cliente_id: number
  cliente_nombre: string
  cliente_codigo: string
  cliente_punto: string
  solicitado_por: { id: number; full_name: string }
  monto_solicitado: string
  motivo: string
  estado: "pendiente" | "aprobada" | "rechazada"
  estado_label: string
  resuelto_por: { id: number; full_name: string } | null
  resuelto_en: string | null
  comentario_gerencia: string
  creado_en: string
}

export type LibroResumen = {
  razon_social: string
  nombre: string
  desde: string | null
  hasta: string | null
  documentos: number
  vigentes: number
  anulados: number
  clientes: number
  cajas: string[]
  ventas_netas: string
  exentas: string
  exoneradas: string
  gravada_15: string
  isv_15: string
  gravada_18: string
  isv_18: string
  descuentos: string
  contado: { documentos: number; total: string }
  credito: { documentos: number; total: string }
}

export type DocumentoVenta = {
  id: number
  registro: number
  fecha: string
  caja: string
  tipo: string
  serie: string
  numero: string
  cai: string
  fecha_limite: string | null
  rtn: string
  cliente: string
  condicion: string
  forma_pago: string
  moneda: string
  exenta: string
  exonerada: string
  gravada_15: string
  isv_15: string
  gravada_18: string
  isv_18: string
  descuento: string
  total: string
  estado: string
}

export type ReporteMensual = {
  meses: string[]
  proveedores?: { id: number; nombre: string; meses: string[]; total: string }[]
  vendedores?: { id: number; nombre: string; meses: string[]; total: string }[]
}

export type CierreDiario = {
  id: number
  fecha: string
  numero: number | null
  factura_desde: string
  factura_hasta: string
  concepto: string
  venta_libre: string
  venta_gravada: string
  impuesto: string
  total: string
}

export type PrecioCliente = {
  id: number
  cliente: number
  cliente_nombre: string
  cliente_codigo: string
  precio: string
  actualizado_en: string
}

export type Paginated<T> = {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export type Categoria = {
  id: number
  nombre: string
  activa: boolean
  pendiente_revision: boolean
  notas: string
  productos_confirmados: number
  productos_sugeridos: number
}

export type PrecioEspecialCliente = {
  id: number
  cliente_id: number
  cliente_nombre: string
  cliente_codigo: string
  producto_id: number
  producto_codigo: string
  producto_nombre: string
  precio_base: string
  precio_minimo: string
  precio_minimo_ganancia?: string
  precio_especial: string
  activo: boolean
  autorizado_bajo_minimo: boolean
  motivo_autorizacion: string
  actualizado_por: number | null
  actualizado_por_nombre: string
  creado_en: string
  actualizado_en: string
}

export type PrecioNivelProtegido = {
  nivel: number
  nombre: string
  descuento_teorico_porcentaje: string
  descuento_porcentaje: string
  precio: string
  ganancia_unitaria: string | null
  margen_sobre_costo_pct: string | null
  protegido_por_costo: boolean
}

export type TipoEmpaque = "unidad" | "bolsa" | "paquete" | "caja" | "fardo" | "bandeja"

export const TIPO_EMPAQUE_OPTIONS: { value: TipoEmpaque; label: string }[] = [
  { value: "unidad", label: "Unidad" },
  { value: "bolsa", label: "Bolsa" },
  { value: "paquete", label: "Paquete" },
  { value: "caja", label: "Caja" },
  { value: "fardo", label: "Fardo" },
  { value: "bandeja", label: "Bandeja" },
]

export type ProductoCodigoBarra = {
  id: number
  producto_id: number
  codigo: string
  tipo_empaque: TipoEmpaque
  tipo_empaque_label: string
  factor_conversion: string
  es_principal: boolean
  activo: boolean
  creado_en: string
}

export type ReglaCodigoPesoVariable = {
  id: number
  producto_id: number
  nombre: string
  prefijo: string
  longitud_total: number | null
  peso_inicio: number
  peso_longitud: number
  peso_decimales: number
  activo: boolean
}

export type Producto = {
  id: number
  codigo: string
  codigo_barra?: string
  codigos_barra?: ProductoCodigoBarra[]
  reglas_peso_variable?: ReglaCodigoPesoVariable[]
  nombre: string
  categoria_id: number | null
  categoria_nombre: string
  categoria_sugerida_id: number | null
  categoria_sugerida_nombre: string
  categoria_confirmada: boolean
  unidad: string
  unidad_codigo: string
  unidad_label: string
  tipo_impuesto?: "exento" | "isv_15" | "isv_18"
  tipo_impuesto_label?: string
  tasa_impuesto?: string
  costo_ultimo?: string
  costo_promedio?: string
  costo_referencia?: string
  precio_base: string
  margen_minimo_porcentaje?: string
  piso_rentabilidad?: string
  ganancia_base?: string | null
  margen_base_porcentaje?: string | null
  precio_minimo?: string | null
  precio_minimo_ganancia?: string | null
  precio_minimo_ganancia_efectivo?: string
  bodega_asignada_id?: number | null
  bodega_asignada_nombre?: string
  bodega_asignada_tipo?: string
  precio_piso?: string
  descuento_maximo_porcentaje?: string
  precios_niveles?: PrecioNivelProtegido[]
  minima: string
  stock_minimo?: string
  stock_maximo?: string | null
  controla_lote: boolean
  usa_decimales: boolean
  es_servicio: boolean
  es_especial: boolean
  departamento: string
  marca: string
  requiere_revision: boolean
  motivo_revision: string
  activo: boolean
  notas: string
  precios: PrecioCliente[]
}

export type Existencia = {
  id: number
  ubicacion_id?: number | null
  ubicacion_nombre?: string
  ubicacion_tipo?: string
  producto: number
  producto_nombre: string
  producto_codigo: string
  unidad: string
  unidad_label: string
  lote: string
  fecha_vencimiento: string | null
  codigo_barra?: string
  cantidad: string
  stock_minimo?: string
  bajo_stock_minimo?: boolean
  stock_maximo?: string | null
  sobre_stock_maximo?: boolean
}

export type MovimientoBodega = {
  id: number
  tipo: string
  tipo_label: string
  ubicacion_id?: number | null
  ubicacion_nombre?: string
  ubicacion_tipo?: string
  producto: number
  producto_nombre: string
  unidad_label: string
  lote: string
  fecha_vencimiento: string | null
  codigo_barra?: string
  cantidad: string
  peso_etiqueta?: string | null
  peso_real?: string | null
  diferencia_peso?: string | null
  estado_temperatura?: "CONGELADO" | "DESCONGELADO" | "FRESCO" | null
  estado_temperatura_label?: string
  nota: string
  creado_por_nombre: string
  creado_en: string
}

export type EstadoTemperatura = "CONGELADO" | "DESCONGELADO" | "FRESCO"

export type IngresoRapidoLoteResponse = {
  cajas_registradas: number
  total_peso_etiqueta: string
  total_peso_real: string
  diferencia_total: string
  ids: number[]
}

export type Vehiculo = {
  id: number
  codigo: string
  nombre: string
  tipo: string
  tipo_label: string
  vendedor: number | null
  vendedor_nombre: string
  activo: boolean
}

export type CargaLinea = {
  id: number
  producto: number
  producto_nombre: string
  unidad: string
  unidad_label: string
  lote: string
  fecha_vencimiento: string | null
  cantidad: string
}

export type Carga = {
  id: number
  vehiculo: number
  vehiculo_nombre: string
  fecha: string
  estado?: string
  tiene_retorno?: boolean
  nota: string
  lineas: CargaLinea[]
  creado_en: string
}

export type BodegaUbicacion = {
  id: number
  codigo: string
  nombre: string
  tipo: string
  tipo_label?: string
}

export type ManifiestoBodegaSecaLinea = {
  id: number
  producto: number
  producto_nombre: string
  producto_codigo: string
  unidad_label: string
  cantidad: string
  costo_unitario: string
  lote: string
  fecha_vencimiento: string | null
}

export type ManifiestoBodegaSeca = {
  id: number
  numero_manifiesto: string
  fecha: string
  proveedor_origen: string
  ubicacion: number
  ubicacion_nombre: string
  nota: string
  creado_por_nombre: string
  creado_en: string
  lineas: ManifiestoBodegaSecaLinea[]
}

export type BodegaProducto = {
  id: number
  nombre: string
  codigo: string
  unidad: string
  unidad_label: string
  controla_lote: boolean
  bodega_asignada_id?: number | null
  bodega_asignada_nombre?: string
  bodega_asignada_tipo?: string
}

export type ProductoOpciones = {
  unidades: { code: string; name: string }[]
  clientes?: { id: number; nombre: string; codigo: string }[]
}

export type Page<T> = {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

export type LoginResponse = {
  access: string
  refresh: string
  user: User
  replaced_previous_session?: boolean
}

export type TakeoverPendingResponse = {
  status: "TAKEOVER_PENDING"
  request_id: string
  challenge_token: string
  expires_in: number
}

export type AlertaSeveridad = "critica" | "advertencia" | "info"

export type AlertaCategoria =
  | "inventario"
  | "vencimiento"
  | "temperatura"
  | "cxc"
  | "cxp"
  | "rutas"
  | "rrhh"
  | "seguridad"

export type AlertaSistemaItem = {
  id: number
  clave_unica: string
  categoria: AlertaCategoria
  categoria_label: string
  severidad: AlertaSeveridad
  severidad_label: string
  titulo: string
  mensaje: string
  referencia_tipo: string
  referencia_id: number | null
  enlace: string
  leida: boolean
  leida_en: string | null
  resuelta: boolean
  resuelta_en: string | null
  nota_resolucion: string
  metadata: Record<string, unknown>
  creada_en: string
  actualizada_en: string
}

export type AlertasResumen = {
  total_activas: number
  no_leidas: number
  criticas: number
  advertencias: number
  info: number
  por_categoria?: Record<string, number>
}

export type AlertasCentroResponse = {
  resumen: AlertasResumen
  alertas: AlertaSistemaItem[]
}

export type PermisoUbicacionItem = {
  id?: number
  ubicacion_id: number | null
  ubicacion_nombre?: string
  ubicacion_tipo?: string
  punto_venta_id: number | null
  punto_venta_nombre?: string
  puede_ver: boolean
  puede_operar: boolean
}

export type UbicacionMatrizItem = {
  id: number
  codigo: string
  nombre: string
  tipo: string
  tipo_label: string
  punto_venta_id: number | null
}

export type MatrizUbicacionesResponse = {
  ubicaciones: UbicacionMatrizItem[]
  puntos_venta: { id: number; code: string; name: string }[]
  usuarios: User[]
}

export type FormaPago = "efectivo" | "transferencia" | "deposito" | "voucher" | "cheque"

export type CuentaBancaria = {
  id: number
  nombre: string
  banco: string
  banco_label: string
  numero_cuenta: string
  moneda: "HNL" | "USD" | string
  cuenta_contable_id: number | null
  cuenta_contable_codigo: string
  cuenta_contable_nombre: string
  activa: boolean
  creado_en: string
}

export type CuentasBancariasListResponse = {
  cuentas: CuentaBancaria[]
  bancos: { code: string; label: string }[]
  monedas: { code: string; label: string }[]
}

export type DesgloseMedios = {
  efectivo: string
  transferencia: string
  deposito: string
  voucher: string
  cheque: string
  [key: string]: string
}

export type IngresoPorCuenta = {
  cuenta_bancaria_id: number | null
  nombre: string
  banco: string
  numero_cuenta: string
  total: string
  cantidad_pagos: number
}

export type MovimientoEstadoCuenta = {
  fecha: string
  tipo: "FAC" | "EFE" | "TRANSF" | "CHQ" | "DEP" | "VOU" | "NC" | string
  factura_id: number
  documento: string
  numero_recibo: string
  descripcion: string
  medio_pago: string
  banco: string
  cuenta_bancaria_id: number | null
  cuenta_bancaria_nombre: string
  referencia: string
  numero_cheque: string
  banco_emisor_cheque: string
  cargo: string
  abono: string
  saldo_acumulado: string
  estado_factura: "pagada" | "vencida" | "pendiente" | string
  fecha_vencimiento: string | null
  vencida: boolean
}

export type EstadoCuentaClienteResponse = {
  cliente: {
    id: number
    codigo: string
    nombre: string
    rtn: string
    telefono: string
    credito_habilitado: boolean
    limite_credito: string
    dias_credito: number
  }
  filtros: {
    desde: string | null
    hasta: string | null
    solo_pendientes: boolean
    vencidas: boolean
  }
  saldo_anterior: string
  saldo_actual: string
  total_facturas: number
  total_recibos: number
  total_cargos: string
  total_abonos: string
  monto_vencido: string
  movimientos: MovimientoEstadoCuenta[]
}

const RANK: Record<AccessLevel, number> = {
  none: 0,
  view: 1,
  own: 2,
  operate: 3,
  full: 4,
}

export function allows(level: AccessLevel | undefined, minimum: AccessLevel) {
  return RANK[level ?? "none"] >= RANK[minimum]
}
