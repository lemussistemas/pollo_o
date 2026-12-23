import { useCallback, useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Link, Navigate, useSearchParams } from "react-router-dom"

import { ApiError, api, resolverCodigoBarra } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { AsociarCodigoBarraModal, type ResolucionCodigoEncontrado } from "../components/AsociarCodigoBarraModal.tsx"
import { QuickGuideButton } from "../components/QuickGuideButton.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { useAuth } from "../auth/useAuth.ts"
import { SearchableSelect } from "../components/SearchableSelect.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import {
  EncargosGerenciaPanel,
  HistorialTransicionesPanel,
  SolicitudesCargaPanel,
} from "../components/WorkflowPanels.tsx"
import { SolicitudesProductosPanel } from "../components/SolicitudesProductosPanel.tsx"

type RutaCatalogo = {
  id: number
  codigo: string
  nombre: string
  descripcion: string
  activa: boolean
  vehiculos_asignados: { id: number; nombre: string }[]
  tiene_historial: boolean
}

type FlotaItem = {
  id: number
  codigo: string
  nombre: string
  tipo_label: string
  ruta_predeterminada: string
  ruta_predeterminada_label: string
  ruta_autorizada: string
  ruta_autorizada_label: string
  modalidad_jornada: string
  vendedor_id: number | null
  vendedor_nombre: string
  disponible: boolean
  estado_flota: string
  estado_flota_label: string
  estado_color: string
  carga_activa_id: number | null
  solicitud_activa_id: number | null
  hora_salida: string | null
  hora_regreso: string | null
  en_mantenimiento?: boolean
  motivo_mantenimiento?: string
  estado_desde?: string | null
  horas_en_estado?: number
  alerta_24h?: boolean
}

type CargaResumen = {
  id: number
  origen_pendiente?: "carga" | "solicitud"
  solicitud_id?: number
  codigo?: string
  vehiculo_id: number
  vehiculo_nombre: string
  ruta_label?: string
  ruta_autorizada?: string
  modalidad_label?: string
  vendedor_nombre: string
  fecha: string
  estado_operativo: string
  estado_label?: string
  estado_operativo_label?: string
  regreso_declarado_en?: string | null
  regreso_declarado_por_nombre?: string
  declaracion_regreso?: {
    observaciones?: string
    cerrado_por_gerencia?: boolean
    cerrado_por_nombre?: string
  } | null
  mantener_abierto_siguiente_dia?: boolean
  cierre_automatico?: boolean
  cierre_automatico_en?: string | null
  lineas_count: number
  total_cargado?: string
  total_sobrante?: string
  lineas: {
    id: number
    producto_nombre: string
    unidad: string
    lote: string
    cargado?: string
    cantidad?: string
    despachado: string
    vendido?: string
    sobrante?: string
  }[]
}

type AlertaDetenido = {
  vehiculo_id: number
  vehiculo_nombre: string
  estado_flota: string
  estado_flota_label: string
  horas_en_estado: number
  estado_desde?: string | null
}

type ChequeosData = {
  pendiente_salida: CargaResumen[]
  en_ruta: CargaResumen[]
  pendiente_regreso: CargaResumen[]
  flota: FlotaItem[]
  alertas_vehiculos_detenidos?: AlertaDetenido[]
  vendedores?: { id: number; nombre: string }[]
  ultimos_movimientos: CargaResumen[]
}

