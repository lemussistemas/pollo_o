import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { api, resolveError, resolverCodigoBarra } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { AsociarCodigoBarraModal, type ResolucionCodigoEncontrado } from "../components/AsociarCodigoBarraModal.tsx"
import { ConteoFisicoPanel } from "../components/ConteoFisicoPanel.tsx"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"
import { IngresoRapidoCajasPanel } from "../components/IngresoRapidoCajasPanel.tsx"
import { ProductCombobox } from "../components/ProductCombobox.tsx"
import { QuickGuideButton } from "../components/QuickGuideButton.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"
import { useAuth } from "../auth/useAuth.ts"
import type { BodegaUbicacion, Existencia, ManifiestoBodegaSeca, MovimientoBodega, Paginated } from "../types.ts"

type OpcionProducto = {
  id: number
  nombre: string
  codigo: string
  codigo_barra?: string
  codigos_barra?: {
    id: number
    codigo: string
    tipo_empaque: string
    factor_conversion: string
    es_principal: boolean
  }[]
  unidad: string
  unidad_label: string
  controla_lote: boolean
  bodega_asignada_id?: number | null
  bodega_asignada_nombre?: string
  bodega_asignada_tipo?: string
}

type CompraLineaRecepcion = {
  id: number
  producto_id: number
  producto_codigo: string
  producto_nombre: string
  unidad: string
  cantidad: string
  unidades_facturadas: string
  peso_libras_facturado: string
  unidades_recibidas: string | null
  peso_libras_recibido: string | null
  cantidad_recibida: string | null
  costo_unitario: string
  total_linea: string
  lote: string
  fecha_vencimiento: string | null
  lote_recibido: string
  fecha_vencimiento_recibida: string | null
  discrepancia_nota: string
}

type CompraPendiente = {
  id: number
  codigo: string
  proveedor_nombre: string
  numero_factura: string
  fecha: string
  ubicacion_nombre: string
  estado: string
  estado_label: string
  total: string
  cestas_facturadas: number
  cestas_recibidas: number | null
  anomalias_detectadas: string[]
  aprobada_con_anomalias: boolean
  nota: string
  nota_recepcion: string
  tiene_discrepancias: boolean
  creado_por_nombre: string
  recibido_por_nombre: string
  recibido_en: string | null
  lineas: CompraLineaRecepcion[]
}

type RecepcionesPayload = {
  pendientes_count: number
  puede_confirmar: boolean
  pendientes: CompraPendiente[]
  recientes_confirmadas: CompraPendiente[]
}

type LineaVerificacionDraft = {
  linea_id: number
  producto_nombre: string
  producto_codigo: string
  unidad: string
  unidades_facturadas: string
  peso_libras_facturado: string
  cantidad_facturada: string
  lote_facturado: string
  vencimiento_facturado: string
  unidades_recibidas: string
  peso_libras_recibido: string
  lote_recibido: string
  fecha_vencimiento_recibida: string
  discrepancia_nota: string
}

