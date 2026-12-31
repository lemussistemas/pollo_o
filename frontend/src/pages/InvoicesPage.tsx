import { useCallback, useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Link, Navigate } from "react-router-dom"

import {
  ApiError,
  DEFAULT_EMISOR_FISCAL_SAR,
  api,
  fetchConfiguracionFiscalSAR,
  fetchCuentasBancarias,
  resolverCodigoBarra,
  type EmisorFiscalSAR,
} from "../api.ts"
import { AsociarCodigoBarraModal, type ResolucionCodigoEncontrado } from "../components/AsociarCodigoBarraModal.tsx"
import type { CuentaBancaria, Producto } from "../types.ts"
import { QuickGuideButton } from "../components/QuickGuideButton.tsx"
import { getLocalDateISO } from "../date.ts"
import { useAuth } from "../auth/useAuth.ts"
import { SearchableSelect } from "../components/SearchableSelect.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import {
  emptyDesglose,
  hasAnyDesglose,
  type DesgloseBilletes,
} from "../components/BillDenominationInputs.tsx"
import { CheckoutModal, type VoucherExtraRow } from "../components/CheckoutModal.tsx"
import { InvoiceSheet, type AbonoPayload, type Documento } from "../components/InvoiceSheet.tsx"
import { AnularCompensarModal, type AnularCompensarPayload } from "../components/AnularCompensarModal.tsx"
import { DevolucionClientePanel } from "../components/DevolucionClientePanel.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"

type Punto = { id: number; code: string; name: string }

type ClienteOpt = {
  id: number
  nombre: string
  rtn?: string
  es_consumidor_final?: boolean
  credito_habilitado: boolean
  limite_credito: string | null
  credito_usado: string
}

type PendienteItem = {
  id: number
  key?: string
  origen_tipo?: "despacho" | "pos"
  despacho_linea_id?: number | null
  existencia_id?: number | null
  punto_name?: string
  codigo_articulo?: string
  codigo_barra?: string
  codigos_barra?: string[]
  producto_nombre: string
  unidad: string
  unidad_medida?: string
  lote: string
  fecha_vencimiento: string | null
  vehiculo_nombre: string
  fecha: string
  despachado: string
  facturado: string
  pendiente: string
  precio: string | null
  precio_base?: string | null
  precio_minimo_ganancia?: string | null
  ubicacion_tipo?: string
  solo_pollolandia?: boolean
  tipo_impuesto?: string
  tasa_impuesto?: string
}

type AlertaSencillo = {
  denominacion: string
  etiqueta: string
  cantidad_actual: number
  cantidad_minima: number
  faltante: number
}

type CajaAbiertaResumen = {
  id: number
  punto_id: number
  punto_nombre: string
  usuario_apertura: string
  fecha_apertura: string
  desglose_actual: DesgloseBilletes
  alertas_sencillo: AlertaSencillo[]
  tiene_alerta_sencillo: boolean
}

type RangoItem = {
  id: number
  tipo: string
  serie: string
  cai: string
  fecha_limite: string
  desde: number
  hasta: number
  siguiente: number
  activo: boolean
}

type DiaPayload = {
  puntos: Punto[]
  clientes: ClienteOpt[]
  pendientes: PendienteItem[]
  facturas: Documento[]
  empresa: string
  rangos: RangoItem[]
  cuenta: { facturas: number; saldo: string; limite: string | null; credito_habilitado: boolean } | null
  caja_abierta?: CajaAbiertaResumen | null
}

type HistoricoPayload = {
  empresa: string
  puntos: Punto[]
  total_count: number
  facturas: Documento[]
}

type CatalogoBodegaItem = {
  id: number
  codigo: string
  nombre: string
  unidad: string
  unidad_codigo: string
  stock_bodega: string
}

type SolicitudReabastecimientoItem = {
  id: number
  codigo: string
  punto_id: number
  punto_nombre: string
  estado: "pendiente" | "aprobada" | "rechazada"
  estado_label: string
  nota: string
  comentario_gerencia: string
  solicitado_por_nombre: string
  decidido_por_nombre: string
  creado_en: string
  decidido_en: string | null
  lineas: {
    id: number
    producto_id: number
    producto_codigo: string
    producto_nombre: string
    unidad: string
    cantidad_solicitada: string
    cantidad_aprobada: string | null
  }[]
}

type ReabastecimientoPayload = {
  catalogo: CatalogoBodegaItem[]
  solicitudes: SolicitudReabastecimientoItem[]
}