type DespachoPayload = {
  vehiculos: { id: number; nombre: string }[]
  puntos: { id: number; name: string }[]
  carga: {
    id: number
    vehiculo_nombre: string
    fecha: string
    lineas: {
      id: number
      producto_id?: number
      producto_codigo?: string
      codigo_barra?: string
      codigos_barra?: Array<string | { codigo: string }>
      producto_nombre: string
      unidad: string
      lote: string
      fecha_vencimiento: string | null
      cantidad?: string
      cargado?: string
      despachado: string
      pendiente: string
    }[]
  } | null
  despachos: {
    id: number
    punto: { id: number; name: string }
    lineas: { id: number; producto_nombre: string; unidad: string; lote: string; cantidad: string }[]
  }[]
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtQty(val: string | number, unidad: string) {
  const n = Number(val)
  return `${n.toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unidad === "libra" ? "LB" : "UN"}`
}

function fmtDateTime(val: string | null | undefined) {
  if (!val) return "—"
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

type TrasladoPuntoPayload = {
  ubicacion_actual_id: number
  origenes_bodega: { id: number; codigo: string; nombre: string; tipo: string }[]
  puntos: { id: number; code: string; name: string }[]
  existencias: {
    id: number
    producto_id: number
    producto_codigo: string
    codigo_barra?: string
    codigos_barra?: Array<string | { codigo: string }>
    producto_nombre: string
    unidad: string
    lote: string
    fecha_vencimiento: string | null
    cantidad: string
  }[]
  ultimos_traslados: {
    id: number
    fecha: string
    origen_nombre: string
    producto_nombre: string
    unidad: string
    lote: string
    cantidad: string
    usuario_nombre: string
    nota: string
  }[]
}

export function DispatchPage() {
  const { user, can } = useAuth()
  const [searchParams] = useSearchParams()
  const allowed = can("distribucion.despacho") || can("distribucion.carga") || can("inventario.ingreso")
  const canOperate = can("distribucion.despacho", "operate")
  const canDirectTransfer = canOperate || can("inventario.ingreso", "operate")
  const canApproveExit = can("distribucion.carga", "operate")
  const isGerencia = user?.role?.code === "admin" || user?.role?.code === "gerencia"

  const initialTab = searchParams.get("tab") === "puntos" ? "puntos" : "flota"
  const [tab, setTab] = useState<"flota" | "solicitudes" | "productos_especiales" | "encargos" | "puntos" | "historial">(initialTab)
  const [specialReqCount, setSpecialReqCount] = useState<number>(0)
  const [chequeos, setChequeos] = useState<ChequeosData | null>(null)
  const [despachoData, setDespachoData] = useState<DespachoPayload | null>(null)
  const [trasladoData, setTrasladoData] = useState<TrasladoPuntoPayload | null>(null)
  // Origen unificado: "ub-<id>" (Bodega Principal / Cuarto Frío) o "veh-<id>" (Camión)
  const [origenSel, setOrigenSel] = useState("")
  const [vehiculoId, setVehiculoId] = useState("")
  const [fecha, setFecha] = useState(() => getLocalDateISO())

  const [puntoId, setPuntoId] = useState(() => searchParams.get("punto") || "")
  const [lineaId, setLineaId] = useState("")
  const [existenciaId, setExistenciaId] = useState("")
  const [cantidad, setCantidad] = useState("")
  const [notaTraslado, setNotaTraslado] = useState("")

  const dispatchScanRef = useRef<HTMLInputElement>(null)
  const dispatchQtyRef = useRef<HTMLInputElement>(null)
  const [scanCode, setScanCode] = useState("")
  const [resolvingScan, setResolvingScan] = useState(false)
  const [scanFeedback, setScanFeedback] = useState("")
  const [unknownScanCode, setUnknownScanCode] = useState("")
  const [showAsociarModal, setShowAsociarModal] = useState(false)

  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // Gestión de rutas (solo Gerencia)
  const [rutas, setRutas] = useState<RutaCatalogo[]>([])
  const [showRutasModal, setShowRutasModal] = useState(false)
  const [nuevaRutaNombre, setNuevaRutaNombre] = useState("")
  const [nuevaRutaDesc, setNuevaRutaDesc] = useState("")
  const [rutaModalError, setRutaModalError] = useState("")
  const [rutaSaving, setRutaSaving] = useState(false)

  // Cierre de ruta desde Gerencia (envío directo a chequeo en recepción)
  const [closingCarga, setClosingCarga] = useState<CargaResumen | null>(null)
  const [cierreMotivo, setCierreMotivo] = useState("")

  const loadRutas = useCallback(async () => {
    const data = await api<RutaCatalogo[]>("/api/distribucion/rutas/")
    setRutas(data)
  }, [])

  const loadChequeos = useCallback(async () => {
    const data = await api<ChequeosData>("/api/distribucion/chequeos/")
    setChequeos(data)
    if (!vehiculoId && data.flota.length > 0) {
      const assigned = (user as { vehiculo_asignado?: number | null } | null)?.vehiculo_asignado
      const found = assigned ? data.flota.find((v) => v.id === assigned) : null
      setVehiculoId(String(found ? found.id : data.flota[0].id))
    }
  }, [vehiculoId])

  const loadDespacho = useCallback(async () => {
    if (!vehiculoId) return
    const params = new URLSearchParams({ vehiculo: vehiculoId, fecha })
    const data = await api<DespachoPayload>(`/api/distribucion/despachos/?${params.toString()}`)
    setDespachoData(data)
  }, [vehiculoId, fecha])

  const loadTrasladoBodega = useCallback(async (ubId?: string) => {
    const qs = ubId ? `?ubicacion_id=${ubId}` : ""
    const data = await api<TrasladoPuntoPayload>(`/api/bodega/traslado-punto/${qs}`)
    setTrasladoData(data)
    setOrigenSel((prev) => prev || `ub-${data.ubicacion_actual_id}`)
  }, [])

  useEffect(() => {
    if (!allowed) return
    void loadChequeos().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudieron cargar los chequeos."),
    )
    void loadRutas().catch(() => {})
    void loadTrasladoBodega().catch(() => {})
  }, [allowed, loadChequeos, loadRutas, loadTrasladoBodega])

  useEffect(() => {
    if (!allowed || !vehiculoId) return
    void loadDespacho().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el despacho."),
    )
  }, [allowed, vehiculoId, loadDespacho])

  useEffect(() => {
    if (!allowed) return
    if (origenSel.startsWith("ub-")) {
      void loadTrasladoBodega(origenSel.slice(3)).catch(() => {})
    } else if (origenSel.startsWith("veh-")) {
      setVehiculoId(origenSel.slice(4))
    }
  }, [allowed, origenSel, loadTrasladoBodega])

  const { sortedItems: sortedPendSalida, sortConfig: psSort, requestSort: sortPS } = useSortableData(
    chequeos?.pendiente_salida ?? [],
    { ruta: (c) => c.ruta_label || c.ruta_autorizada || "" },
  )
  const { sortedItems: sortedEnRuta, sortConfig: erSort, requestSort: sortER } = useSortableData(
    chequeos?.en_ruta ?? [],
    { ruta: (c) => c.ruta_label || "" },
  )
  const { sortedItems: sortedPendRegreso, sortConfig: prSort, requestSort: sortPR } = useSortableData(
    chequeos?.pendiente_regreso ?? [],
    { ruta: (c) => c.ruta_label || "" },
  )
  const { sortedItems: sortedTraslados, sortConfig: trSort, requestSort: sortTr } = useSortableData(
    trasladoData?.ultimos_traslados ?? [],
  )
  const { sortedItems: sortedCargaLineas, sortConfig: clSort, requestSort: sortCL } = useSortableData(
    despachoData?.carga?.lineas ?? [],
  )
  const flatDespachos = (despachoData?.despachos ?? []).flatMap((d) =>
    (d.lineas ?? []).map((l) => ({
      key: `${d.id}-${l.id}`,
      punto: d.punto.name,
      producto_nombre: l.producto_nombre,
      lote: l.lote,
      cantidad: l.cantidad,
      unidad: l.unidad,
    })),
  )
  const { sortedItems: sortedDespachos, sortConfig: despSort, requestSort: sortDesp } = useSortableData(flatDespachos)
  const { sortedItems: sortedRutas, sortConfig: rutSort, requestSort: sortRut } = useSortableData(rutas, {
    vehiculos: (r) => r.vehiculos_asignados.map((v) => v.nombre).join(", "),
  })

  if (!allowed) return <Navigate to="/" replace />

  async function onFinalizarRutaWeb(cargaItem: CargaResumen) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/cargas/${cargaItem.id}/finalizar-ruta/`, {
        method: "POST",
        body: JSON.stringify({
          observaciones: "Finalización declarada desde panel web.",
          origen: "web",
        }),
      })
      setSuccess(
        `Ruta finalizada para ${cargaItem.vehiculo_nombre}. Ahora aparece en "Pendiente de chequeo de carga al regresar" para validación física de bodega.`,
      )
      await Promise.all([loadChequeos(), loadDespacho()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo declarar la finalización de ruta.")
    } finally {
      setSaving(false)
    }
  }

  async function onConfirmCerrarGerencia() {
    if (!closingCarga) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/cargas/${closingCarga.id}/cerrar-gerencia/`, {
        method: "POST",
        body: JSON.stringify({
          motivo: cierreMotivo.trim(),
        }),
      })
      setSuccess(
        `Ruta terminada por Gerencia para ${closingCarga.vehiculo_nombre}. Ahora espera únicamente el chequeo físico de carga en recepción.`,
      )
      setClosingCarga(null)
      setCierreMotivo("")
      await Promise.all([loadChequeos(), loadDespacho()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo terminar la ruta desde Gerencia.")
    } finally {
      setSaving(false)
    }
  }

  async function onToggleMantenerAbierto(cargaItem: CargaResumen) {
    setSaving(true)
    setError("")
    setSuccess("")
    const nuevoValor = !cargaItem.mantener_abierto_siguiente_dia
    try {
      await api(`/api/distribucion/cargas/${cargaItem.id}/mantener-abierto/`, {
        method: "POST",
        body: JSON.stringify({ mantener_abierto_siguiente_dia: nuevoValor }),
      })
      setSuccess(
        nuevoValor
          ? `${cargaItem.vehiculo_nombre} marcado para mantenerse abierto al siguiente día (omitirá cierre automático).`
          : `${cargaItem.vehiculo_nombre} sujeto nuevamente a cierre automático de jornada.`,
      )
      await Promise.all([loadChequeos(), loadDespacho()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar la excepción de cierre automático.")
    } finally {
      setSaving(false)
    }
  }

  async function onApproveSalida(carga: CargaResumen) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      if (carga.origen_pendiente === "solicitud") {
        const solId = carga.solicitud_id ?? carga.id
        await api(`/api/distribucion/solicitudes/${solId}/chequear-salida/`, {
          method: "POST",
          body: JSON.stringify({}),
        })
      } else {
        await api(`/api/distribucion/cargas/${carga.id}/aprobar-salida/`, { method: "POST" })
      }
      setSuccess(`Chequeo de salida aprobado para ${carga.vehiculo_nombre} (${fmtDate(carga.fecha)}). El camión está en ruta.`)
      await Promise.all([loadChequeos(), loadDespacho()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo aprobar el chequeo de salida.")
    } finally {
      setSaving(false)
    }
  }

  async function onRestablecerVehiculo(vehId: number, nombre: string) {
    const motivo = window.prompt(
      `¿Restablecer ${nombre} a Disponible? Esto cancelará cualquier carga/solicitud pendiente y devolverá el inventario no despachado a Bodega Principal.\n\nMotivo:`,
      "Cancelación operativa",
    )
    if (motivo === null) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/vehiculos/${vehId}/restablecer/`, {
        method: "POST",
        body: JSON.stringify({ motivo }),
      })
      setSuccess(`${nombre} fue restablecido a Disponible.`)
      await Promise.all([loadChequeos(), loadDespacho()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo restablecer el vehículo.")
    } finally {
      setSaving(false)
    }
  }

  async function onToggleMantenimiento(vehId: number, activar: boolean, nombre: string) {
    let motivo = ""
    if (activar) {
      const input = window.prompt(
        `Motivo de mantenimiento / taller para ${nombre} (opcional):`,
        "Revisión mecánica en taller",
      )
      if (input === null) return
      motivo = input
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/vehiculos/${vehId}/mantenimiento/`, {
        method: "POST",
        body: JSON.stringify({ en_mantenimiento: activar, motivo }),
      })
      setSuccess(activar ? `${nombre} marcado En mantenimiento.` : `${nombre} liberado de mantenimiento.`)
      await Promise.all([loadChequeos(), loadDespacho()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cambiar el estado de mantenimiento.")
    } finally {
      setSaving(false)
    }
  }

  async function onChangeSeller(vehId: number, nuevoVendedorId: string) {
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/vehiculos/${vehId}/`, {
        method: "PATCH",
        body: JSON.stringify({ vendedor: nuevoVendedorId ? Number(nuevoVendedorId) : null }),
      })
      setSuccess("Vendedor asignado al camión actualizado por Gerencia.")
      await loadChequeos()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cambiar el vendedor del camión.")
    }
  }

  async function onChangeRoute(vehId: number, nuevaRuta: string) {
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/vehiculos/${vehId}/`, {
        method: "PATCH",
        body: JSON.stringify({ ruta_predeterminada: nuevaRuta }),
      })
      setSuccess("Ruta predeterminada del camión actualizada por Gerencia.")
      await loadChequeos()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cambiar la ruta.")
    }
  }

  async function onDirectTransfer(event?: FormEvent) {
    event?.preventDefault()
    if (!puntoId) {
      setError("Selecciona el punto de venta destino.")
      return
    }
    if (!existenciaId) {
      setError("Selecciona un producto disponible en origen.")
      return
    }
    if (!cantidad.trim() || !Number.isFinite(Number(cantidad)) || Number(cantidad) <= 0) {
      setError("Ingresa una cantidad a trasladar mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{
        punto_nombre: string
        producto_nombre: string
        cantidad_trasladada: string
      }>("/api/bodega/traslado-punto/", {
        method: "POST",
        body: JSON.stringify({
          existencia_id: Number(existenciaId),
          punto_id: Number(puntoId),
          cantidad,
          nota: notaTraslado,
        }),
      })
      setCantidad("")
      setExistenciaId("")
      setNotaTraslado("")
      setScanFeedback("")
      setSuccess(
        `Traslado directo completado: ${res.producto_nombre} (${res.cantidad_trasladada}) enviado a ${res.punto_nombre}. Ya está listo para facturar.`,
      )
      await loadTrasladoBodega(origenSel.startsWith("ub-") ? origenSel.slice(3) : undefined)
      window.setTimeout(() => {
        dispatchScanRef.current?.focus()
      }, 0)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo realizar el traslado directo.")
    } finally {
      setSaving(false)
    }
  }

  async function onDispatch(event?: FormEvent) {
    event?.preventDefault()
    if (!despachoData?.carga) return
    if (!puntoId) {
      setError("Selecciona el punto de venta destino.")
      return
    }
    if (!lineaId) {
      setError("Selecciona el producto sobrante en camión.")
      return
    }
    if (!cantidad.trim() || !Number.isFinite(Number(cantidad)) || Number(cantidad) <= 0) {
      setError("Ingresa una cantidad a enviar mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const updated = await api<DespachoPayload>("/api/distribucion/despachos/", {
        method: "POST",
        body: JSON.stringify({
          carga_id: despachoData.carga.id,
          punto_id: Number(puntoId),
          linea_id: Number(lineaId),
          cantidad,
        }),
      })
      setDespachoData(updated)
      setCantidad("")
      setLineaId("")
      setScanFeedback("")
      setSuccess("Mercadería enviada al punto de venta correctamente.")
      await loadChequeos()
      window.setTimeout(() => {
        dispatchScanRef.current?.focus()
      }, 0)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el despacho.")
    } finally {
      setSaving(false)
    }
  }

  function formatScanQty(val: number): string {
    return String(Math.round(val * 1000) / 1000)
  }

  function applyDispatchResolvedScan(res: ResolucionCodigoEncontrado) {
    const prod = res.producto
    const delta =
      res.tipo_match === "peso_variable"
        ? Number(res.peso_detectado || "0") || 0
        : Number(res.factor_conversion || "1") || 1

    if (origenSel.startsWith("ub-")) {
      const exList = (trasladoData?.existencias ?? []).filter((ex) => ex.producto_id === prod.id)
      if (exList.length === 0) {
        setError(`"${prod.nombre}" no tiene existencias disponibles en el origen seleccionado.`)
        setScanFeedback("")
        setUnknownScanCode("")
        return
      }
      const match = exList.find((ex) => Number(ex.cantidad) >= delta) ?? exList[0]
      const nextId = String(match.id)
      const sameItem = existenciaId === nextId
      setExistenciaId(nextId)
      setCantidad((prev) => formatScanQty((sameItem ? Number(prev) || 0 : 0) + delta))
      setError("")
      setUnknownScanCode("")
      setScanFeedback(
        res.tipo_match === "peso_variable"
          ? `${prod.nombre}: +${formatScanQty(delta)} (${res.regla_nombre || "peso variable"})`
          : `${prod.nombre} (${res.tipo_empaque}): +${formatScanQty(delta)}`,
      )
      window.setTimeout(() => dispatchQtyRef.current?.focus(), 0)
      return
    }

    const lines = (despachoData?.carga?.lineas ?? []).filter((l) => Number(l.pendiente) > 0)
    const prodNameLower = prod.nombre.trim().toLowerCase()
    const lineCandidates = lines.filter(
      (l) =>
        (l.producto_id !== undefined && l.producto_id === prod.id) ||
        l.producto_nombre.trim().toLowerCase() === prodNameLower,
    )
    if (lineCandidates.length === 0) {
      setError(`"${prod.nombre}" no tiene sobrante disponible en este camión.`)
      setScanFeedback("")
      setUnknownScanCode("")
      return
    }
    const match = lineCandidates.find((l) => Number(l.pendiente) >= delta) ?? lineCandidates[0]
    const nextId = String(match.id)
    const sameLine = lineaId === nextId
    setLineaId(nextId)
    setCantidad((prev) => formatScanQty((sameLine ? Number(prev) || 0 : 0) + delta))
    setError("")
    setUnknownScanCode("")
    setScanFeedback(
      res.tipo_match === "peso_variable"
        ? `${prod.nombre}: +${formatScanQty(delta)} (${res.regla_nombre || "peso variable"})`
        : `${prod.nombre} (${res.tipo_empaque}): +${formatScanQty(delta)}`,
    )
    window.setTimeout(() => dispatchQtyRef.current?.focus(), 0)
  }

  async function handleDispatchBarcodeEnter() {
    const code = scanCode.trim()
    if (!code || resolvingScan) return
    setScanCode("")
    setResolvingScan(true)
    setScanFeedback("")
    setUnknownScanCode("")
    try {
      const res = await resolverCodigoBarra(code)
      if (res.encontrado) {
        applyDispatchResolvedScan(res)
      } else {
        setError("")
        setUnknownScanCode(code)
        window.setTimeout(() => dispatchScanRef.current?.focus(), 0)
      }
    } catch {
      const lower = code.toLowerCase()
      if (origenSel.startsWith("ub-")) {
        const match = (trasladoData?.existencias ?? []).find(
          (ex) =>
            (ex.producto_codigo || "").toLowerCase() === lower ||
            (ex.codigo_barra || "").toLowerCase() === lower ||
            (ex.codigos_barra ?? []).some((cb) => (typeof cb === "string" ? cb : cb.codigo).toLowerCase() === lower),
        )
        if (match) {
          const nextId = String(match.id)
          const sameItem = existenciaId === nextId
          setExistenciaId(nextId)
          setCantidad((prev) => formatScanQty((sameItem ? Number(prev) || 0 : 0) + 1))
          setError("")
          setScanFeedback(`${match.producto_nombre}: +1`)
          window.setTimeout(() => dispatchQtyRef.current?.focus(), 0)
        } else {
          setUnknownScanCode(code)
          window.setTimeout(() => dispatchScanRef.current?.focus(), 0)
        }
      } else {
        const lines = (despachoData?.carga?.lineas ?? []).filter((l) => Number(l.pendiente) > 0)
        const match = lines.find(
          (l) =>
            (l.producto_codigo || "").toLowerCase() === lower ||
            (l.codigo_barra || "").toLowerCase() === lower ||
            (l.codigos_barra ?? []).some((cb) => (typeof cb === "string" ? cb : cb.codigo).toLowerCase() === lower),
        )
        if (match) {
          const nextId = String(match.id)
          const sameLine = lineaId === nextId
          setLineaId(nextId)
          setCantidad((prev) => formatScanQty((sameLine ? Number(prev) || 0 : 0) + 1))
          setError("")
          setScanFeedback(`${match.producto_nombre}: +1`)
          window.setTimeout(() => dispatchQtyRef.current?.focus(), 0)
        } else {
          setUnknownScanCode(code)
          window.setTimeout(() => dispatchScanRef.current?.focus(), 0)
        }
      }
    } finally {
      setResolvingScan(false)
    }
  }

  const carga = despachoData?.carga
  const availableLines = carga?.lineas.filter((l) => Number(l.pendiente) > 0) ?? []
  const selectedExistencia = trasladoData?.existencias.find((ex) => String(ex.id) === existenciaId) ?? null

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Distribución y chequeo de camiones</p>
          <h1>Despacho y control de cargas</h1>
          <p className="lede">
            Cada camión pasa por chequeo de bodega antes de salir y al regresar. El sobrante que no se entrega siempre se descarga en bodega y deja el camión disponible.
          </p>
        </div>
        <div className="actions">
          <QuickGuideButton screen="despacho" />
        </div>
      </header>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <div className="tabs-bar" style={{ marginBottom: "1rem" }}>
        <button
          type="button"
          className={tab === "flota" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("flota")}
        >
          Flota y Chequeos ({(chequeos?.pendiente_salida.length ?? 0) + (chequeos?.pendiente_regreso.length ?? 0)})
        </button>
        <button
          type="button"
          className={tab === "solicitudes" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("solicitudes")}
        >
          Solicitudes de carga
        </button>
        <button
          type="button"
          className={tab === "productos_especiales" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("productos_especiales")}
        >
          Productos solicitados{specialReqCount > 0 ? ` (${specialReqCount})` : ""}
        </button>
        <button
          type="button"
          className={tab === "encargos" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("encargos")}
        >
          Encargos de Gerencia
        </button>
        <button
          type="button"
          className={tab === "puntos" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("puntos")}
        >
          Despacho a puntos
        </button>
        <button
          type="button"
          className={tab === "historial" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("historial")}
        >
          Historial
        </button>
      </div>

      {tab === "solicitudes" ? <SolicitudesCargaPanel onUpdated={loadChequeos} /> : null}
      {tab === "productos_especiales" ? <SolicitudesProductosPanel onCountChange={setSpecialReqCount} /> : null}
      {tab === "encargos" ? <EncargosGerenciaPanel onUpdated={loadChequeos} /> : null}
      {tab === "historial" ? <HistorialTransicionesPanel /> : null}

      {tab === "flota" ? (
        <>
          {/* Estado único de toda la flota */}
          {chequeos ? (
            <section className="panel">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                <h2 style={{ margin: 0 }}>Estado actual de la flota y rutas autorizadas</h2>
                {isGerencia ? (
                  <button
                    type="button"
                    className="button button-quiet"
                    onClick={() => {
                      setRutaModalError("")
                      setShowRutasModal(true)
                      void loadRutas()
                    }}
                  >
                    + Gestionar rutas
                  </button>
                ) : null}
              </div>
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Cada vehículo muestra un único estado operativo sin contradicciones. Al finalizar ruta desde Android o web pasa a chequeo físico de regreso y solo vuelve a Disponible cuando Bodega cierra su descarga.
              </p>
              <div className="kpi-strip">
                {isGerencia && (chequeos.alertas_vehiculos_detenidos?.length ?? 0) > 0 ? (
                  <div
                    className="notice"
                    role="alert"
                    style={{
                      gridColumn: "1 / -1",
                      background: "rgba(220, 38, 38, 0.1)",
                      borderColor: "#dc2626",
                    }}
                  >
                    <strong>Alerta prioritaria: Vehículos detenidos (+24 horas)</strong>
                    <div style={{ display: "grid", gap: "0.5rem", marginTop: "0.5rem" }}>
                      {chequeos.alertas_vehiculos_detenidos!.map((a) => (
                        <div
                          key={a.vehiculo_id}
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            gap: "0.5rem",
                            flexWrap: "wrap",
                          }}
                        >
                          <span>
                            <strong>{a.vehiculo_nombre ?? "-"}</strong> lleva <strong>{Number(a.horas_en_estado ?? 0).toFixed(1)} horas</strong>{" "}
                            en estado <em>{a.estado_flota_label}</em>.
                          </span>
                          <div style={{ display: "flex", gap: "0.4rem" }}>
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onRestablecerVehiculo(a.vehiculo_id, a.vehiculo_nombre)}
                            >
                              Restablecer a Disponible
                            </button>
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onToggleMantenimiento(a.vehiculo_id, true, a.vehiculo_nombre)}
                            >
                              Pasar a En mantenimiento
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
                {chequeos.flota.map((v) => (
                  <div
                    key={v.id}
                    className={
                      v.disponible
                        ? "kpi-box"
                        : v.estado_color === "amber" || v.estado_color === "yellow"
                          ? "kpi-box kpi-gold"
                          : "kpi-box kpi-red"
                    }
                  >
                    <p className="kpi-label">{v.nombre}</p>
                    <div style={{ margin: "0.35rem 0", display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                      <span
                        className={
                          v.disponible
                            ? "badge-pill badge-ok"
                            : v.en_mantenimiento
                              ? "badge-pill badge-muted"
                              : v.estado_color === "amber" || v.estado_color === "yellow"
                                ? "badge-pill badge-warn"
                                : "badge-pill badge-info"
                        }
                      >
                        {v.estado_flota_label}
                      </span>
                      {v.alerta_24h && !v.en_mantenimiento ? (
                        <span className="badge-pill" style={{ background: "#dc2626", color: "#fff" }}>
                          +{Math.floor(v.horas_en_estado ?? 24)}h detenido
                        </span>
                      ) : null}
                    </div>
                    {v.en_mantenimiento && v.motivo_mantenimiento ? (
                      <p className="perm-help" style={{ color: "#b45309" }}>
                        Taller / Motivo: {v.motivo_mantenimiento}
                      </p>
                    ) : null}
                    <p className="perm-help">Ruta autorizada: <strong>{v.ruta_autorizada_label}</strong></p>
                    {v.hora_salida ? <p className="perm-help">Salida: {fmtDateTime(v.hora_salida)}</p> : null}
                    {v.hora_regreso ? <p className="perm-help">Regreso declarado: {fmtDateTime(v.hora_regreso)}</p> : null}
                    {isGerencia ? (
                      <>
                        <label style={{ marginTop: "0.4rem", display: "block" }}>
                          <span className="perm-help">Vendedor asignado</span>
                          <select
                            value={v.vendedor_id ? String(v.vendedor_id) : ""}
                            onChange={(e) => void onChangeSeller(v.id, e.target.value)}
                          >
                            <option value="">Sin asignar</option>
                            {(chequeos.vendedores ?? []).map((s) => (
                              <option key={s.id} value={s.id}>
                                {s.nombre}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label style={{ marginTop: "0.35rem", display: "block" }}>
                          <span className="perm-help">Ruta predeterminada</span>
                          <select
                            value={v.ruta_predeterminada}
                            onChange={(e) => void onChangeRoute(v.id, e.target.value)}
                          >
                            {rutas.length === 0 ? (
                              <option value={v.ruta_predeterminada}>{v.ruta_predeterminada_label || v.ruta_predeterminada}</option>
                            ) : (
                              <>
                                {!rutas.some((r) => r.codigo === v.ruta_predeterminada) && v.ruta_predeterminada ? (
                                  <option value={v.ruta_predeterminada}>{v.ruta_predeterminada_label || v.ruta_predeterminada}</option>
                                ) : null}
                                {rutas.map((r) => (
                                  <option key={r.codigo} value={r.codigo}>
                                    {r.nombre}
                                  </option>
                                ))}
                              </>
                            )}
                          </select>
                        </label>
                        <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", marginTop: "0.5rem" }}>
                          <button
                            type="button"
                            className="button button-quiet"
                            disabled={saving}
                            onClick={() => void onToggleMantenimiento(v.id, !v.en_mantenimiento, v.nombre)}
                          >
                            {v.en_mantenimiento ? "Salir de mantenimiento" : "En mantenimiento"}
                          </button>
                          {!v.disponible && !v.en_mantenimiento ? (
                            <button
                              type="button"
                              className="button button-danger"
                              disabled={saving}
                              onClick={() => void onRestablecerVehiculo(v.id, v.nombre)}
                            >
                              Restablecer a Disponible
                            </button>
                          ) : null}
                        </div>
                      </>
                    ) : (
                      <p className="perm-help">Vendedor: {v.vendedor_nombre}</p>
                    )}
                  </div>
                ))}
              </div>
            </section>
          ) : null}

          {/* Tabla 1: Pendiente de chequeo de carga antes de salir */}
          <section className="panel">
            <h2>1. Pendiente de chequeo de carga antes de salir ({chequeos?.pendiente_salida.length ?? 0})</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Personal de bodega verifica físicamente el producto cargado y aprueba la salida del camión.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={psSort} onSort={sortPS} />
                    <SortableTh label="Camión" sortKey="vehiculo_nombre" sortConfig={psSort} onSort={sortPS} />
                    <SortableTh label="Ruta" sortKey="ruta" sortConfig={psSort} onSort={sortPS} />
                    <SortableTh label="Vendedor" sortKey="vendedor_nombre" sortConfig={psSort} onSort={sortPS} />
                    <th>Productos cargados</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {!chequeos || sortedPendSalida.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay camiones pendientes de chequeo antes de salir.</td>
                    </tr>
                  ) : (
                    sortedPendSalida.map((c, idx) => (
                      <tr key={`${c.origen_pendiente ?? "carga"}-${c.id}`}>
                        <td className="muted">{idx + 1}</td>
                        <td>{fmtDate(c.fecha)}</td>
                        <td>
                          <strong>{c.vehiculo_nombre}</strong>
                        </td>
                        <td>{c.ruta_label || c.ruta_autorizada || "—"}</td>
                        <td>{c.vendedor_nombre}</td>
                        <td>
                          {(c.lineas ?? []).map((l) => (
                            <div key={l.id} className="perm-help">
                              {l.producto_nombre} ({fmtQty(l.cargado ?? l.cantidad ?? "0", l.unidad)})
                            </div>
                          ))}
                        </td>
                        <td>
                          {canApproveExit ? (
                            <button
                              type="button"
                              className="button"
                              disabled={saving}
                              onClick={() => void onApproveSalida(c)}
                            >
                              Aprobar salida
                            </button>
                          ) : (
                            <span className="badge-pill badge-warn">Esperando bodega</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Tabla 2: Vehículos actualmente en ruta */}
          <section className="panel">
            <h2>2. Vehículos en ruta ({chequeos?.en_ruta.length ?? 0})</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Camiones despachados que aún están trabajando su ruta. Cuando el vendedor presiona "Finalizar ruta" en Android (o aquí), pasan a chequeo físico de regreso.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={erSort} onSort={sortER} />
                    <SortableTh label="Camión" sortKey="vehiculo_nombre" sortConfig={erSort} onSort={sortER} />
                    <SortableTh label="Ruta / Modalidad" sortKey="ruta" sortConfig={erSort} onSort={sortER} />
                    <SortableTh label="Vendedor" sortKey="vendedor_nombre" sortConfig={erSort} onSort={sortER} />
                    <th>Sobrante actual en camión</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {!chequeos || sortedEnRuta.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay camiones activos en ruta en este momento.</td>
                    </tr>
                  ) : (
                    sortedEnRuta.map((c, idx) => (
                      <tr key={c.id}>
                        <td className="muted">{idx + 1}</td>
                        <td>{fmtDate(c.fecha)}</td>
                        <td><strong>{c.vehiculo_nombre}</strong></td>
                        <td>
                          <div>{c.ruta_label}</div>
                          {c.modalidad_label ? <div className="perm-help">{c.modalidad_label}</div> : null}
                        </td>
                        <td>{c.vendedor_nombre}</td>
                        <td>
                          {(c.lineas ?? []).map((l) => (
                            <div key={l.id} className="perm-help">
                              {l.producto_nombre}: <strong>{fmtQty(l.sobrante ?? "0", l.unidad)}</strong> sobrante
                            </div>
                          ))}
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                            {isGerencia ? (
                              <button
                                type="button"
                                className="button"
                                disabled={saving}
                                onClick={() => {
                                  setClosingCarga(c)
                                  setCierreMotivo("")
                                }}
                              >
                                Terminar Ruta (Enviar a Recepción)
                              </button>
                            ) : null}
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onFinalizarRutaWeb(c)}
                            >
                              Declarar fin de ruta
                            </button>
                            <button
                              type="button"
                              className={c.mantener_abierto_siguiente_dia ? "button" : "button button-quiet"}
                              disabled={saving}
                              onClick={() => void onToggleMantenerAbierto(c)}
                              title="Si está activo, el cierre automático de medianoche omitirá esta ruta."
                            >
                              {c.mantener_abierto_siguiente_dia ? "Excepción: Mantener abierto" : "Mantener abierto mañana"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* Tabla 3: Pendiente de chequeo de carga al regresar */}
          <section className="panel">
            <h2>3. Pendiente de chequeo de carga al regresar ({chequeos?.pendiente_regreso.length ?? 0})</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Rutas finalizadas por el vendedor (desde Android o web). Bodega debe verificar físicamente el sobrante/dañado para cerrar la carga y liberar el camión a Disponible.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={prSort} onSort={sortPR} />
                    <SortableTh label="Camión" sortKey="vehiculo_nombre" sortConfig={prSort} onSort={sortPR} />
                    <SortableTh label="Ruta / Regreso declarado" sortKey="ruta" sortConfig={prSort} onSort={sortPR} />
                    <SortableTh label="Vendedor" sortKey="vendedor_nombre" sortConfig={prSort} onSort={sortPR} />
                    <th>Sobrante esperado en camión</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {!chequeos || sortedPendRegreso.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay camiones esperando chequeo físico de regreso.</td>
                    </tr>
                  ) : (
                    sortedPendRegreso.map((c, idx) => (
                      <tr key={c.id}>
                        <td className="muted">{idx + 1}</td>
                        <td>{fmtDate(c.fecha)}</td>
                        <td>
                          <strong>{c.vehiculo_nombre}</strong>
                        </td>
                        <td>
                          <div>{c.ruta_label}</div>
                          {c.declaracion_regreso?.cerrado_por_gerencia ? (
                            <span
                              className="badge-pill badge-warn"
                              style={{ marginTop: "0.2rem", display: "inline-block" }}
                            >
                              Terminada por Gerencia
                              {c.regreso_declarado_por_nombre || c.declaracion_regreso?.cerrado_por_nombre
                                ? ` · ${c.regreso_declarado_por_nombre || c.declaracion_regreso?.cerrado_por_nombre}`
                                : ""}
                            </span>
                          ) : null}
                          {c.cierre_automatico ? (
                            <span className="badge-pill badge-warn" style={{ marginTop: "0.2rem", display: "inline-block" }}>
                              Cierre automático · Pendiente confirmación
                            </span>
                          ) : null}
                          {c.regreso_declarado_en ? (
                            <div className="perm-help">Declarado: {fmtDateTime(c.regreso_declarado_en)}</div>
                          ) : null}
                          {c.declaracion_regreso?.observaciones ? (
                            <div className="perm-help">Obs: {c.declaracion_regreso.observaciones}</div>
                          ) : null}
                        </td>
                        <td>{c.vendedor_nombre}</td>
                        <td>
                          {(c.lineas ?? []).map((l) => (
                            <div key={l.id} className="perm-help">
                              {l.producto_nombre}:{" "}
                              <strong style={Number(l.sobrante) < 0 ? { color: "#b91c1c" } : undefined}>
                                {Number(l.sobrante ?? "0") < 0 ? `0 ${l.unidad === "libra" ? "LB" : "UN"} (desfase offline)` : `${fmtQty(l.sobrante ?? "0", l.unidad)} sobrante`}
                              </strong>
                            </div>
                          ))}
                        </td>
                        <td>
                          <Link
                            to={`/regreso?vehiculo=${c.vehiculo_id}&fecha=${c.fecha}`}
                            className="button"
                          >
                            {c.cierre_automatico ? "Confirmar regreso y revisar carga" : "Chequear regreso"}
                          </Link>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : null}

      {tab === "puntos" ? (
      <section className="panel">
        <h2>Despacho y traslado directo a Puntos de Venta</h2>
        <p className="perm-help" style={{ marginBottom: "0.85rem" }}>
          Elige <strong>Bodega Principal</strong> o <strong>Cuarto Frío</strong> para trasladar producto directamente a un Punto de Venta en un solo paso, o selecciona un <strong>Vehículo</strong> para despachar desde un camión.
        </p>
        <div className="filter-grid" style={{ marginBottom: "1rem" }}>
          <label>
            Origen (Bodega, Cuarto Frío o Vehículo) *
            <select
              value={origenSel}
              onChange={(e) => {
                setOrigenSel(e.target.value)
                setExistenciaId("")
                setLineaId("")
                setCantidad("")
              }}
            >
              <optgroup label="Ubicaciones de Bodega (Traslado directo)">
                {(trasladoData?.origenes_bodega ?? []).map((u) => (
                  <option key={`ub-${u.id}`} value={`ub-${u.id}`}>
                    {u.nombre}
                  </option>
                ))}
              </optgroup>
              <optgroup label="Vehículos en distribución">
                {(chequeos?.flota ?? []).map((v) => (
                  <option key={`veh-${v.id}`} value={`veh-${v.id}`}>
                    {v.nombre} ({v.ruta_predeterminada_label})
                  </option>
                ))}
              </optgroup>
            </select>
          </label>
          {origenSel.startsWith("veh-") ? (
            <label>
              Fecha de la carga
              <input type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
            </label>
          ) : null}
        </div>

        {origenSel.startsWith("ub-") ? (
          <div className="stack">
            {canDirectTransfer ? (
              <form className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-3 items-end" onSubmit={onDirectTransfer} noValidate>
                <div className="min-w-0 lg:col-span-12" style={{ gridColumn: "1 / -1" }}>
                  <label style={{ display: "block", fontSize: "0.85rem", fontWeight: 600 }}>
                    Escanear código de barras (Enter)
                    <input
                      ref={dispatchScanRef}
                      value={scanCode}
                      onChange={(e) => setScanCode(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key !== "Enter") return
                        e.preventDefault()
                        e.stopPropagation()
                        void handleDispatchBarcodeEnter()
                      }}
                      placeholder={resolvingScan ? "Buscando código…" : "Escanea código de barras y presiona Enter…"}
                      autoComplete="off"
                    />
                  </label>
                  {scanFeedback ? (
                    <p style={{ margin: "0.3rem 0 0", fontSize: "0.82rem", color: "#15803d", fontWeight: 600 }}>
                      ✓ {scanFeedback} (presiona Enter en Cantidad para confirmar)
                    </p>
                  ) : null}
                  {unknownScanCode ? (
                    <div
                      role="status"
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "0.5rem",
                        flexWrap: "wrap",
                        marginTop: "0.4rem",
                        padding: "0.45rem 0.65rem",
                        borderRadius: 8,
                        background: "#fffbeb",
                        border: "1px solid #f59e0b",
                        color: "#92400e",
                        fontSize: "0.84rem",
                      }}
                    >
                      <span>
                        Código <strong>{unknownScanCode}</strong> no encontrado.
                      </span>
                      <button
                        type="button"
                        className="button button-quiet button-sm"
                        onClick={() => setShowAsociarModal(true)}
                      >
                        Asociar código a un producto
                      </button>
                    </div>
                  ) : null}
                </div>
                <label className="min-w-0 lg:col-span-3">
                  Punto de venta destino *
                  <select className="w-full max-w-full min-w-0 truncate" value={puntoId} onChange={(e) => setPuntoId(e.target.value)} required>
                    <option value="">Elige un punto de venta…</option>
                    {(trasladoData?.puntos ?? []).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="min-w-0 lg:col-span-4">
                  Producto disponible en origen *
                  <SearchableSelect
                    value={existenciaId}
                    onChange={(val) => setExistenciaId(val)}
                    placeholder="Elige un producto…"
                    searchPlaceholder="Buscar por nombre, código o código de barras…"
                    options={(trasladoData?.existencias ?? []).map((ex) => ({
                      value: String(ex.id),
                      label: ex.producto_nombre,
                      sublabel: `${ex.lote ? `Lote ${ex.lote} · ` : ""}Disp: ${fmtQty(ex.cantidad, ex.unidad)}`,
                      keywords: `${ex.producto_codigo ?? ""} ${ex.codigo_barra ?? ""} ${(ex.codigos_barra ?? [])
                        .map((cb) => (typeof cb === "string" ? cb : cb.codigo))
                        .join(" ")}`,
                    }))}
                  />
                </label>
                <label className="min-w-0 lg:col-span-2">
                  Cantidad a trasladar *
                  <SmartNumberInput
                    ref={dispatchQtyRef}
                    decimals={3}
                    min={0.001}
                    max={selectedExistencia ? Number(selectedExistencia.cantidad) : undefined}
                    value={cantidad}
                    onChange={setCantidad}
                    onEnter={() => void onDirectTransfer()}
                    placeholder="0"
                    required
                  />
                </label>
                <label>
                  Observación (opcional)
                  <input
                    value={notaTraslado}
                    onChange={(e) => setNotaTraslado(e.target.value)}
                    placeholder="Ej. Reposición sala de ventas"
                  />
                </label>
                <div style={{ display: "flex", alignItems: "flex-end" }}>
                  <button
                    type="submit"
                    className="button"
                    disabled={saving || !trasladoData || trasladoData.existencias.length === 0}
                  >
                    {saving ? "Trasladando…" : "Trasladar directo al punto"}
                  </button>
                </div>
              </form>
            ) : null}
            {trasladoData && trasladoData.existencias.length === 0 ? (
              <p className="perm-help">No hay existencias disponibles en la ubicación de bodega seleccionada.</p>
            ) : null}

            <div>
              <h3 style={{ marginBottom: "0.5rem" }}>Últimos traslados directos registrados (Kárdex)</h3>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>#</th>
                      <SortableTh label="Fecha" sortKey="fecha" sortConfig={trSort} onSort={sortTr} />
                      <SortableTh label="Origen" sortKey="origen_nombre" sortConfig={trSort} onSort={sortTr} />
                      <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={trSort} onSort={sortTr} />
                      <SortableTh label="Lote" sortKey="lote" sortConfig={trSort} onSort={sortTr} />
                      <SortableTh label="Cantidad" sortKey="cantidad" sortConfig={trSort} onSort={sortTr} align="right" />
                      <SortableTh label="Despachado por" sortKey="usuario_nombre" sortConfig={trSort} onSort={sortTr} />
                      <SortableTh label="Detalle" sortKey="nota" sortConfig={trSort} onSort={sortTr} />
                    </tr>
                  </thead>
                  <tbody>
                    {!trasladoData || sortedTraslados.length === 0 ? (
                      <tr>
                        <td colSpan={8}>Aún no hay traslados directos registrados.</td>
                      </tr>
                    ) : (
                      sortedTraslados.map((t, idx) => (
                        <tr key={t.id}>
                          <td className="muted">{idx + 1}</td>
                          <td>{fmtDateTime(t.fecha)}</td>
                          <td><span className="badge-pill badge-info">{t.origen_nombre}</span></td>
                          <td><strong>{t.producto_nombre}</strong></td>
                          <td>{t.lote || "—"}</td>
                          <td className="num"><strong>{fmtQty(t.cantidad, t.unidad)}</strong></td>
                          <td>{t.usuario_nombre || "—"}</td>
                          <td>{t.nota || "—"}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : carga ? (
          <div className="stack">
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={clSort} onSort={sortCL} />
                    <SortableTh label="Lote / Vence" sortKey="lote" sortConfig={clSort} onSort={sortCL} />
                    <SortableTh label="Cargado" sortKey="cantidad" sortConfig={clSort} onSort={sortCL} align="right" />
                    <SortableTh label="Despachado" sortKey="despachado" sortConfig={clSort} onSort={sortCL} align="right" />
                    <SortableTh label="Sobrante en camión" sortKey="pendiente" sortConfig={clSort} onSort={sortCL} align="right" />
                  </tr>
                </thead>
                <tbody>
                  {sortedCargaLineas.map((l) => (
                    <tr key={l.id}>
                      <td>
                        <strong>{l.producto_nombre}</strong>
                      </td>
                      <td>
                        {l.lote || "—"}
                        {l.fecha_vencimiento ? <div className="perm-help">Vence {fmtDate(l.fecha_vencimiento)}</div> : null}
                      </td>
                      <td className="num">{fmtQty(l.cantidad ?? l.cargado ?? 0, l.unidad)}</td>
                      <td className="num">{fmtQty(l.despachado, l.unidad)}</td>
                      <td className="num">
                        <strong>{fmtQty(l.pendiente, l.unidad)}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {canOperate && availableLines.length > 0 ? (
              <form className="filter-grid" onSubmit={onDispatch} noValidate>
                <div style={{ gridColumn: "1 / -1" }}>
                  <label style={{ display: "block", fontSize: "0.85rem", fontWeight: 600 }}>
                    Escanear código de barras (Enter)
                    <input
                      ref={dispatchScanRef}
                      value={scanCode}
                      onChange={(e) => setScanCode(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key !== "Enter") return
                        e.preventDefault()
                        e.stopPropagation()
                        void handleDispatchBarcodeEnter()
                      }}
                      placeholder={resolvingScan ? "Buscando código…" : "Escanea código de barras y presiona Enter…"}
                      autoComplete="off"
                    />
                  </label>
                  {scanFeedback ? (
                    <p style={{ margin: "0.3rem 0 0", fontSize: "0.82rem", color: "#15803d", fontWeight: 600 }}>
                      ✓ {scanFeedback} (presiona Enter en Cantidad para confirmar)
                    </p>
                  ) : null}
                  {unknownScanCode ? (
                    <div
                      role="status"
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "0.5rem",
                        flexWrap: "wrap",
                        marginTop: "0.4rem",
                        padding: "0.45rem 0.65rem",
                        borderRadius: 8,
                        background: "#fffbeb",
                        border: "1px solid #f59e0b",
                        color: "#92400e",
                        fontSize: "0.84rem",
                      }}
                    >
                      <span>
                        Código <strong>{unknownScanCode}</strong> no encontrado.
                      </span>
                      <button
                        type="button"
                        className="button button-quiet button-sm"
                        onClick={() => setShowAsociarModal(true)}
                      >
                        Asociar código a un producto
                      </button>
                    </div>
                  ) : null}
                </div>
                <label>
                  Punto de venta destino *
                  <select value={puntoId} onChange={(e) => setPuntoId(e.target.value)} required>
                    <option value="">Elige un punto…</option>
                    {despachoData?.puntos.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Producto sobrante en camión *
                  <SearchableSelect
                    value={lineaId}
                    onChange={setLineaId}
                    placeholder="Elige un producto…"
                    searchPlaceholder="Buscar por nombre, código o código de barras…"
                    options={availableLines.map((l) => ({
                      value: String(l.id),
                      label: l.producto_nombre,
                      sublabel: `Sobrante: ${fmtQty(l.pendiente, l.unidad)}`,
                      keywords: `${l.producto_codigo ?? ""} ${l.codigo_barra ?? ""} ${(l.codigos_barra ?? [])
                        .map((cb) => (typeof cb === "string" ? cb : cb.codigo))
                        .join(" ")}`,
                    }))}
                  />
                </label>
                <label>
                  Cantidad a enviar *
                  <SmartNumberInput
                    ref={dispatchQtyRef}
                    decimals={3}
                    min={0.001}
                    value={cantidad}
                    onChange={setCantidad}
                    onEnter={() => void onDispatch()}
                    placeholder="0"
                    required
                  />
                </label>
                <button type="submit" className="button" disabled={saving}>
                  {saving ? "Enviando…" : "Enviar al punto"}
                </button>
              </form>
            ) : null}

            {despachoData && despachoData.despachos.length > 0 ? (
              <div>
                <h3 style={{ marginBottom: "0.5rem" }}>Mercadería ya enviada a puntos en esta carga</h3>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <SortableTh label="Punto de venta" sortKey="punto" sortConfig={despSort} onSort={sortDesp} />
                        <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={despSort} onSort={sortDesp} />
                        <SortableTh label="Lote" sortKey="lote" sortConfig={despSort} onSort={sortDesp} />
                        <SortableTh label="Cantidad enviada" sortKey="cantidad" sortConfig={despSort} onSort={sortDesp} align="right" />
                      </tr>
                    </thead>
                    <tbody>
                      {sortedDespachos.map((row) => (
                          <tr key={row.key}>
                            <td>
                              <strong>{row.punto}</strong>
                            </td>
                            <td>{row.producto_nombre}</td>
                            <td>{row.lote || "—"}</td>
                            <td className="num">{fmtQty(row.cantidad, row.unidad)}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
          </div>
        ) : (
          <p className="perm-help">No hay carga registrada para este camión en la fecha seleccionada.</p>
        )}
      </section>
      ) : null}

      {showRutasModal && isGerencia ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true" aria-labelledby="rutas-modal-title">
          <div className="modal-window-blocking" style={{ maxWidth: 640 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Gerencia · Catálogo de rutas</p>
                <h2 id="rutas-modal-title">Gestionar rutas de distribución</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowRutasModal(false)}>
                Cerrar
              </button>
            </div>
            <div className="modal-body-blocking stack">
              {rutaModalError ? (
                <p className="notice" role="alert" style={{ margin: 0 }}>
                  {rutaModalError}
                </p>
              ) : null}

              <form
                className="stack"
                noValidate
                onSubmit={async (e) => {
                  e.preventDefault()
                  setRutaModalError("")
                  if (nuevaRutaNombre.trim().length < 2) {
                    setRutaModalError("Indica el nombre de la ruta.")
                    return
                  }
                  setRutaSaving(true)
                  try {
                    await api("/api/distribucion/rutas/", {
                      method: "POST",
                      body: JSON.stringify({
                        nombre: nuevaRutaNombre.trim(),
                        descripcion: nuevaRutaDesc.trim(),
                      }),
                    })
                    setNuevaRutaNombre("")
                    setNuevaRutaDesc("")
                    await Promise.all([loadRutas(), loadChequeos()])
                  } catch (cause: unknown) {
                    setRutaModalError(cause instanceof ApiError ? cause.message : "No se pudo agregar la ruta.")
                  } finally {
                    setRutaSaving(false)
                  }
                }}
              >
                <div className="filter-grid">
                  <label>
                    Nombre de la ruta *
                    <input
                      value={nuevaRutaNombre}
                      onChange={(e) => setNuevaRutaNombre(e.target.value)}
                      placeholder="Ej. Sabá, Tocoa, Coyoles Central"
                      autoComplete="off"
                      required
                    />
                  </label>
                  <label>
                    Zona / Descripción (opcional)
                    <input
                      value={nuevaRutaDesc}
                      onChange={(e) => setNuevaRutaDesc(e.target.value)}
                      placeholder="Ej. Valle Arriba / Sector Norte"
                      autoComplete="off"
                    />
                  </label>
                </div>
                <div style={{ display: "flex", justifyContent: "flex-end" }}>
                  <button type="submit" className="button" disabled={rutaSaving}>
                    {rutaSaving ? "Agregando…" : "Agregar ruta"}
                  </button>
                </div>
              </form>

              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <SortableTh label="Ruta" sortKey="nombre" sortConfig={rutSort} onSort={sortRut} />
                      <SortableTh label="Camiones asignados" sortKey="vehiculos" sortConfig={rutSort} onSort={sortRut} />
                      <th className="num">Acción</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sortedRutas.length === 0 ? (
                      <tr>
                        <td colSpan={3}>No hay rutas activas registradas.</td>
                      </tr>
                    ) : (
                      sortedRutas.map((r) => (
                        <tr key={r.id}>
                          <td>
                            <strong>{r.nombre}</strong>
                            {r.descripcion ? <div className="perm-help">{r.descripcion}</div> : null}
                          </td>
                          <td>
                            {r.vehiculos_asignados.length > 0
                              ? r.vehiculos_asignados.map((v) => v.nombre).join(", ")
                              : "Ninguno"}
                          </td>
                          <td className="num">
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={rutaSaving}
                              onClick={async () => {
                                const msg = r.tiene_historial
                                  ? `¿Desactivar la ruta "${r.nombre}"? Tiene camiones o historial asociado, por lo que dejará de aparecer en los selectores sin afectar registros anteriores.`
                                  : `¿Eliminar definitivamente la ruta "${r.nombre}"?`
                                if (!window.confirm(msg)) return
                                setRutaModalError("")
                                setRutaSaving(true)
                                try {
                                  await api(`/api/distribucion/rutas/${r.id}/`, { method: "DELETE" })
                                  await Promise.all([loadRutas(), loadChequeos()])
                                } catch (cause: unknown) {
                                  setRutaModalError(
                                    cause instanceof ApiError ? cause.message : "No se pudo eliminar la ruta.",
                                  )
                                } finally {
                                  setRutaSaving(false)
                                }
                              }}
                            >
                              {r.tiene_historial ? "Desactivar" : "Eliminar"}
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {closingCarga ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true" aria-labelledby="cerrar-gerencia-title">
          <div className="modal-window-blocking" style={{ maxWidth: 520, width: "92%" }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Cierre administrativo de ruta</p>
                <h2 id="cerrar-gerencia-title">Terminar Ruta (Enviar a Recepción)</h2>
              </div>
              <button
                type="button"
                className="button button-quiet"
                disabled={saving}
                onClick={() => {
                  setClosingCarga(null)
                  setCierreMotivo("")
                }}
              >
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking stack">
              <p className="perm-help">
                Esta acción cerrará la ruta activa y la enviará directamente al área de recepción, donde quedará esperando
                únicamente el chequeo físico de carga en bodega.
              </p>
              <div
                style={{
                  background: "var(--surface-2, #f8fafc)",
                  border: "1px solid var(--border, #e2e8f0)",
                  borderRadius: "8px",
                  padding: "0.75rem 1rem",
                  fontSize: "0.92rem",
                }}
              >
                <div>
                  <strong>Camión:</strong> {closingCarga.vehiculo_nombre}
                </div>
                <div>
                  <strong>Ruta:</strong> {closingCarga.ruta_label || "Sin ruta"}
                </div>
                <div>
                  <strong>Vendedor:</strong> {closingCarga.vendedor_nombre}
                </div>
                <div>
                  <strong>Fecha:</strong> {fmtDate(closingCarga.fecha)}
                </div>
              </div>
              <label className="stack" style={{ gap: "0.35rem" }}>
                <span>Motivo u observaciones (opcional)</span>
                <input
                  type="text"
                  placeholder="Ej. Cierre autorizado por Gerencia al finalizar jornada"
                  maxLength={240}
                  value={cierreMotivo}
                  onChange={(e) => setCierreMotivo(e.target.value)}
                  disabled={saving}
                />
              </label>
              <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end", flexWrap: "wrap", marginTop: "0.5rem" }}>
                <button
                  type="button"
                  className="button button-quiet"
                  disabled={saving}
                  onClick={() => {
                    setClosingCarga(null)
                    setCierreMotivo("")
                  }}
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  className="button"
                  disabled={saving}
                  onClick={() => void onConfirmCerrarGerencia()}
                >
                  {saving ? "Procesando..." : "Confirmar y enviar a Recepción"}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
      <AsociarCodigoBarraModal
        open={showAsociarModal}
        codigo={unknownScanCode}
        onClose={() => {
          setShowAsociarModal(false)
          window.setTimeout(() => {
            dispatchScanRef.current?.focus()
          }, 0)
        }}
        onAsociado={async (res) => {
          applyDispatchResolvedScan(res)
          if (origenSel.startsWith("ub-")) {
            await loadTrasladoBodega(origenSel.slice(3))
          } else {
            await loadDespacho()
          }
        }}
      />
    </div>
  )
}