function money(val: string | number) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtDateTime(val: string) {
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

type MermasDanadosPayload = {
  total_count: number
  mermas_ruta_count: number
  movimientos_danado_count: number
  pendientes_ajuste_count: number
  mermas_ruta: {
    id: string
    carga_id: number
    vehiculo: string
    producto_id: number | null
    codigo: string
    producto: string
    unidad: string
    cantidad: string
    vendedor: string
    ruta: string
    fecha: string
    motivo: string
    estado: string
  }[]
  movimientos_danado: {
    id: number
    codigo: string
    producto: string
    unidad: string
    cantidad: string
    costo_unitario: string
    costo_total: string
    ubicacion: string
    usuario: string
    nota: string
    fecha: string
  }[]
  solicitudes_ajuste: {
    id: number
    codigo: string
    producto: string
    unidad: string
    ubicacion: string
    cantidad_actual: string
    cantidad_propuesta: string
    diferencia: string
    motivo: string
    estado: string
    estado_label: string
    solicitante: string
    creado_en: string
  }[]
}

export function WarehousePage() {
  const { user, can } = useAuth()
  const allowed = can("inventario.ingreso")
  const canOperate = can("inventario.ingreso", "operate")
  const canDamage = can("inventario.mal_estado", "operate")
  const roleCode = user?.role?.code || ""
  const canVerifyReception = roleCode === "admin" || roleCode === "inventario" || roleCode === "gerencia" || canOperate

  const [productos, setProductos] = useState<OpcionProducto[]>([])
  const [ubicaciones, setUbicaciones] = useState<BodegaUbicacion[]>([])
  const [existencias, setExistencias] = useState<Existencia[]>([])
  const [movimientos, setMovimientos] = useState<MovimientoBodega[]>([])
  const [manifiestos, setManifiestos] = useState<ManifiestoBodegaSeca[]>([])
  const [pendientes, setPendientes] = useState<CompraPendiente[]>([])
  const [recientesConfirmadas, setRecientesConfirmadas] = useState<CompraPendiente[]>([])
  const [pendientesCount, setPendientesCount] = useState(0)
  const [mermasData, setMermasData] = useState<MermasDanadosPayload | null>(null)
  const [jornadaEstado, setJornadaEstado] = useState<"ABIERTA" | "CERRADA">("CERRADA")
  const [togglingJornada, setTogglingJornada] = useState(false)
  const [search, setSearch] = useState("")
  const [bodegaFilter, setBodegaFilter] = useState<string>("todas")
  const [expandedProducts, setExpandedProducts] = useState<Record<string, boolean>>({})

  // New movement form
  const [tipo, setTipo] = useState<"ingreso" | "salida_danado">("ingreso")
  const [movUbicacionId, setMovUbicacionId] = useState("")
  const [productoId, setProductoId] = useState("")
  const [cantidad, setCantidad] = useState("")
  const [barcodeScan, setBarcodeScan] = useState("")
  const [resolvingScan, setResolvingScan] = useState(false)
  const [scanFeedback, setScanFeedback] = useState("")
  const [unknownScanCode, setUnknownScanCode] = useState("")
  const [showAsociarModal, setShowAsociarModal] = useState(false)
  const barcodeScanRef = useRef<HTMLInputElement>(null)
  const [lote, setLote] = useState("")
  const [vence, setVence] = useState("")
  const [codigoBarra, setCodigoBarra] = useState("")
  const [nota, setNota] = useState("")
  const [showAddModal, setShowAddModal] = useState(false)
  const [addMode, setAddMode] = useState<"individual" | "rapido">("individual")
  const [tab, setTab] = useState<"existencias" | "conteo" | "manifiestos" | "recepciones" | "mermas" | "movimientos">("existencias")

  // Stock mínimo/máximo modal
  const [stockMinTarget, setStockMinTarget] = useState<{
    productoId: number
    productoNombre: string
    ubicacionId: number
    ubicacionNombre: string
    stockMinimo: string
    stockMaximo: string
  } | null>(null)
  const [savingStockMin, setSavingStockMin] = useState(false)

  // Manifiesto Bodega Seca
  const [manNumero, setManNumero] = useState("")
  const [manFecha, setManFecha] = useState(() => getLocalDateISO())
  const [manProveedor, setManProveedor] = useState("")
  const [manNota, setManNota] = useState("")
  const [manLineas, setManLineas] = useState<{ producto_id: string; cantidad: string; costo_unitario: string; lote: string }[]>([
    { producto_id: "", cantidad: "", costo_unitario: "", lote: "" },
  ])
  const [savingManifiesto, setSavingManifiesto] = useState(false)

  // Verificación física de compra pendiente
  const [verifyingCompra, setVerifyingCompra] = useState<CompraPendiente | null>(null)
  const [verifyCestas, setVerifyCestas] = useState("0")
  const [verifyNota, setVerifyNota] = useState("")
  const [verifyLineas, setVerifyLineas] = useState<LineaVerificacionDraft[]>([])

  // Edit existing stock record
  const [editing, setEditing] = useState<Existencia | null>(null)
  const [editQty, setEditQty] = useState("")
  const [editLote, setEditLote] = useState("")
  const [editVence, setEditVence] = useState("")
  const [editBarcode, setEditBarcode] = useState("")
  const [editNota, setEditNota] = useState("")

  // Quick action: Trasladar entre bodegas
  const [transferTarget, setTransferTarget] = useState<Existencia | null>(null)
  const [transferDestinoId, setTransferDestinoId] = useState("")
  const [transferQty, setTransferQty] = useState("")
  const [transferNota, setTransferNota] = useState("")
  const [savingTransfer, setSavingTransfer] = useState(false)

  // Quick action: Merma / Pérdida
  const [mermaTarget, setMermaTarget] = useState<Existencia | null>(null)
  const [mermaQty, setMermaQty] = useState("")
  const [mermaNota, setMermaNota] = useState("")
  const [mermaError, setMermaError] = useState("")
  const [savingMerma, setSavingMerma] = useState(false)

  const [error, setError] = useState<ErrorAlertValue>(null)
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  const loadAll = useCallback(async () => {
    const [opc, ex, mov, rec, mer, man] = await Promise.all([
      api<{ ubicaciones?: BodegaUbicacion[]; productos: OpcionProducto[] }>("/api/bodega/opciones/"),
      api<Existencia[]>("/api/bodega/existencias/"),
      api<Paginated<MovimientoBodega>>("/api/bodega/movimientos/"),
      api<RecepcionesPayload>("/api/bodega/recepciones-pendientes/"),
      api<MermasDanadosPayload>("/api/bodega/mermas-danados/"),
      api<{ results: ManifiestoBodegaSeca[] }>("/api/bodega/manifiestos-seca/"),
    ])
    setUbicaciones(opc.ubicaciones ?? [])
    setProductos(opc.productos)
    setExistencias(ex)
    setMovimientos(mov.results)
    setPendientes(rec.pendientes)
    setRecientesConfirmadas(rec.recientes_confirmadas)
    setPendientesCount(rec.pendientes_count)
    setMermasData(mer)
    setManifiestos(man.results ?? [])
  }, [])

  async function onDecideAjuste(ajusteId: number, aprobar: boolean) {
    setError(null)
    setSuccess("")
    try {
      await api(`/api/bodega/ajustes-solicitud/${ajusteId}/decidir/`, {
        method: "POST",
        body: JSON.stringify({
          decision: aprobar ? "aprobar" : "rechazar",
          comentario: aprobar ? "Aprobado desde Bodega" : "Rechazado desde Bodega",
        }),
      })
      setSuccess(aprobar ? "Ajuste de inventario aprobado." : "Ajuste de inventario rechazado.")
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo decidir el ajuste."))
    }
  }

  useEffect(() => {
    if (!allowed) return
    void loadAll().catch((e: unknown) =>
      setError(resolveError(e, "No se pudo cargar la bodega.")),
    )
    void api<{ estado: "ABIERTA" | "CERRADA" }>("/api/bodega/jornada/")
      .then((res) => setJornadaEstado(res.estado === "ABIERTA" ? "ABIERTA" : "CERRADA"))
      .catch(() => {})
  }, [allowed, loadAll])

  async function onToggleJornada() {
    setTogglingJornada(true)
    setError(null)
    setSuccess("")
    try {
      const endpoint =
        jornadaEstado === "ABIERTA" ? "/api/bodega/jornada/cerrar/" : "/api/bodega/jornada/abrir/"
      const res = await api<{ estado: "ABIERTA" | "CERRADA" }>(endpoint, { method: "POST" })
      setJornadaEstado(res.estado === "ABIERTA" ? "ABIERTA" : "CERRADA")
      setSuccess(
        res.estado === "ABIERTA"
          ? "Jornada de bodega abierta correctamente."
          : "Jornada de bodega cerrada correctamente."
      )
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo cambiar la jornada de bodega."))
    } finally {
      setTogglingJornada(false)
    }
  }

  if (!allowed) return <Navigate to="/" replace />

  const selectedProd = productos.find((p) => String(p.id) === productoId) || null

  function onSelectProduct(nextId: string, fallbackProd?: OpcionProducto) {
    setProductoId(nextId)
    const found = productos.find((p) => String(p.id) === nextId) ?? fallbackProd
    if (found?.codigo_barra) {
      setCodigoBarra(found.codigo_barra)
    } else {
      setCodigoBarra("")
    }
    if (found?.bodega_asignada_id) {
      setMovUbicacionId(String(found.bodega_asignada_id))
    }
  }

  function formatScanQty(val: number): string {
    const rounded = Math.round(val * 1000) / 1000
    return Number.isInteger(rounded) ? String(rounded) : String(rounded)
  }

  function applyResolvedWarehouseScan(res: ResolucionCodigoEncontrado) {
    const prodOption: OpcionProducto = {
      id: res.producto.id,
      nombre: res.producto.nombre,
      codigo: res.producto.codigo,
      codigo_barra: res.producto.codigo_barra || res.codigo,
      codigos_barra: res.producto.codigos_barra?.map((cb) => ({
        id: cb.id,
        codigo: cb.codigo,
        tipo_empaque: cb.tipo_empaque,
        factor_conversion: cb.factor_conversion,
        es_principal: cb.es_principal,
      })),
      unidad: res.producto.unidad,
      unidad_label: res.producto.unidad_label,
      controla_lote: res.producto.controla_lote,
      bodega_asignada_id: res.producto.bodega_asignada_id,
      bodega_asignada_nombre: res.producto.bodega_asignada_nombre,
      bodega_asignada_tipo: res.producto.bodega_asignada_tipo,
    }
    setProductos((prev) => {
      const idx = prev.findIndex((p) => p.id === prodOption.id)
      if (idx === -1) return [...prev, prodOption]
      return prev.map((p, i) => (i === idx ? { ...p, ...prodOption } : p))
    })

    const nextId = String(res.producto.id)
    const sameProduct = productoId === nextId
    onSelectProduct(nextId, prodOption)
    if (res.codigo) {
      setCodigoBarra(res.codigo)
    }

    const delta =
      res.tipo_match === "peso_variable"
        ? Number(res.peso_detectado || "0") || 0
        : Number(res.factor_conversion || "1") || 1

    setCantidad((prev) => {
      const base = sameProduct ? Number(prev) || 0 : 0
      return formatScanQty(base + delta)
    })
    setUnknownScanCode("")
    setError(null)
    setScanFeedback(
      res.tipo_match === "peso_variable"
        ? `Peso variable (${res.regla_nombre || "báscula"}): ${res.producto.nombre} +${formatScanQty(delta)}`
        : `${res.producto.nombre} (${res.tipo_empaque}): +${formatScanQty(delta)}`,
    )
  }

  async function handleIndividualBarcodeEnter() {
    const code = barcodeScan.trim()
    if (!code || resolvingScan) return
    setBarcodeScan("")
    setResolvingScan(true)
    setUnknownScanCode("")
    setScanFeedback("")
    try {
      const res = await resolverCodigoBarra(code)
      if (res.encontrado) {
        applyResolvedWarehouseScan(res)
      } else {
        setUnknownScanCode(code)
      }
    } catch {
      const lower = code.toLowerCase()
      let matchedProd: OpcionProducto | undefined
      let matchedFactor = 1
      let matchedEmpaque = "unidad"
      for (const p of productos) {
        const cbMatch = p.codigos_barra?.find((cb) => cb.codigo.toLowerCase() === lower)
        if (cbMatch) {
          matchedProd = p
          matchedFactor = Number(cbMatch.factor_conversion || "1") || 1
          matchedEmpaque = cbMatch.tipo_empaque || "unidad"
          break
        }
        if ((p.codigo_barra || "").toLowerCase() === lower || (p.codigo || "").toLowerCase() === lower) {
          matchedProd = p
          break
        }
      }
      if (matchedProd) {
        const nextId = String(matchedProd.id)
        const sameProduct = productoId === nextId
        onSelectProduct(nextId, matchedProd)
        setCodigoBarra(code)
        setCantidad((prev) => formatScanQty((sameProduct ? Number(prev) || 0 : 0) + matchedFactor))
        setError(null)
        setScanFeedback(`${matchedProd.nombre} (${matchedEmpaque}): +${formatScanQty(matchedFactor)}`)
      } else {
        setUnknownScanCode(code)
      }
    } finally {
      setResolvingScan(false)
      window.setTimeout(() => {
        barcodeScanRef.current?.focus()
      }, 0)
    }
  }

  async function onSubmitMovement(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setSuccess("")

    if (!productoId) {
      setError("Selecciona un producto para registrar el movimiento.")
      return
    }
    const qtyNum = Number(cantidad)
    if (!cantidad.trim() || !Number.isFinite(qtyNum) || qtyNum <= 0) {
      setError("Ingresa una cantidad mayor a cero.")
      return
    }
    if (selectedProd?.controla_lote && !lote.trim()) {
      setError("Ingresa el número de lote para este producto.")
      return
    }
    if (selectedProd?.controla_lote && !vence) {
      setError("Selecciona la fecha de vencimiento para este producto.")
      return
    }

    setSaving(true)
    try {
      await api<MovimientoBodega>("/api/bodega/movimientos/", {
        method: "POST",
        body: JSON.stringify({
          tipo,
          ubicacion_id: movUbicacionId ? Number(movUbicacionId) : undefined,
          producto_id: Number(productoId),
          cantidad,
          lote: lote.trim(),
          fecha_vencimiento: vence || null,
          codigo_barra: codigoBarra.trim(),
          nota: nota.trim(),
        }),
      })
      setSuccess(tipo === "ingreso" ? "Ingreso registrado en bodega correctamente." : "Salida por producto dañado registrada.")
      setCantidad("")
      setLote("")
      setVence("")
      setCodigoBarra("")
      setNota("")
      setBarcodeScan("")
      setScanFeedback("")
      setUnknownScanCode("")
      setShowAddModal(false)
      window.dispatchEvent(new Event("pollo:alertas-changed"))
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo registrar el movimiento."))
    } finally {
      setSaving(false)
    }
  }

  function openEdit(item: Existencia) {
    setEditing(item)
    setEditQty(String(Number(item.cantidad)))
    setEditLote(item.lote || "")
    setEditVence(item.fecha_vencimiento || "")
    setEditBarcode(item.codigo_barra || "")
    setEditNota("")
    setError(null)
    setSuccess("")
  }

  function openTransfer(item: Existencia) {
    const destinos = ubicaciones.filter((u) => u.id !== item.ubicacion_id)
    setTransferTarget(item)
    setTransferDestinoId(destinos.length > 0 ? String(destinos[0].id) : "")
    setTransferQty("")
    setTransferNota("")
    setError(null)
    setSuccess("")
  }

  async function onSubmitTransfer(event: FormEvent) {
    event.preventDefault()
    if (!transferTarget) return
    setError(null)
    setSuccess("")
    const qtyNum = Number(transferQty)
    if (!transferDestinoId) {
      setError("Selecciona una bodega destino distinta a la de origen.")
      return
    }
    if (!transferQty.trim() || !Number.isFinite(qtyNum) || qtyNum <= 0) {
      setError("Ingresa una cantidad a trasladar mayor que cero.")
      return
    }
    if (qtyNum > Number(transferTarget.cantidad)) {
      setError(`La cantidad excede lo disponible (${transferTarget.cantidad}).`)
      return
    }
    setSavingTransfer(true)
    try {
      const res = await api<{ destino_ubicacion: string }>("/api/bodega/traslados/", {
        method: "POST",
        body: JSON.stringify({
          existencia_id: transferTarget.id,
          ubicacion_destino_id: Number(transferDestinoId),
          cantidad: transferQty,
          nota: transferNota.trim(),
        }),
      })
      setSuccess(
        `Traslado de ${transferQty} ${transferTarget.unidad === "libra" ? "LB" : "UN"} de ${transferTarget.producto_nombre} hacia ${res.destino_ubicacion} registrado correctamente.`,
      )
      setTransferTarget(null)
      window.dispatchEvent(new Event("pollo:alertas-changed"))
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo realizar el traslado."))
    } finally {
      setSavingTransfer(false)
    }
  }

  function openMerma(item: Existencia) {
    setMermaTarget(item)
    setMermaQty("")
    setMermaNota("")
    setMermaError("")
    setError(null)
    setSuccess("")
  }

  async function onSubmitMerma(event: FormEvent) {
    event.preventDefault()
    if (!mermaTarget) return
    setMermaError("")
    setError(null)
    setSuccess("")
    const qtyNum = Number(mermaQty)
    if (!mermaQty.trim() || !Number.isFinite(qtyNum) || qtyNum <= 0) {
      setMermaError("Ingresa una cantidad de merma mayor que cero.")
      return
    }
    if (qtyNum > Number(mermaTarget.cantidad)) {
      setMermaError(`La cantidad de merma excede lo disponible (${mermaTarget.cantidad}).`)
      return
    }
    if (mermaNota.trim().length < 5) {
      setMermaError(
        "El motivo es obligatorio y debe tener al menos 5 caracteres (ej. vencido, daño físico, cadena de frío).",
      )
      return
    }
    setSavingMerma(true)
    try {
      await api<MovimientoBodega>("/api/bodega/movimientos/", {
        method: "POST",
        body: JSON.stringify({
          tipo: "salida_danado",
          ubicacion_id: mermaTarget.ubicacion_id ?? undefined,
          producto_id: mermaTarget.producto,
          lote: mermaTarget.lote || "",
          fecha_vencimiento: mermaTarget.fecha_vencimiento || null,
          codigo_barra: mermaTarget.codigo_barra || "",
          cantidad: mermaQty,
          nota: mermaNota.trim(),
        }),
      })
      setSuccess(
        `Merma / pérdida de ${mermaQty} ${mermaTarget.unidad === "libra" ? "LB" : "UN"} de ${mermaTarget.producto_nombre} registrada correctamente.`,
      )
      setMermaTarget(null)
      setMermaError("")
      window.dispatchEvent(new Event("pollo:alertas-changed"))
      await loadAll()
    } catch (cause: unknown) {
      const resolved = resolveError(cause, "No se pudo registrar la merma / pérdida.")
      setMermaError(typeof resolved === "string" ? resolved : resolved?.message || "No se pudo registrar la merma / pérdida.")
    } finally {
      setSavingMerma(false)
    }
  }

  async function onSaveEdit(event: FormEvent) {
    event.preventDefault()
    if (!editing) return
    if (!editQty.trim() || !Number.isFinite(Number(editQty)) || Number(editQty) < 0) {
      setError("Ingresa una cantidad corregida válida (0 o mayor).")
      return
    }
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api<Existencia>(`/api/bodega/existencias/${editing.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          cantidad: editQty,
          lote: editLote.trim(),
          fecha_vencimiento: editVence || null,
          codigo_barra: editBarcode.trim(),
          nota: editNota.trim(),
        }),
      })
      setSuccess(`Registro de ${editing.producto_nombre} actualizado correctamente.`)
      setEditing(null)
      window.dispatchEvent(new Event("pollo:alertas-changed"))
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo guardar la corrección."))
    } finally {
      setSaving(false)
    }
  }

  function openVerification(compra: CompraPendiente) {
    setVerifyingCompra(compra)
    setVerifyCestas(String(compra.cestas_facturadas ?? 0))
    setVerifyNota("")
    setVerifyLineas(
      (compra.lineas ?? []).map((l) => ({
        linea_id: l.id,
        producto_nombre: l.producto_nombre,
        producto_codigo: l.producto_codigo,
        unidad: l.unidad,
        unidades_facturadas: String(Number(l.unidades_facturadas || 0)),
        peso_libras_facturado: String(Number(l.peso_libras_facturado || 0)),
        cantidad_facturada: String(Number(l.cantidad || 0)),
        lote_facturado: l.lote || "",
        vencimiento_facturado: l.fecha_vencimiento || "",
        unidades_recibidas: String(Number(l.unidades_facturadas || (l.unidad !== "libra" ? l.cantidad : 0))),
        peso_libras_recibido: String(Number(l.peso_libras_facturado || (l.unidad === "libra" ? l.cantidad : 0))),
        lote_recibido: l.lote || "",
        fecha_vencimiento_recibida: l.fecha_vencimiento || "",
        discrepancia_nota: "",
      })),
    )
    setError(null)
    setSuccess("")
  }

  function updateVerifyLine(idx: number, patch: Partial<LineaVerificacionDraft>) {
    setVerifyLineas((prev) => prev.map((row, i) => (i === idx ? { ...row, ...patch } : row)))
  }

  async function onConfirmReception(event: FormEvent) {
    event.preventDefault()
    if (!verifyingCompra) return
    if (verifyCestas.trim() === "" || !Number.isFinite(Number(verifyCestas)) || Number(verifyCestas) < 0) {
      setError("Ingresa la cantidad de cestas recibidas físicamente.")
      return
    }
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/bodega/recepciones-pendientes/${verifyingCompra.id}/confirmar/`, {
        method: "POST",
        body: JSON.stringify({
          cestas_recibidas: Number(verifyCestas || 0),
          nota_recepcion: verifyNota.trim(),
          lineas: verifyLineas.map((l) => ({
            linea_id: l.linea_id,
            unidades_recibidas: l.unidades_recibidas || "0",
            peso_libras_recibido: l.peso_libras_recibido || "0",
            cantidad_recibida: l.unidad === "libra" ? l.peso_libras_recibido || "0" : l.unidades_recibidas || "0",
            lote_recibido: l.lote_recibido.trim(),
            fecha_vencimiento_recibida: l.fecha_vencimiento_recibida || null,
            discrepancia_nota: l.discrepancia_nota.trim(),
          })),
        }),
      })
      setSuccess(
        `Recepción física de ${verifyingCompra.codigo} (${verifyingCompra.proveedor_nombre}) confirmada. Inventario ingresado al Kárdex y habilitado para venta/despacho.`,
      )
      setVerifyingCompra(null)
      window.dispatchEvent(new Event("pollo:bodega-pendientes-changed"))
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo confirmar la recepción física."))
    } finally {
      setSaving(false)
    }
  }

  const filteredStock = useMemo(
    () =>
      existencias.filter((ex) => {
        if (bodegaFilter !== "todas" && (ex.ubicacion_tipo || "bodega_principal") !== bodegaFilter) {
          return false
        }
        const term = search.trim().toLowerCase()
        if (!term) return true
        return (
          ex.producto_nombre.toLowerCase().includes(term) ||
          (ex.producto_codigo || "").toLowerCase().includes(term) ||
          (ex.codigo_barra || "").toLowerCase().includes(term) ||
          (ex.lote || "").toLowerCase().includes(term) ||
          (ex.ubicacion_nombre || "").toLowerCase().includes(term)
        )
      }),
    [existencias, search, bodegaFilter],
  )

  const groupedStock = useMemo(() => {
    const map = new Map<
      string,
      {
        key: string
        producto: number
        producto_codigo: string
        producto_nombre: string
        unidad: string
        unidad_label: string
        codigo_barra: string
        ubicacion_id: number | null
        ubicacion_nombre: string
        ubicacion_tipo: string
        stock_minimo: string
        bajo_stock_minimo: boolean
        stock_maximo: string | null
        sobre_stock_maximo: boolean
        cantidadTotal: number
        items: Existencia[]
      }
    >()
    for (const ex of filteredStock) {
      const qtyNum = Number(ex.cantidad) || 0
      const ubId = ex.ubicacion_id ?? null
      const key = `${ex.producto}-${ubId ?? "none"}`
      const current = map.get(key)
      if (!current) {
        map.set(key, {
          key,
          producto: ex.producto,
          producto_codigo: ex.producto_codigo || "",
          producto_nombre: ex.producto_nombre,
          unidad: ex.unidad,
          unidad_label: ex.unidad_label,
          codigo_barra: ex.codigo_barra || "",
          ubicacion_id: ubId,
          ubicacion_nombre: ex.ubicacion_nombre || "Bodega Normal",
          ubicacion_tipo: ex.ubicacion_tipo || "bodega_principal",
          stock_minimo: ex.stock_minimo || "0.000",
          bajo_stock_minimo: Boolean(ex.bajo_stock_minimo),
          stock_maximo: ex.stock_maximo ?? null,
          sobre_stock_maximo: Boolean(ex.sobre_stock_maximo),
          cantidadTotal: qtyNum,
          items: [ex],
        })
      } else {
        current.cantidadTotal = Math.round((current.cantidadTotal + qtyNum) * 1000) / 1000
        if (!current.codigo_barra && ex.codigo_barra) {
          current.codigo_barra = ex.codigo_barra
        }
        if (ex.bajo_stock_minimo) current.bajo_stock_minimo = true
        if (ex.sobre_stock_maximo) current.sobre_stock_maximo = true
        current.items.push(ex)
      }
    }
    return Array.from(map.values()).map((group) => {
      group.items.sort((a, b) => {
        if (!a.fecha_vencimiento && !b.fecha_vencimiento) return a.id - b.id
        if (!a.fecha_vencimiento) return 1
        if (!b.fecha_vencimiento) return -1
        return a.fecha_vencimiento.localeCompare(b.fecha_vencimiento)
      })
      return group
    })
  }, [filteredStock])

  const { sortedItems: sortedManifiestos, sortConfig: manSort, requestSort: sortMan } = useSortableData(manifiestos)
  const { sortedItems: sortedPendientes, sortConfig: pendSort, requestSort: sortPend } = useSortableData(pendientes, {
    ubicacion: (c) => c.ubicacion_nombre || "",
  })
  const { sortedItems: sortedConfirmadas, sortConfig: confSort, requestSort: sortConf } = useSortableData(recientesConfirmadas)
  const { sortedItems: sortedGroupedStock, sortConfig: stockSort, requestSort: sortStock } = useSortableData(groupedStock, {
    vence: (g) => g.items[0]?.fecha_vencimiento || "",
    lote: (g) => g.items[0]?.lote || "",
  })
  const { sortedItems: sortedMovimientos, sortConfig: movSort, requestSort: sortMov } = useSortableData(movimientos, {
    fecha: (m) => m.creado_en || "",
    tipo: (m) => m.tipo_label || m.tipo,
    usuario: (m) => m.creado_por_nombre || "",
  })
  const { sortedItems: sortedMermasRuta, sortConfig: mrSort, requestSort: sortMR } = useSortableData(mermasData?.mermas_ruta ?? [])
  const { sortedItems: sortedMermasDanado, sortConfig: mdSort, requestSort: sortMD } = useSortableData(mermasData?.movimientos_danado ?? [])
  const { sortedItems: sortedAjustes, sortConfig: ajSort, requestSort: sortAj } = useSortableData(mermasData?.solicitudes_ajuste ?? [])

  function toggleExpandProduct(groupKey: string) {
    setExpandedProducts((prev) => ({ ...prev, [groupKey]: !prev[groupKey] }))
  }

  async function onSaveStockMinimo(event: FormEvent) {
    event.preventDefault()
    if (!stockMinTarget) return
    if (stockMinTarget.stockMinimo.trim() === "") {
      setError("Ingresa el stock mínimo.")
      return
    }
    const minVal = stockMinTarget.stockMinimo.trim()
    const maxVal = stockMinTarget.stockMaximo.trim()
    if (maxVal !== "" && Number(maxVal) < Number(minVal)) {
      setError("El stock máximo debe ser mayor o igual al stock mínimo.")
      return
    }
    setSavingStockMin(true)
    setError(null)
    setSuccess("")
    try {
      await api("/api/bodega/stock-minimo/", {
        method: "POST",
        body: JSON.stringify({
          producto_id: stockMinTarget.productoId,
          ubicacion_id: stockMinTarget.ubicacionId,
          stock_minimo: minVal,
          stock_maximo: maxVal === "" ? null : maxVal,
        }),
      })
      setSuccess(`Stock mínimo/máximo actualizado para ${stockMinTarget.productoNombre} en ${stockMinTarget.ubicacionNombre}.`)
      setStockMinTarget(null)
      window.dispatchEvent(new Event("pollo:alertas-changed"))
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo guardar el stock mínimo/máximo."))
    } finally {
      setSavingStockMin(false)
    }
  }

  async function onSubmitManifiesto(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setSuccess("")
    if (!manNumero.trim()) {
      setError("Ingresa el número de manifiesto.")
      return
    }
    if (!manFecha) {
      setError("Selecciona la fecha del manifiesto.")
      return
    }
    if (!manProveedor.trim()) {
      setError("Ingresa el proveedor u origen del manifiesto.")
      return
    }
    setSavingManifiesto(true)
    try {
      const lineasPayload = manLineas
        .filter((l) => l.producto_id && Number(l.cantidad) > 0)
        .map((l) => ({
          producto_id: Number(l.producto_id),
          cantidad: l.cantidad,
          costo_unitario: l.costo_unitario || undefined,
          lote: l.lote.trim(),
        }))
      if (lineasPayload.length === 0) {
        setError("Agrega al menos una línea con producto y cantidad válida al manifiesto.")
        setSavingManifiesto(false)
        return
      }
      const created = await api<ManifiestoBodegaSeca>("/api/bodega/manifiestos-seca/", {
        method: "POST",
        body: JSON.stringify({
          numero_manifiesto: manNumero.trim(),
          fecha: manFecha,
          proveedor_origen: manProveedor.trim(),
          nota: manNota.trim(),
          lineas: lineasPayload,
        }),
      })
      setSuccess(`Manifiesto ${created.numero_manifiesto} ingresado a Bodega Seca correctamente.`)
      setManNumero("")
      setManProveedor("")
      setManNota("")
      setManLineas([{ producto_id: "", cantidad: "", costo_unitario: "", lote: "" }])
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo registrar el manifiesto en Bodega Seca."))
    } finally {
      setSavingManifiesto(false)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Bodega principal · Depósito Olanchito</p>
          <h1>Inventario y entradas de bodega</h1>
          <p className="lede">
            Consulta existencias actuales, registra nuevos ingresos con lote y vencimiento, o corrige cualquier registro.
          </p>
        </div>
        <div className="actions">
          <QuickGuideButton screen="bodega" />
          {canOperate ? (
            <>
              <button
                type="button"
                className="button button-quiet"
                disabled={togglingJornada}
                onClick={() => void onToggleJornada()}
              >
                {togglingJornada
                  ? "Procesando…"
                  : jornadaEstado === "ABIERTA"
                  ? "Cerrar jornada de Bodega"
                  : "Abrir jornada de Bodega"}
              </button>
              <button
                type="button"
                className="button"
                disabled={jornadaEstado !== "ABIERTA"}
                title={jornadaEstado !== "ABIERTA" ? "Abre la jornada de Bodega para introducir productos" : undefined}
                onClick={() => {
                  setError(null)
                  setSuccess("")
                  setBarcodeScan("")
                  setScanFeedback("")
                  setUnknownScanCode("")
                  setShowAddModal(true)
                }}
              >
                + Agregar producto
              </button>
            </>
          ) : null}
        </div>
      </header>

      {jornadaEstado !== "ABIERTA" ? (
        <div
          role="alert"
          style={{
            padding: "0.75rem 1rem",
            marginBottom: "1rem",
            borderRadius: 10,
            background: "#fffbeb",
            border: "1px solid #f59e0b",
            color: "#92400e",
          }}
        >
          <strong>Jornada de Bodega cerrada:</strong> No se pueden introducir, editar ni sacar productos mientras la bodega no esté abierta.
          {canOperate ? " Pulsa «Abrir jornada de Bodega» para iniciar operaciones." : ""}
        </div>
      ) : null}

      <ErrorAlert error={error} onDismiss={() => setError(null)} />
      {success ? <p className="success-banner">{success}</p> : null}

      {pendientesCount > 0 ? (
        <div
          role="status"
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.75rem",
            padding: "0.75rem 1rem",
            marginBottom: "1rem",
            borderRadius: 10,
            background: "#fef2f2",
            border: "1px solid #fca5a5",
            color: "#991b1b",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.6rem" }}>
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                minWidth: "1.8rem",
                height: "1.8rem",
                padding: "0 0.5rem",
                borderRadius: 999,
                background: "#dc2626",
                color: "#fff",
                fontWeight: 800,
              }}
            >
              {pendientesCount}
            </span>
            <div>
              <strong>
                {pendientesCount === 1
                  ? "Hay 1 compra pendiente de comprobación física en Bodega."
                  : `Hay ${pendientesCount} compras pendientes de comprobación física en Bodega.`}
              </strong>
              <div className="perm-help" style={{ color: "#7f1d1d" }}>
                El inventario de estas compras no está habilitado para venta hasta confirmar su recepción física.
              </div>
            </div>
          </div>
          {tab !== "recepciones" ? (
            <button type="button" className="button" onClick={() => setTab("recepciones")}>
              Ir a verificar recepciones
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="tabs-bar" style={{ marginBottom: "1rem" }}>
        <button
          type="button"
          className={tab === "existencias" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("existencias")}
        >
          Existencias en bodega ({groupedStock.length})
        </button>
        <button
          type="button"
          className={tab === "conteo" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("conteo")}
        >
          Conteo Físico
        </button>
        <button
          type="button"
          className={tab === "manifiestos" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("manifiestos")}
        >
          Manifiesto Bodega Seca ({manifiestos.length})
        </button>
        <button
          type="button"
          className={tab === "recepciones" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("recepciones")}
          style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem" }}
        >
          <span>Pendientes de recepción física</span>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              minWidth: "1.35rem",
              height: "1.35rem",
              padding: "0 0.35rem",
              borderRadius: 999,
              background: pendientesCount > 0 ? "#dc2626" : "#94a3b8",
              color: "#fff",
              fontSize: "0.75rem",
              fontWeight: 800,
            }}
          >
            {pendientesCount}
          </span>
        </button>
        <button
          type="button"
          className={tab === "mermas" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("mermas")}
        >
          Mermas / Dañados ({mermasData?.total_count ?? 0})
        </button>
        <button
          type="button"
          className={tab === "movimientos" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("movimientos")}
        >
          Últimos movimientos ({movimientos.length})
        </button>
      </div>

      {showAddModal && canOperate ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: addMode === "rapido" ? 860 : 720 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Bodega · Nuevo movimiento</p>
                <h2>Agregar producto a bodega</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowAddModal(false)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <div className="tab-strip" style={{ marginBottom: "1rem" }}>
                <button
                  type="button"
                  className={addMode === "individual" ? "tab-pill active" : "tab-pill"}
                  onClick={() => setAddMode("individual")}
                >
                  Ingreso individual
                </button>
                <button
                  type="button"
                  className={addMode === "rapido" ? "tab-pill active" : "tab-pill"}
                  onClick={() => setAddMode("rapido")}
                >
                  Escaneo rápido (bultos / unidades)
                </button>
              </div>
              {addMode === "rapido" ? (
                <IngresoRapidoCajasPanel
                  ubicaciones={ubicaciones}
                  productos={productos}
                  initialUbicacionId={movUbicacionId}
                  initialProductoId={productoId}
                  onCancel={() => setShowAddModal(false)}
                  onSuccess={async (summaryMessage) => {
                    setSuccess(summaryMessage)
                    setShowAddModal(false)
                    window.dispatchEvent(new Event("pollo:alertas-changed"))
                    await loadAll()
                  }}
                />
              ) : (
                <form className="stack" noValidate onSubmit={onSubmitMovement}>
                <div className="filter-grid">
                  <label>
                    Tipo de movimiento
                    <select
                      value={tipo}
                      onChange={(e) => setTipo(e.target.value as "ingreso" | "salida_danado")}
                    >
                      <option value="ingreso">Ingreso de mercadería</option>
                      {canDamage ? <option value="salida_danado">Salida por producto dañado</option> : null}
                    </select>
                  </label>
                  <label>
                    Bodega destino / origen
                    <select value={movUbicacionId} onChange={(e) => setMovUbicacionId(e.target.value)}>
                      <option value="">Bodega Normal (predeterminada)</option>
                      {ubicaciones.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.nombre}{u.tipo === "bodega_seca" ? " (Solo Pollolandia)" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div style={{ display: "grid", gap: "0.3rem" }}>
                    <label htmlFor="warehouse-individual-product">
                      Producto *
                    </label>
                    <label style={{ fontSize: "0.82rem", fontWeight: 600 }}>
                      Escanear código de barras (USB/Bluetooth)
                      <input
                        ref={barcodeScanRef}
                        autoFocus
                        value={barcodeScan}
                        onChange={(e) => setBarcodeScan(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key !== "Enter") return
                          e.preventDefault()
                          e.stopPropagation()
                          void handleIndividualBarcodeEnter()
                        }}
                        placeholder={resolvingScan ? "Buscando código…" : "Escanear código de barras (Enter)…"}
                        autoComplete="off"
                      />
                    </label>
                    {scanFeedback ? (
                      <div style={{ fontSize: "0.8rem", color: "#15803d", fontWeight: 600 }}>
                        ✓ {scanFeedback}
                      </div>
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
                          padding: "0.45rem 0.65rem",
                          borderRadius: 8,
                          background: "#fffbeb",
                          border: "1px solid #f59e0b",
                          color: "#92400e",
                          fontSize: "0.82rem",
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
                    <ProductCombobox
                      id="warehouse-individual-product"
                      productos={productos}
                      value={productoId}
                      onChange={(nextId) => onSelectProduct(nextId)}
                      placeholder="Buscar por código, nombre o código de barras…"
                      required
                    />
                  </div>
                  <label>
                    Cantidad {selectedProd ? `(${selectedProd.unidad === "libra" ? "Libras" : "Unidades"})` : ""} *
                    <SmartNumberInput
                      decimals={3}
                      min={0.001}
                      value={cantidad}
                      onChange={setCantidad}
                      placeholder="Ej. 25"
                      required
                    />
                  </label>
                  <label>
                    Lote {selectedProd?.controla_lote ? "*" : "(opcional)"}
                    <input
                      value={lote}
                      onChange={(e) => setLote(e.target.value)}
                      placeholder="Ej. L-2026-01"
                      required={Boolean(selectedProd?.controla_lote)}
                    />
                  </label>
                  <label>
                    Vence {selectedProd?.controla_lote ? "*" : "(opcional)"}
                    <input
                      type="date"
                      value={vence}
                      onChange={(e) => setVence(e.target.value)}
                      required={Boolean(selectedProd?.controla_lote)}
                    />
                  </label>
                  <label>
                    Código de barra
                    <input
                      value={codigoBarra}
                      onChange={(e) => setCodigoBarra(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault()
                          e.stopPropagation()
                        }
                      }}
                      placeholder="Escanea o escribe el código"
                    />
                  </label>
                </div>
                <label>
                  Nota / Referencia
                  <input
                    value={nota}
                    onChange={(e) => setNota(e.target.value)}
                    placeholder="Proveedor, factura de compra u observación"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowAddModal(false)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : tipo === "ingreso" ? "Registrar ingreso" : "Registrar salida por dañado"}
                  </button>
                </div>
              </form>
              )}
            </div>
          </div>
        </div>
      ) : null}

      <AsociarCodigoBarraModal
        open={showAsociarModal}
        codigo={unknownScanCode}
        productos={productos}
        onClose={() => {
          setShowAsociarModal(false)
          window.setTimeout(() => {
            barcodeScanRef.current?.focus()
          }, 0)
        }}
        onAsociado={(res) => {
          applyResolvedWarehouseScan(res)
          void loadAll()
          window.setTimeout(() => {
            barcodeScanRef.current?.focus()
          }, 0)
        }}
      />

      {editing && canOperate ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Edición de existencia</p>
                <h2>Corregir: {editing.producto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setEditing(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onSaveEdit} noValidate>
                <div className="filter-grid">
                  <label>
                    Cantidad corregida ({editing.unidad === "libra" ? "LB" : "UN"}) *
                    <SmartNumberInput
                      decimals={3}
                      min={0}
                      value={editQty}
                      onChange={setEditQty}
                      required
                    />
                  </label>
                  <label>
                    Lote
                    <input value={editLote} onChange={(e) => setEditLote(e.target.value)} placeholder="Sin lote" />
                  </label>
                  <label>
                    Fecha de vencimiento
                    <input type="date" value={editVence} onChange={(e) => setEditVence(e.target.value)} />
                  </label>
                  <label>
                    Código de barra
                    <input value={editBarcode} onChange={(e) => setEditBarcode(e.target.value)} placeholder="Código de barra" />
                  </label>
                </div>
                <label>
                  Motivo de la corrección
                  <input
                    value={editNota}
                    onChange={(e) => setEditNota(e.target.value)}
                    placeholder="Ej. Error de digitación en ingreso"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setEditing(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Guardar corrección"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {verifyingCompra && canVerifyReception ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 960 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Comprobación física en Bodega · {verifyingCompra.ubicacion_nombre}</p>
                <h2>
                  {verifyingCompra.codigo} · {verifyingCompra.proveedor_nombre} (Fact. {verifyingCompra.numero_factura})
                </h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setVerifyingCompra(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              {verifyingCompra.anomalias_detectadas.length > 0 ? (
                <div
                  style={{
                    padding: "0.65rem 0.85rem",
                    marginBottom: "0.9rem",
                    borderRadius: 8,
                    background: "#fffbeb",
                    border: "1px solid #f59e0b",
                    color: "#92400e",
                  }}
                >
                  <strong>Alertas registradas al ingresar la factura:</strong>
                  <ul style={{ margin: "0.3rem 0 0", paddingLeft: "1.2rem" }}>
                    {(verifyingCompra.anomalias_detectadas ?? []).map((a, i) => (
                      <li key={i}>{a}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <form className="stack" onSubmit={onConfirmReception} noValidate>
                <div
                  className="filter-grid"
                  style={{
                    padding: "0.75rem",
                    borderRadius: 8,
                    background: "#f8fafc",
                    border: "1px solid var(--line)",
                  }}
                >
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Fecha factura</p>
                    <strong>{fmtDate(verifyingCompra.fecha)}</strong>
                  </div>
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Total facturado</p>
                    <strong>{money(verifyingCompra.total)}</strong>
                  </div>
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Cestas / Bultos facturados</p>
                    <strong>{verifyingCompra.cestas_facturadas}</strong>
                  </div>
                  <label>
                    Cestas / Bultos recibidos físicamente *
                    <SmartNumberInput
                      decimals={0}
                      min={0}
                      value={verifyCestas}
                      onChange={setVerifyCestas}
                      required
                    />
                  </label>
                </div>

                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Producto</th>
                        <th>Facturado (Unid / Lb / Lote / Vence)</th>
                        <th>Unidades recibidas</th>
                        <th>Peso exacto (lb)</th>
                        <th>Lote recibido</th>
                        <th>Vencimiento</th>
                        <th>Discrepancia</th>
                      </tr>
                    </thead>
                    <tbody>
                      {verifyLineas.map((row, idx) => {
                        const hayDiff =
                          Number(row.unidades_recibidas || 0) !== Number(row.unidades_facturadas || 0) ||
                          Number(row.peso_libras_recibido || 0) !== Number(row.peso_libras_facturado || 0) ||
                          row.lote_recibido.trim() !== row.lote_facturado.trim() ||
                          (row.fecha_vencimiento_recibida || "") !== (row.vencimiento_facturado || "")
                        return (
                          <tr key={row.linea_id} style={hayDiff ? { background: "#fffbeb" } : undefined}>
                            <td>
                              <strong>{row.producto_nombre}</strong>
                              <div className="perm-help">
                                {row.producto_codigo ? `[${row.producto_codigo}] ` : ""}
                                Kárdex: {row.unidad === "libra" ? "Libras" : "Unidades"}
                              </div>
                            </td>
                            <td>
                              <div className="perm-help">
                                <div>
                                  Unid: <strong>{row.unidades_facturadas}</strong>
                                  {row.unidad === "unidad" ? "" : <> · Peso: <strong>{row.peso_libras_facturado} lb</strong></>}
                                </div>
                                <div>Lote: <strong>{row.lote_facturado || "—"}</strong> · Vence: <strong>{fmtDate(row.vencimiento_facturado)}</strong></div>
                              </div>
                            </td>
                            <td>
                              <SmartNumberInput
                                decimals={3}
                                min={0}
                                value={row.unidades_recibidas}
                                onChange={(val) => updateVerifyLine(idx, { unidades_recibidas: val })}
                                style={{ minWidth: 85 }}
                              />
                            </td>
                            <td>
                              {row.unidad === "unidad" ? (
                                <span className="muted">No aplica</span>
                              ) : (
                                <SmartNumberInput
                                  decimals={3}
                                  min={0}
                                  value={row.peso_libras_recibido}
                                  onChange={(val) => updateVerifyLine(idx, { peso_libras_recibido: val })}
                                  style={{ minWidth: 95 }}
                                />
                              )}
                            </td>
                            <td>
                              <input
                                value={row.lote_recibido}
                                onChange={(e) => updateVerifyLine(idx, { lote_recibido: e.target.value })}
                                placeholder="Lote"
                                style={{ minWidth: 95 }}
                              />
                            </td>
                            <td>
                              <input
                                type="date"
                                value={row.fecha_vencimiento_recibida}
                                onChange={(e) => updateVerifyLine(idx, { fecha_vencimiento_recibida: e.target.value })}
                              />
                            </td>
                            <td>
                              <input
                                value={row.discrepancia_nota}
                                onChange={(e) => updateVerifyLine(idx, { discrepancia_nota: e.target.value })}
                                placeholder={hayDiff ? "Explica diferencia…" : "Opcional"}
                                style={{ minWidth: 140 }}
                              />
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>

                <label>
                  Observaciones / Discrepancias generales de recepción
                  <textarea
                    rows={2}
                    value={verifyNota}
                    onChange={(e) => setVerifyNota(e.target.value)}
                    placeholder="Ej. Faltaron 2 cestas, merma por hielo, diferencia de peso en báscula…"
                  />
                </label>

                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setVerifyingCompra(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Confirmando…" : "Confirmar recepción física"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {tab === "manifiestos" ? (
        <section className="panel stack" style={{ gap: "1rem" }}>
          <div>
            <h2>Ingreso de Manifiesto · Bodega Seca (Exclusivo Pollolandia)</h2>
            <p className="perm-help">
              Registra el manifiesto entrante para sumar directamente al inventario y Kárdex de Bodega Seca.
            </p>
          </div>
          {canOperate ? (
            <form className="stack" onSubmit={onSubmitManifiesto} noValidate style={{ padding: "0.85rem", background: "#f8fafc", borderRadius: 8, border: "1px solid var(--line)" }}>
              <div className="filter-grid">
                <label>
                  Número de manifiesto *
                  <input
                    value={manNumero}
                    onChange={(e) => setManNumero(e.target.value)}
                    placeholder="Ej. MAN-2026-001"
                    required
                  />
                </label>
                <label>
                  Fecha *
                  <input
                    type="date"
                    value={manFecha}
                    onChange={(e) => setManFecha(e.target.value)}
                    required
                  />
                </label>
                <label>
                  Proveedor / Origen *
                  <input
                    value={manProveedor}
                    onChange={(e) => setManProveedor(e.target.value)}
                    placeholder="Ej. Planta Central / Distribuidora"
                    required
                  />
                </label>
                <label>
                  Nota (opcional)
                  <input
                    value={manNota}
                    onChange={(e) => setManNota(e.target.value)}
                    placeholder="Observaciones del ingreso"
                  />
                </label>
              </div>
              <div className="stack" style={{ gap: "0.5rem" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>Detalle de productos</strong>
                  <button
                    type="button"
                    className="button button-quiet"
                    onClick={() =>
                      setManLineas((prev) => [...prev, { producto_id: "", cantidad: "", costo_unitario: "", lote: "" }])
                    }
                  >
                    + Agregar línea
                  </button>
                </div>
                {manLineas.map((lin, idx) => (
                  <div key={idx} className="filter-grid" style={{ alignItems: "end" }}>
                    <div style={{ display: "grid", gap: "0.3rem" }}>
                      <label htmlFor={`manifiesto-prod-${idx}`}>Producto *</label>
                      <ProductCombobox
                        id={`manifiesto-prod-${idx}`}
                        productos={productos}
                        value={lin.producto_id}
                        onChange={(nextId) =>
                          setManLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, producto_id: nextId } : row)),
                          )
                        }
                        placeholder="Buscar por código, nombre o código de barras…"
                        required
                      />
                    </div>
                    <label>
                      Cantidad *
                      <SmartNumberInput
                        decimals={3}
                        min={0.001}
                        value={lin.cantidad}
                        onChange={(val) =>
                          setManLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, cantidad: val } : row)),
                          )
                        }
                        placeholder="0.000"
                        required
                      />
                    </label>
                    <label>
                      Costo unit. (opcional)
                      <SmartNumberInput
                        decimals={4}
                        min={0}
                        value={lin.costo_unitario}
                        onChange={(val) =>
                          setManLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, costo_unitario: val } : row)),
                          )
                        }
                        placeholder="Usa costo actual"
                      />
                    </label>
                    <label>
                      Lote (opcional)
                      <input
                        value={lin.lote}
                        onChange={(e) =>
                          setManLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, lote: e.target.value } : row)),
                          )
                        }
                      />
                    </label>
                    {manLineas.length > 1 ? (
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => setManLineas((prev) => prev.filter((_, i) => i !== idx))}
                      >
                        Quitar
                      </button>
                    ) : null}
                  </div>
                ))}
              </div>
              <div className="actions" style={{ justifyContent: "flex-end" }}>
                <button type="submit" className="button" disabled={savingManifiesto || jornadaEstado !== "ABIERTA"}>
                  {savingManifiesto ? "Ingresando…" : "Registrar Manifiesto en Bodega Seca"}
                </button>
              </div>
            </form>
          ) : null}

          <div>
            <h3 style={{ marginBottom: "0.5rem" }}>Historial de manifiestos en Bodega Seca ({manifiestos.length})</h3>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Manifiesto" sortKey="codigo" sortConfig={manSort} onSort={sortMan} />
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={manSort} onSort={sortMan} />
                    <SortableTh label="Proveedor / Origen" sortKey="proveedor_nombre" sortConfig={manSort} onSort={sortMan} />
                    <th>Productos ingresados</th>
                    <SortableTh label="Registrado por" sortKey="creado_por_nombre" sortConfig={manSort} onSort={sortMan} />
                  </tr>
                </thead>
                <tbody>
                  {sortedManifiestos.length === 0 ? (
                    <tr>
                      <td colSpan={5}>No hay manifiestos registrados en Bodega Seca.</td>
                    </tr>
                  ) : (
                    sortedManifiestos.map((m) => (
                      <tr key={m.id}>
                        <td className="code-mono"><strong>{m.numero_manifiesto}</strong></td>
                        <td>{fmtDate(m.fecha)}</td>
                        <td>{m.proveedor_origen}</td>
                        <td>
                          {m.lineas.map((l) => (
                            <div key={l.id} style={{ fontSize: "0.85rem" }}>
                              {l.producto_nombre}: <strong>{l.cantidad}</strong> {l.unidad_label}
                              {l.lote ? ` (Lote ${l.lote})` : ""}
                            </div>
                          ))}
                        </td>
                        <td>{m.creado_por_nombre || "—"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      ) : null}

      {stockMinTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 460 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Control de inventario</p>
                <h2>Stock mínimo / máximo · {stockMinTarget.ubicacionNombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setStockMinTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onSaveStockMinimo} noValidate>
                <p style={{ margin: 0 }}>
                  Producto: <strong>{stockMinTarget.productoNombre}</strong>
                </p>
                <label>
                  Stock mínimo en {stockMinTarget.ubicacionNombre} *
                  <SmartNumberInput
                    decimals={3}
                    min={0}
                    value={stockMinTarget.stockMinimo}
                    onChange={(val) =>
                      setStockMinTarget((prev) => (prev ? { ...prev, stockMinimo: val } : null))
                    }
                    required
                  />
                </label>
                <label>
                  Stock máximo (opcional)
                  <SmartNumberInput
                    decimals={3}
                    min={0}
                    value={stockMinTarget.stockMaximo}
                    onChange={(val) =>
                      setStockMinTarget((prev) => (prev ? { ...prev, stockMaximo: val } : null))
                    }
                    placeholder="Opcional"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setStockMinTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={savingStockMin}>
                    {savingStockMin ? "Guardando…" : "Guardar límites"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {transferTarget && canOperate ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 540 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Traslado entre bodegas</p>
                <h2>Trasladar: {transferTarget.producto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setTransferTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onSubmitTransfer} noValidate>
                <div
                  className="filter-grid"
                  style={{
                    padding: "0.75rem",
                    borderRadius: 8,
                    background: "#f8fafc",
                    border: "1px solid var(--line)",
                  }}
                >
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Bodega origen</p>
                    <strong>{transferTarget.ubicacion_nombre || "Bodega Normal"}</strong>
                  </div>
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Lote / Vence</p>
                    <strong>
                      {transferTarget.lote || "Sin lote"} · {fmtDate(transferTarget.fecha_vencimiento)}
                    </strong>
                  </div>
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Disponible</p>
                    <strong>
                      {Number(transferTarget.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                      {transferTarget.unidad === "libra" ? "LB" : "UN"}
                    </strong>
                  </div>
                </div>
                <label>
                  Bodega destino *
                  <select
                    value={transferDestinoId}
                    onChange={(e) => setTransferDestinoId(e.target.value)}
                    required
                  >
                    <option value="">Selecciona bodega destino…</option>
                    {ubicaciones
                      .filter((u) => u.id !== transferTarget.ubicacion_id)
                      .map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.nombre}
                          {u.tipo === "bodega_seca" ? " (Solo Pollolandia)" : ""}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Cantidad a trasladar ({transferTarget.unidad === "libra" ? "Libras" : "Unidades"}) *
                  <SmartNumberInput
                    decimals={3}
                    min={0.001}
                    max={Number(transferTarget.cantidad)}
                    value={transferQty}
                    onChange={setTransferQty}
                    placeholder={`Máx. ${Number(transferTarget.cantidad)}`}
                    required
                  />
                </label>
                <label>
                  Nota / Motivo (opcional)
                  <input
                    value={transferNota}
                    onChange={(e) => setTransferNota(e.target.value)}
                    placeholder="Ej. Reubicación a Cuarto Frío o reabastecimiento interno"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setTransferTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button button-danger" disabled={savingTransfer}>
                    {savingTransfer ? "Trasladando…" : "Confirmar traslado"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {mermaTarget && canDamage ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 540 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Registro de merma / pérdida</p>
                <h2>Merma: {mermaTarget.producto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setMermaTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <div
                role="alert"
                style={{
                  padding: "0.7rem 0.9rem",
                  marginBottom: "0.9rem",
                  borderRadius: 8,
                  background: "#fef2f2",
                  border: "1px solid #fca5a5",
                  color: "#991b1b",
                  fontSize: "0.88rem",
                }}
              >
                <strong>Aviso importante:</strong> Esta salida descontará inmediatamente el stock vendible y se reflejará en el{" "}
                <strong>Costo de Mermas</strong> en contabilidad y Kárdex.
              </div>
              <form className="stack" onSubmit={onSubmitMerma} noValidate>
                <div
                  className="filter-grid"
                  style={{
                    padding: "0.75rem",
                    borderRadius: 8,
                    background: "#f8fafc",
                    border: "1px solid var(--line)",
                  }}
                >
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Bodega</p>
                    <strong>{mermaTarget.ubicacion_nombre || "Bodega Normal"}</strong>
                  </div>
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Lote / Vence</p>
                    <strong>
                      {mermaTarget.lote || "Sin lote"} · {fmtDate(mermaTarget.fecha_vencimiento)}
                    </strong>
                  </div>
                  <div>
                    <p className="perm-help" style={{ margin: 0 }}>Disponible</p>
                    <strong>
                      {Number(mermaTarget.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                      {mermaTarget.unidad === "libra" ? "LB" : "UN"}
                    </strong>
                  </div>
                </div>
                <label>
                  Cantidad de merma / pérdida ({mermaTarget.unidad === "libra" ? "Libras" : "Unidades"}) *
                  <SmartNumberInput
                    decimals={3}
                    min={0.001}
                    max={Number(mermaTarget.cantidad)}
                    value={mermaQty}
                    onChange={setMermaQty}
                    placeholder={`Máx. ${Number(mermaTarget.cantidad)}`}
                    required
                  />
                </label>
                <label>
                  Motivo obligatorio (mín. 5 caracteres) *
                  <input
                    value={mermaNota}
                    onChange={(e) => {
                      setMermaNota(e.target.value)
                      if (mermaError) setMermaError("")
                    }}
                    placeholder="Ej. Producto vencido, daño físico en empaque, ruptura de cadena de frío"
                  />
                </label>
                {mermaError ? (
                  <div className="notice notice-error" role="alert">
                    {mermaError}
                  </div>
                ) : null}
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setMermaTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button button-danger" disabled={savingMerma}>
                    {savingMerma ? "Registrando…" : "Registrar merma / pérdida"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {tab === "recepciones" ? (
        <div className="stack">
          <section className="panel">
            <h2>Compras pendientes de comprobación física ({pendientes.length})</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Compara lo facturado contra lo recibido físicamente en báscula (unidades, libras, lote, vencimiento y cestas) antes de liberar el stock al Kárdex.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Código" sortKey="codigo" sortConfig={pendSort} onSort={sortPend} />
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={pendSort} onSort={sortPend} />
                    <SortableTh label="Proveedor" sortKey="proveedor_nombre" sortConfig={pendSort} onSort={sortPend} />
                    <SortableTh label="Factura / Guía" sortKey="numero_documento" sortConfig={pendSort} onSort={sortPend} />
                    <SortableTh label="Ubicación" sortKey="ubicacion" sortConfig={pendSort} onSort={sortPend} />
                    <SortableTh label="Cestas" sortKey="cestas_esperadas" sortConfig={pendSort} onSort={sortPend} align="right" />
                    <SortableTh label="Ítems" sortKey="lineas_count" sortConfig={pendSort} onSort={sortPend} align="right" />
                    <SortableTh label="Total" sortKey="total_factura" sortConfig={pendSort} onSort={sortPend} align="right" />
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedPendientes.length === 0 ? (
                    <tr>
                      <td colSpan={10}>No hay compras pendientes de comprobación física en Bodega.</td>
                    </tr>
                  ) : (
                    sortedPendientes.map((c, idx) => (
                      <tr key={c.id}>
                        <td className="muted">{idx + 1}</td>
                        <td className="code-mono">
                          <strong>{c.codigo}</strong>
                          {c.aprobada_con_anomalias ? (
                            <div><span className="badge-pill badge-warn">Con anomalías</span></div>
                          ) : null}
                        </td>
                        <td>{fmtDate(c.fecha)}</td>
                        <td><strong>{c.proveedor_nombre}</strong></td>
                        <td className="code-mono">{c.numero_factura}</td>
                        <td><span className="badge-pill badge-info">{c.ubicacion_nombre}</span></td>
                        <td className="num">{c.cestas_facturadas}</td>
                        <td className="num">{c.lineas.length}</td>
                        <td className="num"><strong>{money(c.total)}</strong></td>
                        <td>
                          {canVerifyReception ? (
                            <button
                              type="button"
                              className="button"
                              disabled={jornadaEstado !== "ABIERTA"}
                              title={jornadaEstado !== "ABIERTA" ? "Abre la jornada de Bodega primero" : undefined}
                              onClick={() => openVerification(c)}
                            >
                              Verificar recepción física
                            </button>
                          ) : (
                            <span className="badge-pill badge-warn">Solo Bodega / Gerencia</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {recientesConfirmadas.length > 0 ? (
            <section className="panel">
              <h2>Últimas recepciones confirmadas en Bodega</h2>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <SortableTh label="Código" sortKey="codigo" sortConfig={confSort} onSort={sortConf} />
                      <SortableTh label="Proveedor / Factura" sortKey="proveedor_nombre" sortConfig={confSort} onSort={sortConf} />
                      <SortableTh label="Confirmada por" sortKey="confirmada_por_nombre" sortConfig={confSort} onSort={sortConf} />
                      <SortableTh label="Cestas (Fact / Rec)" sortKey="cestas_recibidas" sortConfig={confSort} onSort={sortConf} />
                      <SortableTh label="Estado" sortKey="estado_recepcion" sortConfig={confSort} onSort={sortConf} />
                      <SortableTh label="Observaciones" sortKey="observaciones_recepcion" sortConfig={confSort} onSort={sortConf} />
                    </tr>
                  </thead>
                  <tbody>
                    {sortedConfirmadas.map((c) => (
                      <tr key={c.id}>
                        <td className="code-mono">{c.codigo}</td>
                        <td>
                          <strong>{c.proveedor_nombre}</strong>
                          <div className="perm-help">Fact. {c.numero_factura}</div>
                        </td>
                        <td>
                          <div>{c.recibido_por_nombre || "—"}</div>
                          <div className="perm-help">{c.recibido_en ? fmtDateTime(c.recibido_en) : "—"}</div>
                        </td>
                        <td>
                          {c.cestas_facturadas} / <strong>{c.cestas_recibidas ?? c.cestas_facturadas}</strong>
                        </td>
                        <td>
                          {c.tiene_discrepancias ? (
                            <span className="badge-pill badge-warn">Con discrepancias</span>
                          ) : (
                            <span className="badge-pill badge-ok">Conforme</span>
                          )}
                        </td>
                        <td>{c.nota_recepcion || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </div>
      ) : null}

      {tab === "existencias" ? (
      <TableFullscreenContainer title="Existencias por Bodega">
      <section className="panel">
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h2>
              Existencias actuales por bodega ({groupedStock.length}
              {filteredStock.length > groupedStock.length ? ` · ${filteredStock.length} lotes` : ""})
            </h2>
            <p className="perm-help">
              Bodega Normal, Cuarto Frío y Bodega Seca (exclusiva para Pollolandia) llevan existencias y Kárdex separados.
            </p>
          </div>
          <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap", alignItems: "end" }}>
            <label style={{ minWidth: "180px" }}>
              Filtrar por bodega
              <select value={bodegaFilter} onChange={(e) => setBodegaFilter(e.target.value)}>
                <option value="todas">Todas las bodegas</option>
                <option value="bodega_principal">Bodega Normal</option>
                <option value="cuarto_frio">Cuarto Frío</option>
                <option value="bodega_seca">Bodega Seca (Solo Pollolandia)</option>
              </select>
            </label>
            <label style={{ minWidth: "240px" }}>
              Buscar en bodega
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Producto, código, lote o barra…"
              />
            </label>
          </div>
        </div>
        {groupedStock.some((g) => g.bajo_stock_minimo) ? (
          <div className="notice notice-error" style={{ marginBottom: "0.75rem", display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
            <span>
              <strong>Abastecimiento requerido:</strong>{" "}
              {groupedStock.filter((g) => g.bajo_stock_minimo).length} producto(s) por debajo del stock mínimo.
            </span>
            <a href="/alertas" className="button button-quiet" style={{ padding: "0.25rem 0.65rem", fontSize: "0.82rem" }}>
              Ver alertas
            </a>
          </div>
        ) : null}
        <div className="table-scroll">
          <table className="table-compact">
            <thead>
              <tr>
                <th>#</th>
                <SortableTh label="Bodega" sortKey="ubicacion_nombre" sortConfig={stockSort} onSort={sortStock} />
                <SortableTh label="Código" sortKey="producto_codigo" sortConfig={stockSort} onSort={sortStock} />
                <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={stockSort} onSort={sortStock} />
                <SortableTh label="Lote" sortKey="lote" sortConfig={stockSort} onSort={sortStock} />
                <SortableTh label="Vence" sortKey="vence" sortConfig={stockSort} onSort={sortStock} />
                <SortableTh label="Disponible" sortKey="cantidadTotal" sortConfig={stockSort} onSort={sortStock} align="right" />
                <SortableTh label="Mín. / Máx." sortKey="stock_minimo" sortConfig={stockSort} onSort={sortStock} align="right" />
                {canOperate || canDamage ? <th>Acción</th> : null}
              </tr>
            </thead>
            <tbody>
              {sortedGroupedStock.length === 0 ? (
                <tr>
                  <td colSpan={canOperate || canDamage ? 9 : 8}>No hay existencias registradas en esta bodega.</td>
                </tr>
              ) : (
                sortedGroupedStock.map((group, idx) => {
                  const single = group.items.length === 1 ? group.items[0] : null
                  const isExpanded = Boolean(expandedProducts[group.key])
                  const nextExpiry = group.items.find((i) => i.fecha_vencimiento)?.fecha_vencimiento ?? null
                  const unitLabel = group.unidad === "libra" ? "LB" : "UN"
                  return (
                    <Fragment key={group.key}>
                      <tr style={group.bajo_stock_minimo ? { background: "rgba(220, 38, 38, 0.05)" } : undefined}>
                        <td className="muted">{idx + 1}</td>
                        <td>
                          <span
                            className={`badge-pill ${
                              group.ubicacion_tipo === "bodega_seca"
                                ? "badge-warn"
                                : group.ubicacion_tipo === "cuarto_frio"
                                ? "badge-info"
                                : ""
                            }`}
                          >
                            {group.ubicacion_nombre}
                          </span>
                        </td>
                        <td className="code-mono">{group.producto_codigo || "—"}</td>
                        <td>
                          <strong>{group.producto_nombre}</strong>
                          {group.bajo_stock_minimo ? (
                            <span
                              className="badge-pill"
                              style={{
                                marginLeft: "0.4rem",
                                background: "rgba(220, 38, 38, 0.14)",
                                color: "#991b1b",
                                fontSize: "0.7rem",
                              }}
                            >
                              Stock bajo
                            </span>
                          ) : group.sobre_stock_maximo ? (
                            <span
                              className="badge-pill"
                              title="Supera el stock máximo sugerido (solo informativo)"
                              style={{
                                marginLeft: "0.4rem",
                                background: "rgba(37, 99, 235, 0.1)",
                                color: "#1d4ed8",
                                fontSize: "0.7rem",
                              }}
                            >
                              Sobre máx.
                            </span>
                          ) : null}
                        </td>
                        <td>
                          {single ? (
                            single.lote || "—"
                          ) : (
                            <button
                              type="button"
                              className="badge-pill badge-info"
                              style={{ border: "none", cursor: "pointer" }}
                              onClick={() => toggleExpandProduct(group.key)}
                              title="Ver detalle por lote/vencimiento"
                            >
                              {group.items.length} lotes {isExpanded ? "▾" : "▸"}
                            </button>
                          )}
                        </td>
                        <td>
                          {single ? (
                            fmtDate(single.fecha_vencimiento)
                          ) : nextExpiry ? (
                            <span title="Vencimiento más próximo">Próx: {fmtDate(nextExpiry)}</span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="num">
                          <strong style={group.bajo_stock_minimo ? { color: "#991b1b" } : undefined}>
                            {group.cantidadTotal.toLocaleString("es-HN", { maximumFractionDigits: 3 })} {unitLabel}
                          </strong>
                        </td>
                        <td className="num">
                          <div>
                            {Number(group.stock_minimo) > 0
                              ? `${Number(group.stock_minimo).toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unitLabel}`
                              : "—"}
                          </div>
                          {group.stock_maximo !== null && Number(group.stock_maximo) > 0 ? (
                            <div className="perm-help">
                              máx. {Number(group.stock_maximo).toLocaleString("es-HN", { maximumFractionDigits: 3 })} {unitLabel}
                            </div>
                          ) : null}
                        </td>
                        {canOperate || canDamage ? (
                          <td>
                            <div className="table-actions">
                              {single ? (
                                <>
                                  {canOperate ? (
                                    <button
                                      type="button"
                                      className="button button-quiet button-sm"
                                      disabled={jornadaEstado !== "ABIERTA"}
                                      title={
                                        jornadaEstado !== "ABIERTA"
                                          ? "Abre la jornada de Bodega para editar existencias"
                                          : undefined
                                      }
                                      onClick={() => openEdit(single)}
                                    >
                                      Editar
                                    </button>
                                  ) : null}
                                  {canOperate && group.ubicacion_id ? (
                                    <button
                                      type="button"
                                      className="button button-quiet button-sm"
                                      onClick={() =>
                                        setStockMinTarget({
                                          productoId: group.producto,
                                          productoNombre: group.producto_nombre,
                                          ubicacionId: group.ubicacion_id as number,
                                          ubicacionNombre: group.ubicacion_nombre,
                                          stockMinimo: group.stock_minimo || "0",
                                          stockMaximo: group.stock_maximo ?? "",
                                        })
                                      }
                                    >
                                      Límites
                                    </button>
                                  ) : null}
                                  {canOperate ? (
                                    <button
                                      type="button"
                                      className="button button-danger button-sm"
                                      disabled={jornadaEstado !== "ABIERTA"}
                                      title={
                                        jornadaEstado !== "ABIERTA"
                                          ? "Abre la jornada de Bodega para trasladar mercadería"
                                          : "Trasladar a otra bodega"
                                      }
                                      onClick={() => openTransfer(single)}
                                    >
                                      Trasladar
                                    </button>
                                  ) : null}
                                  {canDamage ? (
                                    <button
                                      type="button"
                                      className="button button-danger button-sm"
                                      disabled={jornadaEstado !== "ABIERTA"}
                                      title={
                                        jornadaEstado !== "ABIERTA"
                                          ? "Abre la jornada de Bodega para registrar merma"
                                          : "Registrar merma o pérdida"
                                      }
                                      onClick={() => openMerma(single)}
                                    >
                                      Merma / Pérdida
                                    </button>
                                  ) : null}
                                </>
                              ) : (
                                <>
                                  <button
                                    type="button"
                                    className="button button-quiet button-sm"
                                    onClick={() => toggleExpandProduct(group.key)}
                                  >
                                    {isExpanded ? "Ocultar lotes" : `Ver lotes (${group.items.length})`}
                                  </button>
                                  {canOperate && group.ubicacion_id ? (
                                    <button
                                      type="button"
                                      className="button button-quiet button-sm"
                                      onClick={() =>
                                        setStockMinTarget({
                                          productoId: group.producto,
                                          productoNombre: group.producto_nombre,
                                          ubicacionId: group.ubicacion_id as number,
                                          ubicacionNombre: group.ubicacion_nombre,
                                          stockMinimo: group.stock_minimo || "0",
                                          stockMaximo: group.stock_maximo ?? "",
                                        })
                                      }
                                    >
                                      Límites
                                    </button>
                                  ) : null}
                                </>
                              )}
                            </div>
                          </td>
                        ) : null}
                      </tr>
                      {!single && isExpanded
                        ? group.items.map((ex, subIdx) => (
                            <tr key={ex.id} style={{ background: "#f8fafc" }}>
                              <td className="muted" style={{ paddingLeft: "1.5rem" }}>
                                {idx + 1}.{subIdx + 1}
                              </td>
                              <td className="muted">
                                {ex.ubicacion_nombre || "Bodega Normal"}
                              </td>
                              <td className="code-mono muted">{ex.producto_codigo || "—"}</td>
                              <td className="code-mono">{ex.codigo_barra || "—"}</td>
                              <td>{ex.lote || "—"}</td>
                              <td>{fmtDate(ex.fecha_vencimiento)}</td>
                              <td className="num">
                                {Number(ex.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })} {unitLabel}
                              </td>
                              <td className="num muted">—</td>
                              {canOperate || canDamage ? (
                                <td>
                                  <div className="table-actions">
                                    {canOperate ? (
                                      <button
                                        type="button"
                                        className="button button-quiet button-sm"
                                        disabled={jornadaEstado !== "ABIERTA"}
                                        title={
                                          jornadaEstado !== "ABIERTA"
                                            ? "Abre la jornada de Bodega para editar existencias"
                                            : undefined
                                        }
                                        onClick={() => openEdit(ex)}
                                      >
                                        Editar
                                      </button>
                                    ) : null}
                                    {canOperate ? (
                                      <button
                                        type="button"
                                        className="button button-danger button-sm"
                                        disabled={jornadaEstado !== "ABIERTA"}
                                        title={
                                          jornadaEstado !== "ABIERTA"
                                            ? "Abre la jornada de Bodega para trasladar mercadería"
                                            : "Trasladar a otra bodega"
                                        }
                                        onClick={() => openTransfer(ex)}
                                      >
                                        Trasladar
                                      </button>
                                    ) : null}
                                    {canDamage ? (
                                      <button
                                        type="button"
                                        className="button button-danger button-sm"
                                        disabled={jornadaEstado !== "ABIERTA"}
                                        title={
                                          jornadaEstado !== "ABIERTA"
                                            ? "Abre la jornada de Bodega para registrar merma"
                                            : "Registrar merma o pérdida"
                                        }
                                        onClick={() => openMerma(ex)}
                                      >
                                        Merma / Pérdida
                                      </button>
                                    ) : null}
                                  </div>
                                </td>
                              ) : null}
                            </tr>
                          ))
                        : null}
                    </Fragment>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
      </TableFullscreenContainer>
      ) : null}

      {tab === "movimientos" ? (
      <section className="panel">
        <h2>Últimos movimientos de bodega ({movimientos.length})</h2>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <SortableTh label="Fecha" sortKey="fecha" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Tipo" sortKey="tipo" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Lote / Barra" sortKey="lote" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Cantidad" sortKey="cantidad" sortConfig={movSort} onSort={sortMov} align="right" />
                <SortableTh label="Usuario" sortKey="usuario" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Nota" sortKey="nota" sortConfig={movSort} onSort={sortMov} />
              </tr>
            </thead>
            <tbody>
              {sortedMovimientos.length === 0 ? (
                <tr>
                  <td colSpan={8}>Sin movimientos recientes.</td>
                </tr>
              ) : (
                sortedMovimientos.map((m, idx) => (
                  <tr key={m.id}>
                    <td className="muted">{idx + 1}</td>
                    <td>{fmtDateTime(m.creado_en)}</td>
                    <td>
                      <span
                        className={
                          m.tipo === "ingreso" || m.tipo === "retorno"
                            ? "badge-pill badge-ok"
                            : m.tipo === "ajuste"
                              ? "badge-pill badge-warn"
                              : "badge-pill badge-info"
                        }
                      >
                        {m.tipo_label}
                      </span>
                    </td>
                    <td>
                      <strong>{m.producto_nombre}</strong>
                    </td>
                    <td>
                      {m.lote ? <span>Lote {m.lote}</span> : "—"}
                      {m.codigo_barra ? <div className="code-mono">{m.codigo_barra}</div> : null}
                    </td>
                    <td className="num">
                      {Number(m.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })} {m.unidad_label}
                    </td>
                    <td>{m.creado_por_nombre || "—"}</td>
                    <td>{m.nota || "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
      ) : null}

      {tab === "mermas" ? (
        <div style={{ display: "grid", gap: "1rem" }}>
          <section className="panel">
            <h2>Mermas y productos dañados reportados en ruta ({mermasData?.mermas_ruta_count ?? 0})</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Unidades reportadas como dañadas al regresar de ruta. No se suman al inventario disponible para la venta.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={mrSort} onSort={sortMR} />
                    <SortableTh label="Producto" sortKey="producto" sortConfig={mrSort} onSort={sortMR} />
                    <SortableTh label="Cantidad" sortKey="cantidad" sortConfig={mrSort} onSort={sortMR} align="right" />
                    <SortableTh label="Vendedor" sortKey="vendedor" sortConfig={mrSort} onSort={sortMR} />
                    <SortableTh label="Camión / Ruta" sortKey="ruta" sortConfig={mrSort} onSort={sortMR} />
                    <SortableTh label="Motivo" sortKey="motivo" sortConfig={mrSort} onSort={sortMR} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={mrSort} onSort={sortMR} />
                  </tr>
                </thead>
                <tbody>
                  {sortedMermasRuta.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay productos dañados reportados en ruta.</td>
                    </tr>
                  ) : (
                    sortedMermasRuta.map((m) => (
                      <tr key={m.id}>
                        <td>{fmtDate(m.fecha)}</td>
                        <td>
                          {m.codigo ? <span className="code-mono" style={{ marginRight: "0.35rem" }}>{m.codigo}</span> : null}
                          <strong>{m.producto}</strong>
                        </td>
                        <td className="num" style={{ color: "#b91c1c", fontWeight: 700 }}>
                          {Number(m.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                          {m.unidad === "libra" ? "LB" : "UN"}
                        </td>
                        <td>{m.vendedor}</td>
                        <td>
                          <strong>{m.vehiculo}</strong>
                          <div className="perm-help">{m.ruta}</div>
                        </td>
                        <td>{m.motivo}</td>
                        <td>
                          <span className="badge-pill badge-warn">{m.estado}</span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel">
            <h2>Salidas por producto dañado en Bodega ({mermasData?.movimientos_danado_count ?? 0})</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={mdSort} onSort={sortMD} />
                    <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={mdSort} onSort={sortMD} />
                    <SortableTh label="Cantidad" sortKey="cantidad" sortConfig={mdSort} onSort={sortMD} align="right" />
                    <SortableTh label="Costo Total" sortKey="costo_total" sortConfig={mdSort} onSort={sortMD} align="right" />
                    <SortableTh label="Ubicación" sortKey="ubicacion_nombre" sortConfig={mdSort} onSort={sortMD} />
                    <SortableTh label="Usuario" sortKey="usuario_nombre" sortConfig={mdSort} onSort={sortMD} />
                    <SortableTh label="Nota" sortKey="nota" sortConfig={mdSort} onSort={sortMD} />
                  </tr>
                </thead>
                <tbody>
                  {sortedMermasDanado.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay salidas por dañado registradas.</td>
                    </tr>
                  ) : (
                    sortedMermasDanado.map((m) => (
                      <tr key={m.id}>
                        <td>{fmtDateTime(m.fecha)}</td>
                        <td>
                          {m.codigo ? <span className="code-mono" style={{ marginRight: "0.35rem" }}>{m.codigo}</span> : null}
                          <strong>{m.producto}</strong>
                        </td>
                        <td className="num" style={{ color: "#b91c1c", fontWeight: 700 }}>
                          {Number(m.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                          {m.unidad === "libra" ? "LB" : "UN"}
                        </td>
                        <td className="num">L {Number(m.costo_total).toLocaleString("es-HN", { minimumFractionDigits: 2 })}</td>
                        <td>{m.ubicacion}</td>
                        <td>{m.usuario}</td>
                        <td>{m.nota || "—"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel">
            <h2>Solicitudes de ajuste de inventario ({mermasData?.pendientes_ajuste_count ?? 0} pendientes)</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Fecha" sortKey="creado_en" sortConfig={ajSort} onSort={sortAj} />
                    <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={ajSort} onSort={sortAj} />
                    <SortableTh label="Ubicación" sortKey="ubicacion_nombre" sortConfig={ajSort} onSort={sortAj} />
                    <SortableTh label="Actual" sortKey="cantidad_actual" sortConfig={ajSort} onSort={sortAj} align="right" />
                    <SortableTh label="Propuesto" sortKey="cantidad_propuesta" sortConfig={ajSort} onSort={sortAj} align="right" />
                    <SortableTh label="Motivo" sortKey="motivo" sortConfig={ajSort} onSort={sortAj} />
                    <SortableTh label="Estado" sortKey="estado_label" sortConfig={ajSort} onSort={sortAj} />
                    {canVerifyReception ? <th>Acción</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {sortedAjustes.length === 0 ? (
                    <tr>
                      <td colSpan={canVerifyReception ? 8 : 7}>No hay solicitudes de ajuste registradas.</td>
                    </tr>
                  ) : (
                    sortedAjustes.map((a) => (
                      <tr key={a.id}>
                        <td>{fmtDateTime(a.creado_en)}</td>
                        <td>
                          {a.codigo ? <span className="code-mono" style={{ marginRight: "0.35rem" }}>{a.codigo}</span> : null}
                          <strong>{a.producto}</strong>
                        </td>
                        <td>{a.ubicacion}</td>
                        <td className="num">{Number(a.cantidad_actual).toLocaleString("es-HN", { maximumFractionDigits: 3 })}</td>
                        <td className="num"><strong>{Number(a.cantidad_propuesta).toLocaleString("es-HN", { maximumFractionDigits: 3 })}</strong></td>
                        <td>{a.motivo}</td>
                        <td><span className="badge-pill">{a.estado_label}</span></td>
                        {canVerifyReception ? (
                          <td>
                            {a.estado === "pendiente_aprobacion" ? (
                              <div className="actions" style={{ gap: "0.35rem" }}>
                                <button type="button" className="button button-sm" onClick={() => void onDecideAjuste(a.id, true)}>
                                  Aprobar
                                </button>
                                <button type="button" className="button button-danger button-sm" onClick={() => void onDecideAjuste(a.id, false)}>
                                  Rechazar
                                </button>
                              </div>
                            ) : (
                              "—"
                            )}
                          </td>
                        ) : null}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : null}
      {tab === "conteo" ? (
        <ConteoFisicoPanel
          ubicaciones={ubicaciones}
          onConciliado={() => {
            void loadAll()
          }}
        />
      ) : null}
    </div>
  )
}