function money(val: string | number | null | undefined) {
  if (val === null || val === undefined || val === "") return "—"
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return n.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtDateTime(val: string | null | undefined) {
  if (!val) return "—"
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

export function InvoicesPage() {
  const { user, can } = useAuth()
  const allowed = can("facturacion.pdv") || can("facturacion.ruta") || can("contabilidad.libros")
  const canOperate = can("facturacion.pdv", "operate")
  const roleCode = user?.role?.code || ""
  const isGerenciaOrContabilidad = roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador"

  const [tab, setTab] = useState<"historico" | "nueva" | "devoluciones">("historico")

  // Historical global view (no filter required upfront!)
  const [historico, setHistorico] = useState<HistoricoPayload | null>(null)
  const [histQ, setHistQ] = useState("")
  const [histPunto, setHistPunto] = useState("")
  const [histCanal, setHistCanal] = useState("")
  const [histEstado, setHistEstado] = useState("")
  const [histDesde, setHistDesde] = useState("")
  const [histHasta, setHistHasta] = useState("")
  const [histOrden, setHistOrden] = useState<"fecha_desc" | "fecha_asc">("fecha_desc")
  const [selectedDoc, setSelectedDoc] = useState<Documento | null>(null)
  const [emisorFiscal, setEmisorFiscal] = useState<EmisorFiscalSAR>(DEFAULT_EMISOR_FISCAL_SAR)
  const [histAnularTarget, setHistAnularTarget] = useState<(Documento & { canal?: string }) | null>(null)
  const [histAnularBusy, setHistAnularBusy] = useState(false)
  const [barcodeScan, setBarcodeScan] = useState("")
  const [resolvingScan, setResolvingScan] = useState(false)
  const [scanFeedback, setScanFeedback] = useState("")
  const [unknownScanCode, setUnknownScanCode] = useState("")
  const [showAsociarModal, setShowAsociarModal] = useState(false)
  const barcodeScanRef = useRef<HTMLInputElement>(null)
  const [cuentasBancarias, setCuentasBancarias] = useState<CuentaBancaria[]>([])
  const [cuentaBancariaTransferId, setCuentaBancariaTransferId] = useState("")
  const [vouchersExtra, setVouchersExtra] = useState<VoucherExtraRow[]>([])

  // New PDV invoice view
  const [puntoId, setPuntoId] = useState("")
  const [clienteId, setClienteId] = useState("")
  const [searchAllClients, setSearchAllClients] = useState(false)
  const [allClients, setAllClients] = useState<ClienteOpt[]>([])
  const [fecha, setFecha] = useState(() => getLocalDateISO())
  const [dia, setDia] = useState<DiaPayload | null>(null)
  const [prodSearch, setProdSearch] = useState("")
  const [qtys, setQtys] = useState<Record<string, string>>({})
  const [condicionVenta, setCondicionVenta] = useState<"contado" | "credito">("contado")
  const [efectivo, setEfectivo] = useState("")
  const [transferencia, setTransferencia] = useState("")
  const [refTransferencia, setRefTransferencia] = useState("")
  const [llevaCai, setLlevaCai] = useState(false)
  const [cfLoading, setCfLoading] = useState(false)
  const [showCheckout, setShowCheckout] = useState(false)
  const [desgloseEntrada, setDesgloseEntrada] = useState<DesgloseBilletes>(() => emptyDesglose())
  const [desgloseSalida, setDesgloseSalida] = useState<DesgloseBilletes>(() => emptyDesglose())

  // Reabastecimiento a Gerencia modal & estado reciente
  const [reabData, setReabData] = useState<ReabastecimientoPayload | null>(null)
  const [showReabModal, setShowReabModal] = useState(false)
  const [reabSearch, setReabSearch] = useState("")
  const [reabQtys, setReabQtys] = useState<Record<number, string>>({})
  const [reabNota, setReabNota] = useState("")
  const [reabSaving, setReabSaving] = useState(false)

  // Fiscal range form
  const [rangoTipo, setRangoTipo] = useState("FACTURA")
  const [rangoSerie, setRangoSerie] = useState("")
  const [rangoCai, setRangoCai] = useState("")
  const [rangoLimite, setRangoLimite] = useState("")
  const [rangoDesde, setRangoDesde] = useState("1")
  const [rangoHasta, setRangoHasta] = useState("100")

  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)
  const submittingRef = useRef(false)
  const draftClientUuidRef = useRef<string>(crypto.randomUUID())

  useEffect(() => {
    let active = true
    void fetchConfiguracionFiscalSAR()
      .then((res) => {
        if (active && res?.emisor) {
          setEmisorFiscal({ ...DEFAULT_EMISOR_FISCAL_SAR, ...res.emisor })
        }
      })
      .catch(() => {
        // Mantiene valores oficiales por defecto del emisor
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!selectedDoc) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        setSelectedDoc(null)
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [selectedDoc])

  const loadHistorico = useCallback(async () => {
    const params = new URLSearchParams()
    if (histQ.trim()) params.set("q", histQ.trim())
    if (histPunto) params.set("punto", histPunto)
    if (histCanal) params.set("canal", histCanal)
    if (histEstado) params.set("estado", histEstado)
    if (histDesde) params.set("desde", histDesde)
    if (histHasta) params.set("hasta", histHasta)
    params.set("orden", histOrden)
    const qs = params.toString()
    const data = await api<HistoricoPayload>(`/api/facturacion/historico/${qs ? `?${qs}` : ""}`)
    setHistorico(data)
    if (!puntoId && data.puntos.length > 0) {
      const userObj = user as (typeof user & { punto_venta_id?: number; punto_venta?: { id: number } }) | null
      const assignedId = userObj?.punto_venta_id ?? userObj?.punto_venta?.id
      const isGerencia = Boolean(user?.role?.name?.toLowerCase().includes("gerencia"))
      const savedId = window.localStorage.getItem("pollo_o_last_punto_id")

      let chosen = ""
      if (!isGerencia && assignedId && data.puntos.some((p) => p.id === assignedId)) {
        chosen = String(assignedId)
      } else if (savedId && data.puntos.some((p) => String(p.id) === savedId)) {
        chosen = savedId
      } else {
        const sala = data.puntos.find((p) => p.name.toLowerCase().includes("sala de ventas"))
        chosen = String((sala ?? data.puntos[0]).id)
      }
      setPuntoId(chosen)
    }
    return data
  }, [histQ, histPunto, histCanal, histEstado, histDesde, histHasta, histOrden, puntoId, user])

  useEffect(() => {
    if (puntoId) {
      window.localStorage.setItem("pollo_o_last_punto_id", puntoId)
    }
  }, [puntoId])

  useEffect(() => {
    if (!searchAllClients || allClients.length > 0) return
    void api<{ results?: ClienteOpt[] } | ClienteOpt[]>("/api/clientes/?page_size=500")
      .then((res) => {
        const list = Array.isArray(res) ? res : (res.results ?? [])
        setAllClients(list)
      })
      .catch(() => {
        // Fallback silencioso a clientes del punto
      })
  }, [searchAllClients, allClients.length])

  const loadDia = useCallback(async (): Promise<DiaPayload | null> => {
    if (!can("facturacion.pdv") || !puntoId) return null
    const params = new URLSearchParams({ punto: puntoId })
    if (clienteId) params.set("cliente", clienteId)
    const data = await api<DiaPayload>(`/api/facturacion/facturas/?${params.toString()}`)
    setDia(data)
    return data
  }, [can, puntoId, clienteId])

  const loadReabastecimientos = useCallback(async () => {
    if (!puntoId) return
    const data = await api<ReabastecimientoPayload>(`/api/bodega/reabastecimientos/?punto=${puntoId}`)
    setReabData(data)
  }, [puntoId])

  useEffect(() => {
    if (!allowed) return
    void loadHistorico().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el histórico de facturas."),
    )
    void fetchCuentasBancarias()
      .then((res) => setCuentasBancarias(res.cuentas || []))
      .catch(() => {})
  }, [allowed, loadHistorico])

  useEffect(() => {
    if (!allowed || tab !== "nueva") return
    void loadDia().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el punto de venta."),
    )
    void loadReabastecimientos().catch(() => {})
  }, [allowed, tab, loadDia, loadReabastecimientos])

  const { sortedItems: sortedFacturas, sortConfig: facSort, requestSort: sortFac } = useSortableData(
    historico?.facturas ?? [],
    {
      factura: (f) => (f.numero ? `${f.serie}-${f.numero}` : f.codigo),
      punto: (f) => f.punto?.name || "",
      condicion: (f) => f.condicion || f.forma_pago || "",
      estado: (f) => f.estado || "",
    },
  )

  if (!allowed) return <Navigate to="/" replace />

  const activeClientes = searchAllClients && allClients.length > 0 ? allClients : (dia?.clientes ?? [])
  const selectedPuntoName = dia?.puntos.find((p) => String(p.id) === puntoId)?.name || "este punto"
  const selectedCliente =
    activeClientes.find((c) => String(c.id) === clienteId) ??
    allClients.find((c) => String(c.id) === clienteId) ??
    dia?.clientes.find((c) => String(c.id) === clienteId) ??
    null
  const esConsumidorFinal = Boolean(selectedCliente?.es_consumidor_final)
  const limiteCredito = Number(selectedCliente?.limite_credito || 0)
  const creditoDisponible = Boolean(!esConsumidorFinal && selectedCliente?.credito_habilitado && limiteCredito > 0)
  const creditoUsado = Number(selectedCliente?.credito_usado || 0)
  const creditoRestante = Math.max(0, limiteCredito - creditoUsado)

  const getItemKey = (item: PendienteItem) => item.key ?? String(item.id)

  const hasCliente = Boolean(clienteId)
  const hasProductos = (dia?.pendientes ?? []).some((item) => Number(qtys[getItemKey(item)] || "0") > 0)

  const { subtotalBase, totalIsv, totalCalculado } = (dia?.pendientes ?? []).reduce(
    (acc, item) => {
      const q = Number(qtys[getItemKey(item)] || "0")
      const p = Number(item.precio || "0")
      if (q > 0 && p > 0) {
        const base = Math.round(q * p * 100) / 100
        const tasa = Number(item.tasa_impuesto || "0")
        const imp = Math.round((base * tasa) / 100 * 100) / 100
        acc.subtotalBase += base
        acc.totalIsv += imp
        acc.totalCalculado += base + imp
      }
      return acc
    },
    { subtotalBase: 0, totalIsv: 0, totalCalculado: 0 },
  )

  const transferNum = Number(transferencia) || 0
  const vouchersExtraTotal = vouchersExtra.reduce((acc, v) => acc + (Number(v.monto) || 0), 0)
  const transferTotal = transferNum + vouchersExtraTotal
  const faltanteEfectivo = Math.max(0, Math.round((totalCalculado - transferTotal) * 100) / 100)
  const efectivoRecibido = Number(efectivo) || 0
  const efectivoAplicado = Math.min(efectivoRecibido, faltanteEfectivo)
  const pagoTotal = Math.round((efectivoAplicado + transferTotal) * 100) / 100
  const saldoCalculado = Math.max(0, Math.round((totalCalculado - pagoTotal) * 100) / 100)

  async function onSelectConsumidorFinal() {
    if (!puntoId) return
    setCfLoading(true)
    setError("")
    try {
      const res = await api<DiaPayload & { consumidor_final_id: number }>("/api/facturacion/consumidor-final/", {
        method: "POST",
        body: JSON.stringify({ punto_id: Number(puntoId) }),
      })
      setDia(res)
      setClienteId(String(res.consumidor_final_id))
      setCondicionVenta("contado")
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo asignar Consumidor Final.")
    } finally {
      setCfLoading(false)
    }
  }

  function onSelectCondicion(next: "contado" | "credito") {
    if (next === "credito" && !creditoDisponible) return
    setCondicionVenta(next)
    if (next === "credito") {
      setEfectivo("")
      setTransferencia("")
      setRefTransferencia("")
      setCuentaBancariaTransferId("")
      setVouchersExtra([])
      setDesgloseEntrada(emptyDesglose())
      setDesgloseSalida(emptyDesglose())
      setShowCheckout(false)
    }
  }

  function onPagoExacto() {
    const faltante = Math.max(0, totalCalculado - transferTotal)
    setEfectivo(faltante.toFixed(2))
    setDesgloseSalida(emptyDesglose())
  }

  async function onSubmitReabastecimiento(event: FormEvent) {
    event.preventDefault()
    if (!puntoId) return
    const lineas = Object.entries(reabQtys)
      .filter(([, q]) => Number(q) > 0)
      .map(([prodId, q]) => ({ producto_id: Number(prodId), cantidad: q }))
    if (lineas.length === 0) {
      setError("Indica la cantidad solicitada en al menos un producto.")
      return
    }
    setReabSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ solicitud: SolicitudReabastecimientoItem }>("/api/bodega/reabastecimientos/", {
        method: "POST",
        body: JSON.stringify({
          punto_id: Number(puntoId),
          nota: reabNota,
          lineas,
        }),
      })
      setShowReabModal(false)
      setReabQtys({})
      setReabNota("")
      setReabSearch("")
      setSuccess(
        `Solicitud ${res.solicitud.codigo} enviada a Gerencia. Cuando sea aprobada, el inventario se trasladará automáticamente desde Bodega Principal a ${selectedPuntoName}.`,
      )
      await loadReabastecimientos()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo enviar la solicitud a Gerencia.")
    } finally {
      setReabSaving(false)
    }
  }

  const filteredPendientes = (dia?.pendientes ?? []).filter((item) => {
    const term = prodSearch.trim().toLowerCase()
    if (!term) return true
    return (
      item.producto_nombre.toLowerCase().includes(term) ||
      (item.codigo_articulo || "").toLowerCase().includes(term) ||
      (item.codigo_barra || "").toLowerCase().includes(term) ||
      (item.codigos_barra ?? []).some((cb) => cb.toLowerCase().includes(term)) ||
      (item.lote || "").toLowerCase().includes(term)
    )
  })

  function formatScanQty(val: number): string {
    const rounded = Math.round(val * 1000) / 1000
    return String(rounded)
  }

  function findLocalPendingMatch(pendientesList: PendienteItem[], rawCode: string): PendienteItem | null {
    const lower = rawCode.trim().toLowerCase()
    if (!lower) return null
    return (
      pendientesList.find((item) => {
        const it = item as PendienteItem & { producto_codigo?: string; codigo?: string }
        return (
          (it.codigos_barra ?? []).some((c) => c.toLowerCase() === lower) ||
          (it.codigo_barra || "").toLowerCase() === lower ||
          (it.codigo_articulo || "").toLowerCase() === lower ||
          (it.producto_codigo || "").toLowerCase() === lower ||
          (it.codigo || "").toLowerCase() === lower
        )
      }) ?? null
    )
  }

  function applyInvoiceDelta(match: PendienteItem, delta: number, labelInfo: string) {
    const key = getItemKey(match)
    const cur = Number(qtys[key] || "0") || 0
    const disp = Number(match.pendiente ?? "0") || 0
    if (cur + delta > disp) {
      setError(`Stock insuficiente para ${match.producto_nombre} (disponible: ${disp}, en factura: ${cur}).`)
      setScanFeedback("")
      return
    }
    const nextQty = formatScanQty(cur + delta)
    setError("")
    setUnknownScanCode("")
    setQtys((prev) => ({ ...prev, [key]: nextQty }))
    setScanFeedback(`${match.producto_nombre}: +${formatScanQty(delta)} (${labelInfo})`)
  }

  function applyInvoiceResolvedScan(pendientesList: PendienteItem[], res: ResolucionCodigoEncontrado) {
    const prod: Producto = res.producto
    const prodCodeLower = (prod.codigo || "").trim().toLowerCase()
    const prodMainBarcodeLower = (prod.codigo_barra || "").trim().toLowerCase()
    const prodAllBarcodes = new Set(
      [
        res.codigo,
        prod.codigo_barra || "",
        ...(prod.codigos_barra ?? []).map((cb) => cb.codigo),
      ]
        .map((c) => c.trim().toLowerCase())
        .filter(Boolean),
    )
    const prodNameLower = prod.nombre.trim().toLowerCase()

    const candidates = pendientesList.filter((item) => {
      if (prodCodeLower && (item.codigo_articulo || "").trim().toLowerCase() === prodCodeLower) {
        return true
      }
      if (prodMainBarcodeLower && (item.codigo_barra || "").trim().toLowerCase() === prodMainBarcodeLower) {
        return true
      }
      if ((item.codigos_barra ?? []).some((c) => prodAllBarcodes.has(c.trim().toLowerCase()))) {
        return true
      }
      return item.producto_nombre.trim().toLowerCase() === prodNameLower
    })

    if (candidates.length === 0) {
      setError(`El producto "${prod.nombre}" no tiene stock disponible para facturar en ${selectedPuntoName}.`)
      setScanFeedback("")
      setUnknownScanCode("")
      return
    }

    const delta =
      res.tipo_match === "peso_variable"
        ? Number(res.peso_detectado || "0") || 0
        : Number(res.factor_conversion || "1") || 1

    const fitCandidate =
      candidates.find((item) => {
        const cur = Number(qtys[getItemKey(item)] || "0") || 0
        const disp = Number(item.pendiente ?? "0") || 0
        return cur + delta <= disp
      }) ?? candidates[0]

    const infoLabel =
      res.tipo_match === "peso_variable"
        ? res.regla_nombre || "peso variable"
        : res.tipo_empaque || "unidad"

    applyInvoiceDelta(fitCandidate, delta, infoLabel)
  }

  async function handleInvoiceBarcodeEnter() {
    const rawCode = barcodeScan.trim()
    if (!rawCode || !dia || resolvingScan) return
    setBarcodeScan("")
    setResolvingScan(true)
    setScanFeedback("")
    setUnknownScanCode("")
    try {
      const res = await resolverCodigoBarra(rawCode)
      if (res.encontrado) {
        applyInvoiceResolvedScan(dia.pendientes, res)
      } else {
        const localMatch = findLocalPendingMatch(dia.pendientes, rawCode)
        if (localMatch) {
          applyInvoiceDelta(localMatch, 1, "coincidencia local")
        } else {
          setError("")
          setUnknownScanCode(rawCode)
        }
      }
    } catch {
      const localMatch = findLocalPendingMatch(dia.pendientes, rawCode)
      if (localMatch) {
        applyInvoiceDelta(localMatch, 1, "modo local")
      } else {
        setError("")
        setUnknownScanCode(rawCode)
      }
    } finally {
      setResolvingScan(false)
      window.setTimeout(() => {
        barcodeScanRef.current?.focus()
      }, 0)
    }
  }

  const filteredCatalogo = (reabData?.catalogo ?? []).filter((prod) => {
    const term = reabSearch.trim().toLowerCase()
    if (!term) return true
    return prod.nombre.toLowerCase().includes(term) || prod.codigo.toLowerCase().includes(term)
  })

  const reabSelectedCount = Object.values(reabQtys).filter((q) => Number(q) > 0).length

  async function sendInvoiceRequest(payloadBody: Record<string, unknown>) {
    const res = await api<DiaPayload & { factura_id: number }>("/api/facturacion/facturas/", {
      method: "POST",
      body: JSON.stringify(payloadBody),
    })
    setDia(res)
    setQtys({})
    draftClientUuidRef.current = crypto.randomUUID()
    setCondicionVenta("contado")
    setEfectivo("")
    setTransferencia("")
    setRefTransferencia("")
    setCuentaBancariaTransferId("")
    setVouchersExtra([])
    setLlevaCai(false)
    setDesgloseEntrada(emptyDesglose())
    setDesgloseSalida(emptyDesglose())
    setShowCheckout(false)
    setSuccess(
      llevaCai
        ? "Factura fiscal con CAI emitida correctamente."
        : "Comprobante interno (sin CAI) emitido correctamente.",
    )
    const createdDoc = res.facturas.find((f) => f.id === res.factura_id) || null
    if (createdDoc) setSelectedDoc(createdDoc)
    await loadHistorico()
    setTab("historico")
  }

  async function onEmitInvoice(event: FormEvent) {
    event.preventDefault()
    if (submittingRef.current) return
    if (!puntoId || !clienteId) {
      setError("Selecciona primero el punto de venta y el cliente.")
      return
    }
    const lineas = (dia?.pendientes ?? [])
      .filter((item) => Number(qtys[getItemKey(item)] || "0") > 0)
      .map((item) => {
        const cantidad = qtys[getItemKey(item)]
        if (item.origen_tipo === "pos" || item.existencia_id) {
          return { existencia_id: item.existencia_id ?? item.id, cantidad }
        }
        return { despacho_linea_id: item.despacho_linea_id ?? item.id, cantidad }
      })
    if (lineas.length === 0) {
      setError("Indica la cantidad a facturar en al menos un producto.")
      return
    }
    if (condicionVenta === "contado" && saldoCalculado > 0.009) {
      setError(
        `En condición CONTADO el pago debe cubrir el total de la factura (${money(totalCalculado)}). Si el cliente dejará saldo pendiente, selecciona CRÉDITO.`,
      )
      return
    }
    if (efectivoAplicado > 0 && !dia?.caja_abierta) {
      setError(
        `No hay una caja abierta en ${selectedPuntoName}. Abre un turno de caja en "Caja y CxC" antes de facturar en efectivo.`,
      )
      return
    }
    const pagos: {
      forma: string
      monto: string
      referencia?: string
      banco?: string
      cuenta_bancaria_id?: number
      numero_cheque?: string
      banco_emisor_cheque?: string
    }[] = []
    if (efectivoAplicado > 0) pagos.push({ forma: "efectivo", monto: efectivoAplicado.toFixed(2) })
    if (transferNum > 0) {
      pagos.push({
        forma: "transferencia",
        monto: transferNum.toFixed(2),
        referencia: refTransferencia,
        cuenta_bancaria_id: cuentaBancariaTransferId ? Number(cuentaBancariaTransferId) : undefined,
      })
    }
    for (const v of vouchersExtra) {
      const m = Number(v.monto) || 0
      if (m > 0) {
        pagos.push({
          forma: v.forma || "voucher",
          banco: v.banco || "atlantida",
          cuenta_bancaria_id: v.cuenta_bancaria_id ? Number(v.cuenta_bancaria_id) : undefined,
          numero_cheque: v.forma === "cheque" ? v.numero_cheque : undefined,
          banco_emisor_cheque: v.forma === "cheque" ? v.banco_emisor_cheque : undefined,
          monto: m.toFixed(2),
          referencia: v.referencia,
        })
      }
    }

    submittingRef.current = true
    setSaving(true)
    setError("")
    setSuccess("")
    const payloadBody: Record<string, unknown> = {
      client_uuid: draftClientUuidRef.current,
      punto_id: Number(puntoId),
      cliente_id: Number(clienteId),
      fecha,
      lleva_cai: llevaCai,
      lineas,
      pagos,
    }
    if (efectivoAplicado > 0 && hasAnyDesglose(desgloseEntrada)) {
      payloadBody.desglose_entrada = desgloseEntrada
    }
    if (efectivoAplicado > 0 && hasAnyDesglose(desgloseSalida)) {
      payloadBody.desglose_salida = desgloseSalida
    }
    try {
      await sendInvoiceRequest(payloadBody)
    } catch (cause: unknown) {
      if (
        cause instanceof ApiError &&
        cause.status === 409 &&
        typeof cause.payload === "object" &&
        cause.payload !== null &&
        (cause.payload as { code?: unknown }).code === "POSIBLE_DUPLICADO"
      ) {
        const msg =
          (cause.payload as { detail?: string }).detail ||
          "Ya existe una factura reciente por el mismo monto para este cliente. ¿Deseas emitirla de todos modos?"
        if (window.confirm(msg)) {
          try {
            await sendInvoiceRequest({ ...payloadBody, confirmar_duplicado: true })
            return
          } catch (retryCause: unknown) {
            setError(retryCause instanceof ApiError ? retryCause.message : "No se pudo emitir la factura.")
            return
          }
        }
        return
      }
      setError(cause instanceof ApiError ? cause.message : "No se pudo emitir la factura.")
    } finally {
      submittingRef.current = false
      setSaving(false)
    }
  }

  async function onSaveRange(event: FormEvent) {
    event.preventDefault()
    if (!puntoId) {
      setError("Selecciona un punto de venta.")
      return
    }
    if (!/^\d{3}-\d{3}-\d{2}$/.test(rangoSerie.trim())) {
      setError("Formato de serie SAR inválido. Usa XXX-XXX-XX (ej. 000-001-01).")
      return
    }
    if (!rangoCai.trim()) {
      setError("Ingresa el código CAI.")
      return
    }
    if (!rangoLimite) {
      setError("Selecciona la fecha límite de emisión.")
      return
    }
    const desdeNum = Number(rangoDesde)
    const hastaNum = Number(rangoHasta)
    if (!rangoDesde.trim() || !Number.isFinite(desdeNum) || desdeNum < 1) {
      setError("Ingresa el número inicial del rango (Desde).")
      return
    }
    if (!rangoHasta.trim() || !Number.isFinite(hastaNum) || hastaNum < desdeNum) {
      setError("El número final (Hasta) debe ser mayor o igual al inicial.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<DiaPayload>("/api/facturacion/rangos/", {
        method: "POST",
        body: JSON.stringify({
          punto_id: Number(puntoId),
          cliente_id: clienteId ? Number(clienteId) : null,
          tipo: rangoTipo,
          serie: rangoSerie,
          cai: rangoCai,
          fecha_limite: rangoLimite,
          desde: Number(rangoDesde),
          hasta: Number(rangoHasta),
        }),
      })
      setDia(res)
      setRangoSerie("")
      setRangoCai("")
      setSuccess("Rango fiscal guardado para el punto de venta.")
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar el rango fiscal.")
    } finally {
      setSaving(false)
    }
  }

  async function onAnular(id: number, payload: AnularCompensarPayload, isRouteOverride?: boolean) {
    setError("")
    const isRoute =
      isRouteOverride !== undefined
        ? isRouteOverride
        : Boolean(selectedDoc && (selectedDoc as Documento & { canal?: string }).canal === "ruta")
    const url = isRoute ? `/api/facturacion/ruta/${id}/anular/` : `/api/facturacion/facturas/${id}/anular/`
    await api(url, { method: "POST", body: JSON.stringify(payload) })
    setSuccess(
      payload.accion === "compensar"
        ? "Compensación / Nota de Ajuste generada."
        : payload.accion === "eliminar"
          ? "Comprobante interno eliminado."
          : "Factura anulada.",
    )
    setSelectedDoc(null)
    await Promise.all([loadHistorico(), loadDia()])
  }

  async function onAbono(id: number, payload: AbonoPayload) {
    setError("")
    const isRoute = selectedDoc && (selectedDoc as Documento & { canal?: string }).canal === "ruta"
    const url = isRoute ? `/api/facturacion/ruta/${id}/abonos/` : `/api/facturacion/facturas/${id}/abonos/`
    await api(url, { method: "POST", body: JSON.stringify(payload) })
    setSuccess("Abono registrado.")
    const [hist] = await Promise.all([loadHistorico(), loadDia()])
    if (selectedDoc && selectedDoc.id === id) {
      const updated = hist.facturas.find((f) => f.id === id)
      if (updated) setSelectedDoc(updated)
    }
  }

  async function onNota(id: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) {
    setError("")
    await api(`/api/facturacion/facturas/${id}/notas/`, {
      method: "POST",
      body: JSON.stringify({ motivo, fecha, lineas }),
    })
    setSuccess("Nota de crédito emitida.")
    const [hist] = await Promise.all([loadHistorico(), loadDia()])
    if (selectedDoc && selectedDoc.id === id) {
      const updated = hist.facturas.find((f) => f.id === id)
      if (updated) setSelectedDoc(updated)
    }
  }

  const hasSarAlert = (dia?.rangos ?? []).filter((r) => r.activo).some((r) => {
    const restantes = Math.max(r.hasta - r.siguiente + 1, 0)
    const diffDays = Math.floor((new Date(r.fecha_limite).getTime() - Date.now()) / 86400000)
    return restantes < 50 || diffDays < 7
  })
  const sarAlerts = (dia?.rangos ?? [])
    .filter((r) => r.activo)
    .flatMap((r) => {
      const alerts: { key: string; critica: boolean; msg: string }[] = []
      const restantes = Math.max(r.hasta - r.siguiente + 1, 0)
      const diffDays = Math.ceil((new Date(`${r.fecha_limite}T23:59:59`).getTime() - Date.now()) / 86400000)
      if (restantes <= 0) {
        alerts.push({ key: `${r.id}-agotado`, critica: true, msg: `CAI ${r.cai} agotado (0 correlativos restantes).` })
      } else if (restantes < 50) {
        alerts.push({ key: `${r.id}-bajo`, critica: false, msg: `CAI ${r.cai}: quedan solo ${restantes} correlativos.` })
      }
      if (diffDays < 0) {
        alerts.push({ key: `${r.id}-vencido`, critica: true, msg: `CAI ${r.cai} vencido (${r.fecha_limite}).` })
      } else if (diffDays < 7) {
        alerts.push({ key: `${r.id}-vence`, critica: false, msg: `CAI ${r.cai} vence en ${diffDays} día(s) (${r.fecha_limite}).` })
      }
      return alerts
    })

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Facturación · Depósito Olanchito</p>
          <h1>Facturas e histórico general</h1>
          <p className="lede">
            Consulta al instante las últimas facturas emitidas en cualquier punto o ruta, o emite una nueva factura de punto de venta.
          </p>
        </div>
        <div className="actions">
          <QuickGuideButton screen="facturas" />
          {canOperate ? (
            <button
              type="button"
              className="button"
              onClick={() => setTab(tab === "nueva" ? "historico" : "nueva")}
            >
              {tab === "nueva" ? "Ver histórico general" : "+ Nueva factura"}
            </button>
          ) : null}
        </div>
      </header>

      {hasSarAlert && sarAlerts.length > 0 ? (
        <div
          role="alert"
          style={{
            border: `1px solid ${sarAlerts.some((a) => a.critica) ? "#dc2626" : "#d97706"}`,
            background: sarAlerts.some((a) => a.critica)
              ? "rgba(220, 38, 38, 0.08)"
              : "rgba(217, 119, 6, 0.1)",
            color: sarAlerts.some((a) => a.critica) ? "#991b1b" : "#92400e",
            borderRadius: "8px",
            padding: "0.75rem 1rem",
            marginBottom: "1rem",
            display: "grid",
            gap: "0.2rem",
          }}
        >
          <strong>Alerta SAR / CAI</strong>
          {sarAlerts.map((a) => (
            <span key={a.key}>{a.msg}</span>
          ))}
        </div>
      ) : null}

      <nav className="account-tabs" aria-label="Vistas de facturación">
        <button
          type="button"
          className={tab === "historico" ? "active" : ""}
          onClick={() => setTab("historico")}
        >
          Histórico de facturas ({historico?.total_count ?? 0})
        </button>
        {can("facturacion.pdv") ? (
          <button type="button" className={tab === "nueva" ? "active" : ""} onClick={() => setTab("nueva")}>
            Emitir factura en punto de venta
          </button>
        ) : null}
        <button type="button" className={tab === "devoluciones" ? "active" : ""} onClick={() => setTab("devoluciones")}>
          Devoluciones de clientes
        </button>
      </nav>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {tab === "historico" ? (
        <div className="stack">
          <TableFullscreenContainer title="Facturas emitidas">
            <div className="stack">
              <section className="panel">
                <div className="filter-grid">
                  <label>
                    Buscar factura o cliente
                <input
                  value={histQ}
                  onChange={(e) => setHistQ(e.target.value)}
                  placeholder="Código, cliente o punto…"
                />
              </label>
              <label>
                Punto de venta (opcional)
                <select value={histPunto} onChange={(e) => setHistPunto(e.target.value)}>
                  <option value="">Todos los puntos</option>
                  {historico?.puntos.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Canal / Origen
                <select value={histCanal} onChange={(e) => setHistCanal(e.target.value)}>
                  <option value="">Todos (PDV + Ruta + Android)</option>
                  <option value="pdv">Punto de venta</option>
                  <option value="ruta">Ruta / Móvil</option>
                </select>
              </label>
              <label>
                Estado
                <select value={histEstado} onChange={(e) => setHistEstado(e.target.value)}>
                  <option value="">Todos</option>
                  <option value="vigente">Vigente</option>
                  <option value="anulada">Anulada</option>
                </select>
              </label>
              <label>
                Ordenar por fecha
                <select
                  value={histOrden}
                  onChange={(e) => setHistOrden(e.target.value as "fecha_desc" | "fecha_asc")}
                >
                  <option value="fecha_desc">Más recientes primero</option>
                  <option value="fecha_asc">Más antiguas primero</option>
                </select>
              </label>
              <label>
                Desde fecha
                <input type="date" value={histDesde} onChange={(e) => setHistDesde(e.target.value)} />
              </label>
              <label>
                Hasta fecha
                <input type="date" value={histHasta} onChange={(e) => setHistHasta(e.target.value)} />
              </label>
            </div>
          </section>

          <section className="panel">
            <h2>
              Últimas facturas emitidas ({histOrden === "fecha_desc" ? "más recientes primero" : "más antiguas primero"})
            </h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Factura" sortKey="factura" sortConfig={facSort} onSort={sortFac} />
                    <SortableTh label="Fecha" sortKey="fecha" sortConfig={facSort} onSort={sortFac} />
                    <SortableTh label="Dónde se facturó" sortKey="punto" sortConfig={facSort} onSort={sortFac} />
                    <SortableTh label="Cliente" sortKey="cliente_nombre" sortConfig={facSort} onSort={sortFac} />
                    <SortableTh label="Condición / Pago" sortKey="condicion" sortConfig={facSort} onSort={sortFac} />
                    <SortableTh label="Total" sortKey="total" sortConfig={facSort} onSort={sortFac} align="right" />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={facSort} onSort={sortFac} />
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {!historico || sortedFacturas.length === 0 ? (
                    <tr>
                      <td colSpan={9}>No hay facturas registradas todavía.</td>
                    </tr>
                  ) : (
                    sortedFacturas.map((fac, idx) => (
                      <tr key={fac.id}>
                        <td className="muted">{idx + 1}</td>
                        <td className="code-mono">
                          {fac.numero ? `${fac.serie}-${fac.numero}` : fac.codigo}
                        </td>
                        <td>{fmtDate(fac.fecha)}</td>
                        <td>
                          <strong>{fac.punto.name}</strong>
                          <div>
                            {fac.origen === "android" ? (
                              <span className="badge-pill badge-info">Android · Ruta</span>
                            ) : (
                              <span className="perm-help">{fac.vehiculo_nombre || "Punto de venta"}</span>
                            )}
                          </div>
                        </td>
                        <td>
                          <strong>{fac.cliente.nombre}</strong>
                          <div className="perm-help">{fac.cliente.codigo}</div>
                        </td>
                        <td>
                          {fac.condicion === "credito" ? "Crédito" : "Contado"} · {fac.forma_pago}
                        </td>
                        <td className="num">
                          <strong>{money(fac.total)}</strong>
                        </td>
                        <td>
                          <span className={fac.estado === "vigente" ? "badge-pill badge-ok" : "badge-pill badge-danger"}>
                            {fac.estado === "vigente" ? "Vigente" : "Anulada"}
                          </span>
                        </td>
                        <td style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                          <button type="button" className="button button-quiet" onClick={() => setSelectedDoc(fac)}>
                            Ver / Imprimir
                          </button>
                          {isGerenciaOrContabilidad && fac.estado === "vigente" ? (
                            <button
                              type="button"
                              className="button button-danger"
                              onClick={() => setHistAnularTarget(fac as Documento & { canal?: string })}
                            >
                              Anular / Compensar
                            </button>
                          ) : null}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
            </div>
          </TableFullscreenContainer>
        </div>
      ) : null}

      {tab === "nueva" ? (
        <div className="stack">
          {dia && !dia.caja_abierta ? (
            <div className="low-change-banner" style={{ borderColor: "#dc2626", background: "#fef2f2", color: "#7f1d1d" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                <div>
                  <strong style={{ color: "#991b1b" }}>Caja cerrada en {selectedPuntoName}</strong>
                  <div style={{ fontSize: "0.9rem" }}>
                    Para facturar en efectivo es obligatorio tener un turno de caja abierto en este punto de venta.
                  </div>
                </div>
                <Link to="/caja" className="button">
                  Abrir caja en Caja y CxC
                </Link>
              </div>
            </div>
          ) : null}

          {dia?.caja_abierta?.tiene_alerta_sencillo ? (
            <div className="low-change-banner" role="status">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                <strong>Alerta de Sencillo / Cambio Bajo en {selectedPuntoName}</strong>
                <Link to="/caja" className="button button-quiet">
                  Ver billetes en Caja
                </Link>
              </div>
              <div className="low-change-chips">
                {(dia.caja_abierta?.alertas_sencillo ?? []).map((al) => (
                  <span key={al.denominacion} className="low-change-chip">
                    {al.etiqueta}: {al.cantidad_actual} disp. (mín. {al.cantidad_minima})
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          <section className={!hasCliente ? "pos-step-card pos-step-focused" : "pos-step-card"}>
            <div className="pos-step-head">
              <div className="pos-step-title">
                <span className="pos-step-num">1</span>
                <h2>Punto de venta y cliente</h2>
              </div>
              <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
                {canOperate ? (
                  <button
                    type="button"
                    className={esConsumidorFinal ? "button" : "button button-quiet"}
                    disabled={!puntoId || cfLoading}
                    onClick={() => void onSelectConsumidorFinal()}
                  >
                    {cfLoading ? "Asignando…" : "Consumidor Final (Contado)"}
                  </button>
                ) : null}
                {selectedCliente ? (
                  <span className={creditoDisponible ? "badge-pill badge-info" : "badge-pill badge-muted"}>
                    {esConsumidorFinal
                      ? "CONSUMIDOR FINAL · RTN 00000000000000 (Solo contado)"
                      : creditoDisponible
                        ? `Crédito disponible: ${money(creditoRestante)}`
                        : "Cliente solo contado"}
                  </span>
                ) : (
                  <span className="perm-help">Paso 1: elige un cliente o pulsa "Consumidor Final (Contado)"</span>
                )}
              </div>
            </div>
            <div className="filter-grid">
              <label>
                Punto de venta donde se factura *
                <select
                  value={puntoId}
                  onChange={(e) => {
                    setPuntoId(e.target.value)
                    setClienteId("")
                    setCondicionVenta("contado")
                    setQtys({})
                    draftClientUuidRef.current = crypto.randomUUID()
                    setProdSearch("")
                  }}
                >
                  {dia?.puntos.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="stack" style={{ gap: "0.35rem" }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", flexWrap: "nowrap" }}>
                  <span style={{ fontSize: "0.875rem", fontWeight: 500, whiteSpace: "nowrap" }}>Cliente *</span>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", fontSize: "0.8rem", cursor: "pointer", whiteSpace: "nowrap", margin: 0 }}>
                    <input
                      type="checkbox"
                      style={{ width: "auto", margin: 0 }}
                      checked={searchAllClients}
                      onChange={(e) => setSearchAllClients(e.target.checked)}
                    />
                    Buscar en todos los clientes
                  </label>
                </div>
                <SearchableSelect
                  value={clienteId}
                  onChange={(val) => {
                    setClienteId(val)
                    setCondicionVenta("contado")
                  }}
                  placeholder={
                    searchAllClients
                      ? "Buscar en todos los clientes…"
                      : `Elige un cliente de ${selectedPuntoName}…`
                  }
                  searchPlaceholder="Buscar por nombre, código o RTN…"
                  options={activeClientes.map((c) => ({
                    value: String(c.id),
                    label: c.nombre,
                    sublabel: c.es_consumidor_final
                      ? "RTN 00000000000000 (Contado)"
                      : c.credito_habilitado
                        ? `Crédito L ${c.limite_credito}`
                        : "Contado",
                    keywords: `${(c as ClienteOpt & { rtn?: string; codigo?: string }).rtn ?? ""} ${(c as ClienteOpt & { codigo?: string }).codigo ?? ""}`,
                  }))}
                />
              </div>
              <label>
                Fecha de factura
                <input type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
              </label>
            </div>
          </section>

          <div className="stack">
            <section
              className={
                !hasCliente
                  ? "pos-step-card pos-step-locked"
                  : !hasProductos
                    ? "pos-step-card pos-step-focused"
                    : "pos-step-card"
              }
              aria-disabled={!hasCliente}
            >
              <div className="pos-step-head">
                <div className="pos-step-title">
                  <span className="pos-step-num">2</span>
                  <h2>Mercadería disponible en {selectedPuntoName}</h2>
                </div>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
                  {(dia?.pendientes.length ?? 0) > 0 ? (
                    <input
                      type="search"
                      value={prodSearch}
                      onChange={(e) => setProdSearch(e.target.value)}
                      placeholder="Buscar producto, código o lote…"
                      style={{ minWidth: "220px" }}
                    />
                  ) : null}
                  <button
                    type="button"
                    className="button button-quiet"
                    onClick={() => {
                      void loadDia()
                      void loadReabastecimientos()
                    }}
                  >
                    Actualizar stock
                  </button>
                </div>
              </div>

              <div className="pos-restock-banner">
                <div>
                  <strong style={{ color: "#0c4a6e" }}>¿Necesitas más mercadería en este punto de venta?</strong>
                  <div className="perm-help" style={{ marginTop: "0.15rem" }}>
                    Solicita reabastecimiento directo a Gerencia para que lo apruebe y traslade desde Bodega Principal.
                  </div>
                </div>
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="button"
                    onClick={() => {
                      setError("")
                      setShowReabModal(true)
                      void loadReabastecimientos()
                    }}
                  >
                    + Solicitar producto a Gerencia
                  </button>
                </div>
              </div>

              <div style={{ marginBottom: "0.75rem" }}>
                <label>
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
                      void handleInvoiceBarcodeEnter()
                    }}
                    placeholder={resolvingScan ? "Buscando código…" : "Escanear código de barras..."}
                    autoComplete="off"
                  />
                </label>
                {scanFeedback ? (
                  <p style={{ margin: "0.35rem 0 0", fontSize: "0.84rem", color: "#15803d", fontWeight: 600 }}>
                    ✓ {scanFeedback}
                  </p>
                ) : null}
                {unknownScanCode ? (
                  <div
                    role="status"
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: "0.75rem",
                      flexWrap: "wrap",
                      marginTop: "0.45rem",
                      padding: "0.55rem 0.75rem",
                      borderRadius: 8,
                      background: "#fffbeb",
                      border: "1px solid #f59e0b",
                      color: "#92400e",
                      fontSize: "0.86rem",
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

              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Origen</th>
                      <th>Producto y Lote</th>
                      <th className="num">Disponible</th>
                      <th className="num">Precio</th>
                      <th className="num">Cantidad a facturar</th>
                      <th className="num">Subtotal</th>
                      <th className="num">ISV</th>
                      <th className="num">Total línea</th>
                    </tr>
                  </thead>
                  <tbody>
                    {!dia || dia.pendientes.length === 0 ? (
                      <tr>
                        <td colSpan={8}>
                          <div
                            style={{
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "space-between",
                              gap: "0.75rem",
                              flexWrap: "wrap",
                              padding: "0.65rem 0",
                            }}
                          >
                            <span>No hay mercadería disponible para facturar en {selectedPuntoName}.</span>
                            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                              <Link
                                to={puntoId ? `/despacho?tab=puntos&punto=${puntoId}` : "/despacho?tab=puntos"}
                                className="button button-quiet"
                              >
                                Trasladar producto desde Bodega
                              </Link>
                            </div>
                          </div>
                        </td>
                      </tr>
                    ) : filteredPendientes.length === 0 ? (
                      <tr>
                        <td colSpan={8}>No se encontraron productos que coincidan con "{prodSearch}".</td>
                      </tr>
                    ) : (
                      filteredPendientes.map((item) => {
                        const itemKey = getItemKey(item)
                        const qtyVal = Number(qtys[itemKey] || "0")
                        const priceVal = Number(item.precio || "0")
                        const avail = Number(item.pendiente)
                        const isLowStock = avail <= 5
                        const tasa = Number(item.tasa_impuesto || "0")
                        const base = qtyVal > 0 && priceVal > 0 ? Math.round(qtyVal * priceVal * 100) / 100 : 0
                        const isvLinea = Math.round((base * tasa) / 100 * 100) / 100
                        const totalLinea = base + isvLinea
                        const esBodegaSeca = Boolean(item.solo_pollolandia || item.ubicacion_tipo === "bodega_seca")
                        const esPollolandia = (selectedCliente?.nombre || "").toLowerCase().includes("pollolandia")
                        const bloqueadoPorSeca = esBodegaSeca && Boolean(selectedCliente) && !esPollolandia
                        const pisoGanancia = Number(item.precio_minimo_ganancia || 0)
                        const precioNum = Number(item.precio || 0)
                        const bajoMinimoGanancia = pisoGanancia > 0 && precioNum > 0 && precioNum < pisoGanancia
                        return (
                          <tr
                            key={itemKey}
                            style={
                              bloqueadoPorSeca
                                ? { background: "rgba(220, 38, 38, 0.06)" }
                                : bajoMinimoGanancia
                                ? { background: "rgba(217, 119, 6, 0.06)" }
                                : undefined
                            }
                          >
                            <td>
                              <strong>{item.vehiculo_nombre}</strong>
                              <div className="perm-help">{fmtDate(item.fecha)}</div>
                              {esBodegaSeca ? (
                                <span className="badge-pill badge-warn" style={{ fontSize: "0.7rem" }}>
                                  Bodega Seca · Solo Pollolandia
                                </span>
                              ) : null}
                            </td>
                            <td>
                              {item.codigo_articulo ? <span className="code-mono">{item.codigo_articulo} </span> : null}
                              <strong>{item.producto_nombre}</strong>{" "}
                              <span className={tasa > 0 ? "badge-pill badge-info" : "badge-pill badge-muted"}>
                                {tasa > 0 ? `ISV ${tasa}%` : "Exento"}
                              </span>
                              {item.lote ? (
                                <div className="perm-help">
                                  Lote {item.lote}
                                  {item.fecha_vencimiento ? ` · vence ${fmtDate(item.fecha_vencimiento)}` : ""}
                                </div>
                              ) : null}
                            </td>
                            <td className="num">
                              <span className={isLowStock ? "badge-pill badge-warn" : "badge-pill badge-ok"}>
                                {avail.toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                                {item.unidad === "libra" ? "LB" : "UN"}
                              </span>
                            </td>
                            <td className="num">
                              {item.precio ? (
                                item.precio_base && Number(item.precio_base) > Number(item.precio) ? (
                                  <span>
                                    <span
                                      style={{
                                        textDecoration: "line-through",
                                        color: "#64748b",
                                        fontSize: "0.82rem",
                                        marginRight: "0.35rem",
                                      }}
                                    >
                                      {money(item.precio_base)}
                                    </span>
                                    <strong style={{ color: bajoMinimoGanancia ? "#b45309" : "#059669" }}>
                                      {money(item.precio)}
                                    </strong>
                                  </span>
                                ) : (
                                  money(item.precio)
                                )
                              ) : (
                                "Elige cliente"
                              )}
                              {bajoMinimoGanancia ? (
                                <div style={{ color: "#92400e", fontSize: "0.72rem", fontWeight: 700, marginTop: "0.15rem" }}>
                                  ⚠ Bajo mín. ganancia ({money(pisoGanancia)})
                                </div>
                              ) : null}
                              {bloqueadoPorSeca ? (
                                <div style={{ color: "#991b1b", fontSize: "0.72rem", fontWeight: 700, marginTop: "0.15rem" }}>
                                  ⛔ Solo facturable a Pollolandia
                                </div>
                              ) : null}
                            </td>
                            <td className="num">
                              <SmartNumberInput
                                decimals={item.unidad === "libra" ? 3 : 0}
                                min={0}
                                max={avail}
                                style={{ width: "110px", textAlign: "right" }}
                                value={qtys[itemKey] ?? ""}
                                placeholder="0"
                                onChange={(val) => setQtys({ ...qtys, [itemKey]: val })}
                                onEnter={() => {
                                  if (hasCliente && canOperate && (hasProductos || Number(qtys[itemKey] || "0") > 0)) {
                                    setError("")
                                    setShowCheckout(true)
                                  }
                                }}
                              />
                            </td>
                            <td className="num">{money(base)}</td>
                            <td className="num">
                              {tasa === 0 ? (
                                <span className="badge-pill badge-muted">Exento</span>
                              ) : (
                                money(isvLinea)
                              )}
                            </td>
                            <td className="num">
                              <strong>{money(totalLinea)}</strong>
                            </td>
                          </tr>
                        )
                      })
                    )}
                  </tbody>
                </table>
              </div>

              {reabData && reabData.solicitudes.length > 0 ? (
                <details style={{ marginTop: "0.85rem", paddingTop: "0.75rem", borderTop: "1px solid #f1f5f9" }}>
                  <summary style={{ cursor: "pointer", fontWeight: 700, fontSize: "0.9rem", color: "#334155" }}>
                    Solicitudes recientes de reabastecimiento ({reabData.solicitudes.length})
                  </summary>
                  <div style={{ display: "grid", gap: "0.45rem", marginTop: "0.55rem" }}>
                    {reabData.solicitudes.slice(0, 5).map((sol) => (
                      <div
                        key={sol.id}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: "0.75rem",
                          flexWrap: "wrap",
                          padding: "0.55rem 0.8rem",
                          borderRadius: "8px",
                          background: "#f8fafc",
                          border: "1px solid #e2e8f0",
                        }}
                      >
                        <div>
                          <strong>{sol.codigo}</strong> ·{" "}
                          <span className="perm-help">{fmtDateTime(sol.creado_en)}</span>
                          <div className="perm-help">
                            {sol.lineas
                              .map(
                                (l) =>
                                  `${l.producto_nombre} (${Number(l.cantidad_aprobada ?? l.cantidad_solicitada)} ${l.unidad === "libra" ? "LB" : "UN"})`,
                              )
                              .join(" · ")}
                            {sol.nota ? ` — "${sol.nota}"` : ""}
                            {sol.comentario_gerencia ? ` · Gerencia: ${sol.comentario_gerencia}` : ""}
                          </div>
                        </div>
                        <span
                          className={
                            sol.estado === "aprobada"
                              ? "badge-pill badge-ok"
                              : sol.estado === "rechazada"
                                ? "badge-pill badge-danger"
                                : "badge-pill badge-warn"
                          }
                        >
                          {sol.estado_label}
                        </span>
                      </div>
                    ))}
                  </div>
                </details>
              ) : null}
            </section>

            <section
              className={
                !hasCliente || !hasProductos
                  ? "pos-step-card pos-step-locked"
                  : "pos-step-card pos-step-focused"
              }
              aria-disabled={!hasCliente || !hasProductos}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "1rem",
                  flexWrap: "wrap",
                }}
              >
                <div>
                  <div className="perm-help">
                    Subtotal: {money(subtotalBase)} · ISV: {money(totalIsv)}
                  </div>
                  <div style={{ fontSize: "1.65rem", fontWeight: 800, color: "#0a2540", lineHeight: 1.15 }}>
                    Total a Cobrar: {money(totalCalculado)}
                  </div>
                </div>
                <button
                  type="button"
                  className="button"
                  style={{ fontSize: "1.05rem", padding: "0.75rem 1.4rem" }}
                  disabled={!hasCliente || !hasProductos || !canOperate}
                  onClick={() => {
                    setError("")
                    setShowCheckout(true)
                  }}
                >
                  Cobrar y Emitir Factura (Enter)
                </button>
              </div>
            </section>
          </div>

          <AsociarCodigoBarraModal
            open={showAsociarModal}
            codigo={unknownScanCode}
            onClose={() => {
              setShowAsociarModal(false)
              window.setTimeout(() => {
                barcodeScanRef.current?.focus()
              }, 0)
            }}
            onAsociado={async (res) => {
              const fresh = await loadDia()
              applyInvoiceResolvedScan(fresh?.pendientes ?? dia?.pendientes ?? [], res)
              window.setTimeout(() => {
                barcodeScanRef.current?.focus()
              }, 0)
            }}
          />

          <CheckoutModal
            open={showCheckout}
            onClose={() => setShowCheckout(false)}
            onSubmit={onEmitInvoice}
            saving={saving}
            canOperate={canOperate}
            cuentasBancarias={cuentasBancarias}
            cuentaBancariaTransferId={cuentaBancariaTransferId}
            setCuentaBancariaTransferId={setCuentaBancariaTransferId}
            vouchersExtra={vouchersExtra}
            setVouchersExtra={setVouchersExtra}
            selectedPuntoName={selectedPuntoName}
            selectedClienteNombre={selectedCliente?.nombre || "Cliente"}
            esConsumidorFinal={esConsumidorFinal}
            creditoDisponible={creditoDisponible}
            limiteCredito={limiteCredito}
            creditoRestante={creditoRestante}
            subtotalBase={subtotalBase}
            totalIsv={totalIsv}
            totalCalculado={totalCalculado}
            llevaCai={llevaCai}
            setLlevaCai={setLlevaCai}
            condicionVenta={condicionVenta}
            onSelectCondicion={onSelectCondicion}
            efectivo={efectivo}
            setEfectivo={setEfectivo}
            transferencia={transferencia}
            setTransferencia={setTransferencia}
            refTransferencia={refTransferencia}
            setRefTransferencia={setRefTransferencia}
            onPagoExacto={onPagoExacto}
            cajaAbierta={dia?.caja_abierta ?? null}
            desgloseEntrada={desgloseEntrada}
            setDesgloseEntrada={setDesgloseEntrada}
            desgloseSalida={desgloseSalida}
            setDesgloseSalida={setDesgloseSalida}
            error={error}
          />

          {isGerenciaOrContabilidad ? (
            <details className="panel">
              <summary style={{ cursor: "pointer", fontWeight: 700 }}>
                Configuración de rango fiscal (CAI) para {selectedPuntoName}
              </summary>
              <p className="perm-help" style={{ marginTop: "0.45rem" }}>
                Formato SAR obligatorio: serie <strong>XXX-XXX-XX</strong> (ej. <code>000-001-01</code>) para generar correlativos{" "}
                <code>XXX-XXX-XX-00000000</code>.
              </p>
              <form className="filter-grid" style={{ marginTop: "0.85rem" }} onSubmit={onSaveRange} noValidate>
                <label>
                  Tipo
                  <select value={rangoTipo} onChange={(e) => setRangoTipo(e.target.value)}>
                    <option value="FACTURA">Factura</option>
                    <option value="TALONARIO">Talonario</option>
                  </select>
                </label>
                <label>
                  Serie SAR (XXX-XXX-XX) *
                  <input
                    value={rangoSerie}
                    onChange={(e) => setRangoSerie(e.target.value)}
                    placeholder="000-001-01"
                    pattern="\d{3}-\d{3}-\d{2}"
                    maxLength={10}
                    title="Formato SAR exacto: XXX-XXX-XX (ej. 000-001-01)"
                    required
                  />
                </label>
                <label>
                  CAI *
                  <input value={rangoCai} onChange={(e) => setRangoCai(e.target.value)} required />
                </label>
                <label>
                  Fecha límite *
                  <input type="date" value={rangoLimite} onChange={(e) => setRangoLimite(e.target.value)} required />
                </label>
                <label>
                  Desde *
                  <SmartNumberInput decimals={0} min={1} value={rangoDesde} onChange={setRangoDesde} required />
                </label>
                <label>
                  Hasta *
                  <SmartNumberInput decimals={0} min={1} value={rangoHasta} onChange={setRangoHasta} required />
                </label>
                <button type="submit" className="button button-quiet" disabled={saving}>
                  Guardar rango CAI
                </button>
              </form>
            </details>
          ) : null}

          {showReabModal ? (
            <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="reab-modal-title">
              <div className="modal-window" style={{ maxWidth: 760 }}>
                <div className="modal-titlebar">
                  <div className="modal-titlebar-left">
                    <span className="modal-editing-badge">Solicitud a Gerencia</span>
                    <h2 id="reab-modal-title">Solicitar mercadería para {selectedPuntoName}</h2>
                  </div>
                  <button type="button" className="modal-close-btn" onClick={() => setShowReabModal(false)}>
                    ✕ Cerrar
                  </button>
                </div>
                <div className="modal-body">
                  <form className="stack" onSubmit={onSubmitReabastecimiento} noValidate>
                    <p className="perm-help" style={{ margin: 0 }}>
                      Selecciona del catálogo general de Bodega los productos y cantidades que necesitas. Gerencia recibirá la alerta inmediata para aprobar y trasladar el inventario desde Bodega Principal.
                    </p>
                    <div className="filter-grid">
                      <label>
                        Buscar en catálogo de Bodega
                        <input
                          type="search"
                          value={reabSearch}
                          onChange={(e) => setReabSearch(e.target.value)}
                          placeholder="Nombre o código de producto…"
                        />
                      </label>
                      <label>
                        Nota para Gerencia (opcional)
                        <input
                          value={reabNota}
                          onChange={(e) => setReabNota(e.target.value)}
                          placeholder="Ej. Stock bajo para turno tarde"
                        />
                      </label>
                    </div>

                    <div className="table-scroll" style={{ maxHeight: 340, overflowY: "auto" }}>
                      <table>
                        <thead>
                          <tr>
                            <th>Producto</th>
                            <th className="num">Stock en Bodega Principal</th>
                            <th className="num">Cantidad a solicitar</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredCatalogo.length === 0 ? (
                            <tr>
                              <td colSpan={3}>No hay productos coincidentes en el catálogo de Bodega.</td>
                            </tr>
                          ) : (
                            filteredCatalogo.map((prod) => {
                              const stockNum = Number(prod.stock_bodega)
                              return (
                                <tr key={prod.id}>
                                  <td>
                                    {prod.codigo ? <span className="code-mono">{prod.codigo} </span> : null}
                                    <strong>{prod.nombre}</strong>
                                  </td>
                                  <td className="num">
                                    <span className={stockNum > 0 ? "badge-pill badge-ok" : "badge-pill badge-muted"}>
                                      {stockNum.toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                                      {prod.unidad_codigo}
                                    </span>
                                  </td>
                                  <td className="num">
                                    <SmartNumberInput
                                      decimals={prod.unidad === "libra" ? 3 : 0}
                                      min={0}
                                      style={{ width: "110px", textAlign: "right" }}
                                      placeholder="0"
                                      value={reabQtys[prod.id] ?? ""}
                                      onChange={(val) =>
                                        setReabQtys((prev) => ({ ...prev, [prod.id]: val }))
                                      }
                                    />
                                  </td>
                                </tr>
                              )
                            })
                          )}
                        </tbody>
                      </table>
                    </div>

                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                      <span className="perm-help">
                        Productos seleccionados: <strong>{reabSelectedCount}</strong>
                      </span>
                      <div style={{ display: "flex", gap: "0.5rem" }}>
                        <button type="button" className="button button-quiet" onClick={() => setShowReabModal(false)}>
                          Cancelar
                        </button>
                        <button type="submit" className="button" disabled={reabSaving || reabSelectedCount === 0}>
                          {reabSaving ? "Enviando…" : "Enviar solicitud a Gerencia"}
                        </button>
                      </div>
                    </div>
                  </form>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
      {tab === "devoluciones" ? (
        <DevolucionClientePanel
          facturasVigentes={(historico?.facturas ?? [])
            .filter((f) => f.estado === "vigente")
            .map((f) => ({
              id: f.id,
              codigo: f.codigo,
              fecha: f.fecha,
              cliente_nombre: f.cliente.nombre,
              total: f.total,
              lineas: (f.lineas ?? []).map((l) => ({
                id: l.id,
                descripcion: l.producto_nombre,
                cantidad: l.cantidad,
                precio: l.precio,
                importe: l.importe,
              })),
            }))}
          onResolved={() => {
            void Promise.all([loadHistorico(), loadDia()])
          }}
        />
      ) : null}
      {selectedDoc ? (
        <div
          className="invoice-modal-backdrop fixed inset-0 z-50"
          role="dialog"
          aria-modal="true"
          aria-label={`Detalle de factura ${selectedDoc.numero ? `${selectedDoc.serie}-${selectedDoc.numero}` : selectedDoc.codigo}`}
          onClick={(e) => {
            if (e.target === e.currentTarget) setSelectedDoc(null)
          }}
        >
          <div className="invoice-modal-card">
            <div className="invoice-modal-header no-print">
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                <h2 style={{ margin: 0, fontSize: "1.05rem", color: "#0f172a" }}>
                  {selectedDoc.lleva_cai && selectedDoc.numero
                    ? `Factura ${selectedDoc.serie}-${selectedDoc.numero}`
                    : `Documento ${selectedDoc.codigo}`}
                </h2>
                <span
                  className={
                    selectedDoc.estado === "anulada" ? "badge-pill badge-danger" : "badge-pill badge-ok"
                  }
                >
                  {selectedDoc.estado === "anulada" ? "Anulada" : "Vigente"}
                </span>
              </div>
              <button
                type="button"
                className="invoice-modal-close"
                aria-label="Cerrar modal"
                title="Cerrar (Esc)"
                onClick={() => setSelectedDoc(null)}
              >
                ✕
              </button>
            </div>
            <div className="invoice-modal-body">
              <InvoiceSheet
                factura={selectedDoc}
                empresa={historico?.empresa || "Depósito Olanchito"}
                emisor={emisorFiscal}
                cuentasBancarias={cuentasBancarias}
                canAct={canOperate}
                onAnular={onAnular}
                onAbono={onAbono}
                onNota={onNota}
              />
            </div>
          </div>
        </div>
      ) : null}

      <AnularCompensarModal
        open={Boolean(histAnularTarget)}
        facturaCodigo={
          histAnularTarget
            ? histAnularTarget.lleva_cai && histAnularTarget.numero
              ? `${histAnularTarget.serie}-${histAnularTarget.numero}`
              : histAnularTarget.codigo
            : ""
        }
        facturaFecha={histAnularTarget?.fecha || ""}
        esFiscal={Boolean(
          histAnularTarget?.lleva_cai ||
            (histAnularTarget?.cai && histAnularTarget?.serie && histAnularTarget?.numero),
        )}
        busy={histAnularBusy}
        onClose={() => setHistAnularTarget(null)}
        onConfirm={async (payload) => {
          if (!histAnularTarget) return
          setHistAnularBusy(true)
          try {
            await onAnular(histAnularTarget.id, payload, histAnularTarget.canal === "ruta")
            setHistAnularTarget(null)
          } finally {
            setHistAnularBusy(false)
          }
        }}
      />
    </div>
  )
}
