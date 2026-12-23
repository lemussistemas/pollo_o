import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ChangeEvent, FormEvent } from "react"

import { ApiError, api, resolverCodigoBarra } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { useAuth } from "../auth/useAuth.ts"
import { AsociarCodigoBarraModal, type ResolucionCodigoEncontrado } from "../components/AsociarCodigoBarraModal.tsx"
import { QuickGuideButton } from "../components/QuickGuideButton.tsx"
import { VouchersBancosPanel } from "../components/VouchersBancosPanel.tsx"
import { BANCOS_HONDURAS, TIPOS_PAGO_BANCO } from "../constants/bancos.ts"
import { Modal } from "../components/Modal.tsx"
import { ProgramacionPagosCxPPanel } from "../components/ProgramacionPagosCxPPanel.tsx"
import { SearchableSelect } from "../components/SearchableSelect.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"

type Proveedor = {
  id: number
  nombre: string
  rtn: string
  contacto: string
  telefono: string
  email: string
  direccion: string
  condicion_pago: string
  condicion_label: string
  dias_credito: number
  activo: boolean
  total_comprado: string
  saldo_cxp: string
}

type CompraItem = {
  id: number
  codigo: string
  proveedor_id: number
  proveedor_nombre: string
  numero_factura: string
  fecha: string
  fecha_vencimiento: string | null
  condicion_pago: string
  condicion_label: string
  ubicacion_nombre: string
  estado: string
  estado_label: string
  pendiente_bodega: boolean
  cestas_facturadas: number
  cestas_recibidas: number | null
  tiene_discrepancias: boolean
  aprobada_con_anomalias: boolean
  subtotal: string
  impuesto: string
  total: string
  tipo_retencion?: string
  tipo_retencion_label?: string
  porcentaje_retencion?: string
  monto_retencion?: string
  numero_comprobante_retencion?: string
  neto_a_pagar?: string
  pagado: string
  saldo_pendiente: string
  vencida: boolean
  dias_vencidos: number
  nota: string
  lineas?: {
    id: number
    producto_id: number
    producto_nombre: string
    cantidad: string
    cantidad_recibida: string | null
    costo_unitario: string
    lote: string
    lote_recibido: string
  }[]
}

type ComprasPayload = {
  pendientes_bodega_count: number
  compras: CompraItem[]
  proveedores: Proveedor[]
  ubicaciones: { id: number; nombre: string; tipo: string }[]
  productos: {
    id: number
    codigo: string
    codigo_barra?: string
    codigos_barra?: Array<string | { codigo: string }>
    nombre: string
    unidad: string
    tipo_impuesto: string
    tasa_impuesto: string
    costo_ultimo: string
  }[]
}

type DraftLinea = {
  producto_id: number | null
  codigo_extraido?: string
  descripcion_extraida?: string
  nombre: string
  unidad: string
  tasa: number
  cantidad: string
  unidades_facturadas: string
  peso_libras_facturado: string
  costo_unitario: string
  lote: string
  fecha_vencimiento: string
}

type GeminiAnalizarResponse = {
  configured: boolean
  ok: boolean
  message: string
  datos: {
    proveedor: string
    proveedor_rtn: string
    proveedor_id: number | null
    numero_factura: string
    fecha: string
    condicion_pago: string
    cestas: number
    total_factura: string | null
    nota: string
    lineas: {
      codigo: string
      descripcion: string
      producto_id: number | null
      producto_nombre: string
      producto_unidad: string
      tasa_impuesto: string
      encontrado_en_catalogo: boolean
      unidades: string
      peso_libras: string
      cantidad: string
      lote: string
      fecha_vencimiento: string
      costo_unitario: string
      total_linea: string
    }[]
  } | null
  anomalias: string[]
}

type CxPPayload = {
  total_por_pagar: string
  total_vencido: string
  facturas: CompraItem[]
}

function money(val: string | number) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

export function PurchasesPage() {
  const { user, can } = useAuth()
  const isAdmin = Boolean(user?.is_admin || user?.role?.code === "admin")
  const isGerencia = isAdmin || user?.role?.code === "gerencia"
  const canViewCompras = can("compras.ver") || isGerencia
  const canManageCompras = can("compras.gestionar", "operate") || isGerencia
  const [tab, setTab] = useState<"compras" | "cxp" | "programacion" | "proveedores">("compras")
  const [data, setData] = useState<ComprasPayload | null>(null)
  const [cxp, setCxp] = useState<CxPPayload | null>(null)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // Modal: Nueva compra
  const [showCompraModal, setShowCompraModal] = useState(false)
  const [compraError, setCompraError] = useState("")
  const provRef = useRef<HTMLButtonElement>(null)
  const numFacturaRef = useRef<HTMLInputElement>(null)
  const prodRef = useRef<HTMLButtonElement>(null)
  const cantRef = useRef<HTMLInputElement>(null)
  const costoRef = useRef<HTMLInputElement>(null)
  const compraScanRef = useRef<HTMLInputElement>(null)
  const scanFlowRef = useRef(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [scanCode, setScanCode] = useState("")
  const [resolvingScan, setResolvingScan] = useState(false)
  const [scanFeedback, setScanFeedback] = useState("")
  const [unknownScanCode, setUnknownScanCode] = useState("")
  const [showAsociarModal, setShowAsociarModal] = useState(false)
  const [provId, setProvId] = useState("")
  const [numFactura, setNumFactura] = useState("")
  const [fechaCompra, setFechaCompra] = useState(() => getLocalDateISO())
  const [condicion, setCondicion] = useState("credito")
  const [ubicacionId, setUbicacionId] = useState("")
  const [cestasFacturadas, setCestasFacturadas] = useState("")
  const [totalFacturaDeclarado, setTotalFacturaDeclarado] = useState("")
  const [tipoRetencion, setTipoRetencion] = useState("ninguna")
  const [pctRetencion, setPctRetencion] = useState("0")
  const [montoRetencion, setMontoRetencion] = useState("0.00")
  const [compRetencion, setCompRetencion] = useState("")
  const [notaCompra, setNotaCompra] = useState("")
  const [selProd, setSelProd] = useState("")
  const [selCant, setSelCant] = useState("")
  const [selUnidades, setSelUnidades] = useState("")
  const [selPesoLb, setSelPesoLb] = useState("")
  const [selCosto, setSelCosto] = useState("")
  const [selLote, setSelLote] = useState("")
  const [selVence, setSelVence] = useState("")
  const [lineas, setLineas] = useState<DraftLinea[]>([])

  // Lectura IA (Gemini 2.5 Flash) y anomalías
  const [scanningAi, setScanningAi] = useState(false)
  const [aiStatus, setAiStatus] = useState<{ tone: "info" | "warn" | "ok"; text: string } | null>(null)
  const [aiProvSugerido, setAiProvSugerido] = useState("")
  const [guardarBajoResponsabilidad, setGuardarBajoResponsabilidad] = useState(false)

  // Modal: Devolución formal a proveedor
  const [devolucionTarget, setDevolucionTarget] = useState<CompraItem | null>(null)
  const [devNotaProv, setDevNotaProv] = useState("")
  const [devMotivo, setDevMotivo] = useState("")
  const [devCantidades, setDevCantidades] = useState<Record<number, string>>({})
  const [devError, setDevError] = useState("")

  // Modal: Nuevo proveedor
  const [showProvModal, setShowProvModal] = useState(false)
  const [pNombre, setPNombre] = useState("")
  const [pRtn, setPRtn] = useState("")
  const [pContacto, setPContacto] = useState("")
  const [pTelefono, setPTelefono] = useState("")
  const [pCondicion, setPCondicion] = useState("credito")
  const [pDias, setPDias] = useState("15")

  // Modal: Editar proveedor (solo Gerencia)
  const [editProvTarget, setEditProvTarget] = useState<Proveedor | null>(null)
  const [editProvCondicion, setEditProvCondicion] = useState("credito")
  const [editProvDias, setEditProvDias] = useState("15")
  const [editProvRtn, setEditProvRtn] = useState("")
  const [editProvContacto, setEditProvContacto] = useState("")
  const [editProvTelefono, setEditProvTelefono] = useState("")
  const [editProvError, setEditProvError] = useState("")

  // Modal: Abono CxP
  const [abonoTarget, setAbonoTarget] = useState<CompraItem | null>(null)
  const [abonoMonto, setAbonoMonto] = useState("")
  const [abonoForma, setAbonoForma] = useState("transferencia")
  const [abonoBanco, setAbonoBanco] = useState("atlantida")
  const [compraSearch, setCompraSearch] = useState("")
  const [compraProveedor, setCompraProveedor] = useState("")
  const [compraOrden, setCompraOrden] = useState<"recientes" | "deuda_desc" | "deuda_asc">("recientes")
  const [abonoRef, setAbonoRef] = useState("")
  const [abonoTipoRet, setAbonoTipoRet] = useState("ninguna")
  const [abonoPctRet, setAbonoPctRet] = useState("0")
  const [abonoMontoRet, setAbonoMontoRet] = useState("0.00")
  const [abonoCompRet, setAbonoCompRet] = useState("")

  const loadAll = useCallback(async () => {
    const [cRes, cxpRes] = await Promise.all([
      api<ComprasPayload>("/api/compras/"),
      api<CxPPayload>("/api/cxp/"),
    ])
    setData(cRes)
    setCxp(cxpRes)
    if (!ubicacionId && cRes.ubicaciones.length > 0) {
      setUbicacionId(String(cRes.ubicaciones[0].id))
    }
    if (!provId && cRes.proveedores.length > 0) {
      setProvId(String(cRes.proveedores[0].id))
      if (cRes.proveedores[0].condicion_pago === "contado") {
        setCondicion("contado")
      }
    }
  }, [ubicacionId, provId])

  useEffect(() => {
    void loadAll().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudieron cargar compras y cuentas por pagar."),
    )
  }, [loadAll])

  const selectedProveedor = useMemo(
    () => data?.proveedores.find((p) => String(p.id) === provId) ?? null,
    [data, provId],
  )

  function handleSelectProveedor(nextId: string) {
    setProvId(nextId)
    const found = data?.proveedores.find((p) => String(p.id) === nextId)
    if (found?.condicion_pago === "contado") {
      setCondicion("contado")
    }
  }

  const lineaListaParaAgregar = Boolean(data && selProd && Number(selCant) > 0 && Number(selCosto) > 0)

  function buildPendingLinea(): DraftLinea | null {
    if (!data || !selProd || Number(selCant) <= 0 || Number(selCosto) <= 0) return null
    const p = data.productos.find((x) => String(x.id) === selProd)
    if (!p) return null
    const unidadesVal = selUnidades || (p.unidad !== "libra" ? selCant : "0")
    const pesoVal = selPesoLb || (p.unidad === "libra" ? selCant : "0")
    return {
      producto_id: p.id,
      nombre: p.nombre,
      unidad: p.unidad,
      tasa: Number(p.tasa_impuesto || 0),
      cantidad: selCant,
      unidades_facturadas: unidadesVal,
      peso_libras_facturado: pesoVal,
      costo_unitario: selCosto,
      lote: selLote,
      fecha_vencimiento: selVence,
    }
  }

  function addLinea() {
    const nueva = buildPendingLinea()
    if (!nueva) return
    setLineas((prev) => [...prev, nueva])
    setCompraError("")
    setSelProd("")
    setSelCant("")
    setSelUnidades("")
    setSelPesoLb("")
    setSelCosto("")
    setSelLote("")
    setSelVence("")
    const cameFromScan = scanFlowRef.current
    scanFlowRef.current = false
    window.setTimeout(() => {
      if (cameFromScan) {
        compraScanRef.current?.focus()
      } else {
        prodRef.current?.focus()
      }
    }, 0)
  }

  function formatScanQty(val: number): string {
    return String(Math.round(val * 1000) / 1000)
  }

  function applyPurchaseResolvedScan(res: ResolucionCodigoEncontrado) {
    const prod = res.producto
    const nextId = String(prod.id)
    const sameProduct = selProd === nextId

    setData((prev) => {
      if (!prev) return prev
      const exists = prev.productos.some((x) => x.id === prod.id)
      const extraBarcodes = [
        res.codigo,
        prod.codigo_barra || "",
        ...(prod.codigos_barra ?? []).map((cb) => cb.codigo),
      ].filter(Boolean)
      if (!exists) {
        return {
          ...prev,
          productos: [
            ...prev.productos,
            {
              id: prod.id,
              codigo: prod.codigo || "",
              codigo_barra: prod.codigo_barra || res.codigo,
              codigos_barra: extraBarcodes,
              nombre: prod.nombre,
              unidad: prod.unidad,
              tipo_impuesto: prod.tipo_impuesto || "isv_15",
              tasa_impuesto: prod.tasa_impuesto || "15.00",
              costo_ultimo: prod.costo_ultimo || "0.00",
            },
          ],
        }
      }
      return {
        ...prev,
        productos: prev.productos.map((x) =>
          x.id === prod.id
            ? {
                ...x,
                codigo_barra: prod.codigo_barra || x.codigo_barra || res.codigo,
                codigos_barra: Array.from(
                  new Set([
                    ...(x.codigos_barra ?? []).map((cb) => (typeof cb === "string" ? cb : cb.codigo)),
                    ...extraBarcodes,
                  ]),
                ),
              }
            : x,
        ),
      }
    })

    const localProd = data?.productos.find((x) => x.id === prod.id)
    const costoVal = Number(localProd?.costo_ultimo || prod.costo_ultimo || 0)
    const unidad = localProd?.unidad || prod.unidad

    setSelProd(nextId)
    if (!sameProduct) {
      setSelCosto(costoVal > 0 ? String(costoVal) : "")
      if (unidad === "unidad") setSelPesoLb("")
    } else if (!selCosto && costoVal > 0) {
      setSelCosto(String(costoVal))
    }

    const delta =
      res.tipo_match === "peso_variable"
        ? Number(res.peso_detectado || "0") || 0
        : Number(res.factor_conversion || "1") || 1

    setSelCant((prev) => formatScanQty((sameProduct ? Number(prev) || 0 : 0) + delta))
    setUnknownScanCode("")
    setCompraError("")
    setScanFeedback(
      res.tipo_match === "peso_variable"
        ? `${prod.nombre}: +${formatScanQty(delta)} (${res.regla_nombre || "peso variable"})`
        : `${prod.nombre} (${res.tipo_empaque}): +${formatScanQty(delta)}`,
    )
    scanFlowRef.current = true
    window.setTimeout(() => {
      if (costoVal <= 0 && !selCosto) {
        costoRef.current?.focus()
      } else {
        cantRef.current?.focus()
      }
    }, 0)
  }

  async function handlePurchaseBarcodeEnter() {
    const code = scanCode.trim()
    if (!code || resolvingScan || !data) return
    setScanCode("")
    setResolvingScan(true)
    setScanFeedback("")
    setUnknownScanCode("")
    try {
      const res = await resolverCodigoBarra(code)
      if (res.encontrado) {
        applyPurchaseResolvedScan(res)
      } else {
        setUnknownScanCode(code)
        window.setTimeout(() => compraScanRef.current?.focus(), 0)
      }
    } catch {
      const lower = code.toLowerCase()
      const localProd = data.productos.find((p) => {
        const extra = (p.codigos_barra ?? []).map((cb) => (typeof cb === "string" ? cb : cb.codigo).toLowerCase())
        return (
          (p.codigo || "").toLowerCase() === lower ||
          (p.codigo_barra || "").toLowerCase() === lower ||
          extra.includes(lower)
        )
      })
      if (localProd) {
        const nextId = String(localProd.id)
        const sameProduct = selProd === nextId
        setSelProd(nextId)
        const costoVal = Number(localProd.costo_ultimo || 0)
        if (!sameProduct && costoVal > 0) setSelCosto(String(costoVal))
        if (localProd.unidad === "unidad") setSelPesoLb("")
        setSelCant((prev) => formatScanQty((sameProduct ? Number(prev) || 0 : 0) + 1))
        setScanFeedback(`${localProd.nombre}: +1`)
        scanFlowRef.current = true
        window.setTimeout(() => {
          if (costoVal <= 0 && !selCosto) costoRef.current?.focus()
          else cantRef.current?.focus()
        }, 0)
      } else {
        setUnknownScanCode(code)
        window.setTimeout(() => compraScanRef.current?.focus(), 0)
      }
    } finally {
      setResolvingScan(false)
    }
  }

  function assignCatalogProductToLine(idx: number, prodIdStr: string) {
    if (!data) return
    const p = data.productos.find((x) => String(x.id) === prodIdStr)
    if (!p) return
    setLineas((prev) =>
      prev.map((l, i) => {
        if (i !== idx) return l
        const nextCant =
          p.unidad === "libra" && Number(l.peso_libras_facturado) > 0
            ? l.peso_libras_facturado
            : Number(l.unidades_facturadas) > 0
              ? l.unidades_facturadas
              : l.cantidad
        return {
          ...l,
          producto_id: p.id,
          nombre: p.nombre,
          unidad: p.unidad,
          tasa: Number(p.tasa_impuesto || 0),
          cantidad: nextCant,
          costo_unitario: Number(l.costo_unitario) > 0 ? l.costo_unitario : String(Number(p.costo_ultimo || 0) || ""),
        }
      }),
    )
  }

  async function onUploadFacturaAi(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ""
    if (!file) return

    setScanningAi(true)
    setCompraError("")
    setAiStatus(null)
    setGuardarBajoResponsabilidad(false)
    try {
      const formData = new FormData()
      formData.append("archivo", file)
      const res = await api<GeminiAnalizarResponse>("/api/compras/analizar-factura/", {
        method: "POST",
        body: formData,
      })

      if (!res.configured || !res.ok || !res.datos) {
        setAiStatus({
          tone: "warn",
          text: res.message || "No se pudo leer la factura automáticamente. Continúa con la captura manual.",
        })
        return
      }

      const d = res.datos
      setAiProvSugerido(d.proveedor || "")
      if (d.proveedor_id) {
        setProvId(String(d.proveedor_id))
        const provObj = data?.proveedores.find((p) => p.id === d.proveedor_id)
        if (provObj?.condicion_pago === "contado") {
          setCondicion("contado")
        } else if (d.condicion_pago === "contado" || d.condicion_pago === "credito") {
          setCondicion(d.condicion_pago)
        }
      } else if (d.condicion_pago === "contado" || d.condicion_pago === "credito") {
        setCondicion(d.condicion_pago)
      }
      if (d.numero_factura) setNumFactura(d.numero_factura)
      if (d.fecha) setFechaCompra(d.fecha)
      setCestasFacturadas(String(d.cestas ?? 0))
      setTotalFacturaDeclarado(d.total_factura ?? "")
      if (d.nota) setNotaCompra(d.nota)

      if (d.lineas.length > 0) {
        setLineas(
          (d.lineas ?? []).map((l) => ({
            producto_id: l.producto_id,
            codigo_extraido: l.codigo,
            descripcion_extraida: l.descripcion,
            nombre: l.producto_nombre || l.descripcion || l.codigo || "Producto sin identificar",
            unidad: l.producto_unidad || "unidad",
            tasa: Number(l.tasa_impuesto || 0),
            cantidad: l.cantidad || l.peso_libras || l.unidades || "",
            unidades_facturadas: l.unidades || "0",
            peso_libras_facturado: l.peso_libras || "0",
            costo_unitario: l.costo_unitario || "",
            lote: l.lote || "",
            fecha_vencimiento: l.fecha_vencimiento || "",
          })),
        )
      }

      setAiStatus({
        tone: "ok",
        text: res.message || "Factura leída con Gemini 2.5 Flash. Revisa los datos pre-llenados antes de guardar.",
      })
    } catch (cause: unknown) {
      setAiStatus({
        tone: "warn",
        text:
          cause instanceof ApiError
            ? `${cause.message} Puedes continuar con la captura manual.`
            : "No se pudo completar la lectura automática. Continúa con la captura manual.",
      })
    } finally {
      setScanningAi(false)
    }
  }

  const sumaLineasCalculada = useMemo(() => {
    return lineas.reduce((acc, l) => {
      const cant = Number(l.cantidad || 0)
      const costo = Number(l.costo_unitario || 0)
      const base = cant * costo
      const imp = base * ((l.tasa || 0) / 100)
      return acc + base + imp
    }, 0)
  }, [lineas])

  const anomaliasDetectadas = useMemo(() => {
    const lista: { tipo: "bloqueante" | "advertencia"; mensaje: string }[] = []

    if (!provId) {
      lista.push({
        tipo: "bloqueante",
        mensaje: aiProvSugerido
          ? `Campo obligatorio incompleto: proveedor "${aiProvSugerido}" no encontrado en el catálogo. Selecciónalo manualmente.`
          : "Campo obligatorio incompleto: falta seleccionar el Proveedor.",
      })
    }
    if (!numFactura.trim()) {
      lista.push({
        tipo: "bloqueante",
        mensaje: "Campo obligatorio incompleto: falta ingresar el Número de factura o guía.",
      })
    }
    if (!fechaCompra) {
      lista.push({
        tipo: "bloqueante",
        mensaje: "Campo obligatorio incompleto: falta la Fecha de la factura.",
      })
    } else {
      const hoy = new Date()
      hoy.setHours(0, 0, 0, 0)
      const [y, m, d] = fechaCompra.split("-").map(Number)
      if (y && m && d) {
        const f = new Date(y, m - 1, d)
        const diffDays = Math.round((f.getTime() - hoy.getTime()) / (1000 * 60 * 60 * 24))
        if (diffDays > 0) {
          lista.push({
            tipo: "advertencia",
            mensaje: `Fecha futura detectada (${fmtDate(fechaCompra)}): es ${diffDays} día(s) posterior a hoy.`,
          })
        } else if (diffDays < -90) {
          lista.push({
            tipo: "advertencia",
            mensaje: `Fecha muy antigua detectada (${fmtDate(fechaCompra)}): tiene ${Math.abs(diffDays)} días de antigüedad.`,
          })
        }
      }
    }

    lineas.forEach((l, idx) => {
      if (!l.producto_id) {
        lista.push({
          tipo: "bloqueante",
          mensaje: `Línea ${idx + 1}: código/producto no encontrado en catálogo (${l.codigo_extraido || l.descripcion_extraida || l.nombre}). Asígnalo a un producto del catálogo o quita la línea.`,
        })
      }
      if (Number(l.cantidad || 0) <= 0 || Number(l.costo_unitario || 0) <= 0) {
        lista.push({
          tipo: "bloqueante",
          mensaje: `Línea ${idx + 1} (${l.nombre}): cantidad o costo unitario incompleto o igual a cero.`,
        })
      }
    })

    if (totalFacturaDeclarado.trim() !== "") {
      const esperado = Number(totalFacturaDeclarado)
      if (!Number.isNaN(esperado) && esperado > 0 && lineas.length > 0) {
        const diff = Math.abs(sumaLineasCalculada - esperado)
        if (diff > 0.05) {
          lista.push({
            tipo: "advertencia",
            mensaje: `Diferencia matemática: la suma de líneas (${money(sumaLineasCalculada)}) no coincide con el total de la factura (${money(esperado)}) — diferencia de ${money(diff)}.`,
          })
        }
      }
    }

    return lista
  }, [provId, aiProvSugerido, numFactura, fechaCompra, lineas, totalFacturaDeclarado, sumaLineasCalculada])

  const tieneAdvertenciasAnomalia = anomaliasDetectadas.some((a) => a.tipo === "advertencia")

  async function onCreateCompra(e: FormEvent) {
    e.preventDefault()
    setCompraError("")

    if (!provId) {
      setCompraError("Falta seleccionar el Proveedor.")
      provRef.current?.focus()
      return
    }
    if (!numFactura.trim()) {
      setCompraError("Falta ingresar el Número de factura del proveedor.")
      numFacturaRef.current?.focus()
      return
    }

    const pendiente = buildPendingLinea()
    const lineasFinales = pendiente ? [...lineas, pendiente] : [...lineas]
    if (pendiente) {
      setLineas(lineasFinales)
      setSelProd("")
      setSelCant("")
      setSelUnidades("")
      setSelPesoLb("")
      setSelCosto("")
      setSelLote("")
      setSelVence("")
    }

    if (lineasFinales.length === 0) {
      setCompraError("Debes pulsar '+ Agregar línea' para añadir al menos un producto.")
      if (!selProd) prodRef.current?.focus()
      else if (Number(selCant) <= 0) cantRef.current?.focus()
      else costoRef.current?.focus()
      return
    }

    const sinCatalogo = lineasFinales.findIndex((l) => !l.producto_id)
    if (sinCatalogo !== -1) {
      setCompraError(
        `La línea ${sinCatalogo + 1} no tiene un producto asignado del catálogo. Selecciónalo en la tabla o quita la línea.`,
      )
      return
    }

    const invalida = lineasFinales.findIndex((l) => Number(l.cantidad || 0) <= 0 || Number(l.costo_unitario || 0) <= 0)
    if (invalida !== -1) {
      setCompraError(`La línea ${invalida + 1} requiere cantidad y costo unitario mayores que cero.`)
      return
    }

    if (tieneAdvertenciasAnomalia && !guardarBajoResponsabilidad) {
      setCompraError(
        'Se detectaron anomalías en la factura. Corrige los datos o marca "Guardar de todos modos bajo mi responsabilidad" para continuar.',
      )
      return
    }

    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/compras/", {
        method: "POST",
        body: JSON.stringify({
          proveedor_id: Number(provId),
          numero_factura: numFactura.trim(),
          fecha: fechaCompra,
          condicion_pago: condicion,
          ubicacion_destino_id: Number(ubicacionId),
          cestas_facturadas: Number(cestasFacturadas || 0),
          total_factura_declarado: totalFacturaDeclarado.trim() ? totalFacturaDeclarado.trim() : null,
          tipo_retencion: tipoRetencion,
          porcentaje_retencion: tipoRetencion === "ninguna" ? "0" : pctRetencion || "0",
          monto_retencion: tipoRetencion === "ninguna" ? "0.00" : montoRetencion || "0.00",
          numero_comprobante_retencion: tipoRetencion === "ninguna" ? "" : compRetencion.trim(),
          anomalias_detectadas: anomaliasDetectadas.map((a) => a.mensaje),
          aprobada_con_anomalias: tieneAdvertenciasAnomalia && guardarBajoResponsabilidad,
          nota: notaCompra,
          lineas: lineasFinales.map((l) => ({
            producto_id: l.producto_id,
            cantidad: l.cantidad,
            unidades_facturadas: l.unidades_facturadas || "0",
            peso_libras_facturado: l.peso_libras_facturado || "0",
            costo_unitario: l.costo_unitario,
            lote: l.lote,
            fecha_vencimiento: l.fecha_vencimiento || null,
          })),
        }),
      })
      setSuccess(
        "Compra registrada en estado 'Pendiente de comprobación en Bodega'. El stock se habilitará al confirmar la recepción física en Bodega.",
      )
      setShowCompraModal(false)
      setScanCode("")
      setScanFeedback("")
      setUnknownScanCode("")
      setNumFactura("")
      setCestasFacturadas("")
      setTotalFacturaDeclarado("")
      setNotaCompra("")
      setLineas([])
      setAiStatus(null)
      setAiProvSugerido("")
      setGuardarBajoResponsabilidad(false)
      window.dispatchEvent(new Event("pollo:bodega-pendientes-changed"))
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar la compra.")
    } finally {
      setSaving(false)
    }
  }

  async function onCreateProveedor(e: FormEvent) {
    e.preventDefault()
    if (!pNombre.trim()) {
      setError("Ingresa el nombre o razón social del proveedor.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/proveedores/", {
        method: "POST",
        body: JSON.stringify({
          nombre: pNombre,
          rtn: pRtn,
          contacto: pContacto,
          telefono: pTelefono,
          condicion_pago: pCondicion,
          dias_credito: Number(pDias || 0),
        }),
      })
      setSuccess(`Proveedor "${pNombre}" creado correctamente.`)
      setShowProvModal(false)
      setPNombre("")
      setPRtn("")
      setPContacto("")
      setPTelefono("")
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo crear el proveedor.")
    } finally {
      setSaving(false)
    }
  }

  function openEditProveedor(p: Proveedor) {
    setEditProvTarget(p)
    setEditProvCondicion(p.condicion_pago === "contado" ? "contado" : "credito")
    setEditProvDias(String(p.dias_credito ?? 0))
    setEditProvRtn(p.rtn || "")
    setEditProvContacto(p.contacto || "")
    setEditProvTelefono(p.telefono || "")
    setEditProvError("")
  }

  async function onSaveEditProveedor(e: FormEvent) {
    e.preventDefault()
    if (!editProvTarget) return
    setSaving(true)
    setEditProvError("")
    setError("")
    setSuccess("")
    try {
      await api(`/api/proveedores/${editProvTarget.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          condicion_pago: editProvCondicion,
          dias_credito: editProvCondicion === "credito" ? Math.max(Number(editProvDias || 0), 0) : 0,
          rtn: editProvRtn.trim(),
          contacto: editProvContacto.trim(),
          telefono: editProvTelefono.trim(),
        }),
      })
      setSuccess(`Proveedor "${editProvTarget.nombre}" actualizado correctamente.`)
      setEditProvTarget(null)
      await loadAll()
    } catch (cause: unknown) {
      setEditProvError(cause instanceof ApiError ? cause.message : "No se pudo actualizar el proveedor.")
    } finally {
      setSaving(false)
    }
  }

  async function onDeleteProveedor(p: Proveedor) {
    if (!window.confirm(`¿Eliminar al proveedor "${p.nombre}"?`)) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/proveedores/${p.id}/`, { method: "DELETE" })
      setSuccess(`Proveedor "${p.nombre}" eliminado correctamente.`)
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo eliminar el proveedor.")
    } finally {
      setSaving(false)
    }
  }

  async function onSaveAbono(e: FormEvent) {
    e.preventDefault()
    if (!abonoTarget) return
    if (!abonoMonto.trim() || !Number.isFinite(Number(abonoMonto)) || Number(abonoMonto) <= 0) {
      setError("Ingresa un monto a pagar mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/cxp/${abonoTarget.id}/abonos/`, {
        method: "POST",
        body: JSON.stringify({
          monto: abonoMonto || "0",
          forma_pago: abonoForma,
          banco: abonoForma === "efectivo" ? "" : abonoBanco,
          referencia: abonoRef,
          tipo_retencion: abonoTipoRet,
          porcentaje_retencion: abonoTipoRet === "ninguna" ? "0" : abonoPctRet || "0",
          monto_retencion: abonoTipoRet === "ninguna" ? "0.00" : abonoMontoRet || "0.00",
          numero_comprobante_retencion: abonoTipoRet === "ninguna" ? "" : abonoCompRet.trim(),
        }),
      })
      setSuccess(`Pago registrado a factura ${abonoTarget.numero_factura} (${abonoTarget.proveedor_nombre}).`)
      setAbonoTarget(null)
      setAbonoMonto("")
      setAbonoRef("")
      setAbonoTipoRet("ninguna")
      setAbonoPctRet("0")
      setAbonoMontoRet("0.00")
      setAbonoCompRet("")
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el abono.")
    } finally {
      setSaving(false)
    }
  }

  if (!canViewCompras) {
    return (
      <div className="page">
        <p className="notice" role="alert">
          No tienes permiso para acceder al módulo de Compras y Proveedores.
        </p>
      </div>
    )
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Abastecimiento y obligaciones</p>
          <h1>Compras, Recepción y Cuentas por Pagar</h1>
          <p className="lede">
            Registra facturas de proveedores con recepción directa en Bodega Principal o Cuarto Frío y controla los pagos pendientes.
          </p>
        </div>
        <div className="actions">
          <QuickGuideButton screen="compras" />
          {canManageCompras ? (
            <>
              <button type="button" className="button button-quiet" onClick={() => setShowProvModal(true)}>
                + Nuevo proveedor
              </button>
              <button
                type="button"
                className="button"
                onClick={() => {
                  setScanCode("")
                  setScanFeedback("")
                  setUnknownScanCode("")
                  setShowCompraModal(true)
                }}
              >
                + Registrar compra
              </button>
            </>
          ) : null}
        </div>
      </header>

      {error ? <p className="notice" role="alert">{error}</p> : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <section className="kpi-strip" style={{ marginBottom: "1rem" }}>
        <div className="kpi-box">
          <p className="kpi-label">Total por pagar (CxP)</p>
          <p className="kpi-value">{money(cxp?.total_por_pagar ?? 0)}</p>
        </div>
        <div className="kpi-box kpi-red">
          <p className="kpi-label">Facturas vencidas</p>
          <p className="kpi-value">{money(cxp?.total_vencido ?? 0)}</p>
        </div>
        <div className="kpi-box kpi-gold">
          <p className="kpi-label">Pendientes en Bodega</p>
          <p className="kpi-value">{data?.pendientes_bodega_count ?? 0}</p>
        </div>
        <div className="kpi-box">
          <p className="kpi-label">Proveedores activos</p>
          <p className="kpi-value">{data?.proveedores.length ?? 0}</p>
        </div>
      </section>

      <div className="tabs-bar" style={{ marginBottom: "1rem" }}>
        <button type="button" className={tab === "compras" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("compras")}>
          Compras recibidas ({data?.compras.length ?? 0})
        </button>
        <button type="button" className={tab === "cxp" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("cxp")}>
          Cuentas por pagar ({cxp?.facturas.length ?? 0})
        </button>
        <button type="button" className={tab === "programacion" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("programacion")}>
          Programación de Pagos
        </button>
        <button type="button" className={tab === "proveedores" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("proveedores")}>
          Proveedores ({data?.proveedores.length ?? 0})
        </button>
      </div>

      {tab === "compras" ? (
        <section className="panel">
          <h2>Historial de compras y recepciones</h2>
          <div className="filter-grid" style={{ marginBottom: "0.75rem" }}>
            <label>
              Buscar factura o proveedor
              <input
                value={compraSearch}
                onChange={(e) => setCompraSearch(e.target.value)}
                placeholder="# Factura o proveedor..."
              />
            </label>
            <label>
              Proveedor
              <select value={compraProveedor} onChange={(e) => setCompraProveedor(e.target.value)}>
                <option value="">Todos los proveedores</option>
                {(data?.proveedores ?? []).map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.nombre}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Ordenar por
              <select
                value={compraOrden}
                onChange={(e) => setCompraOrden(e.target.value as "recientes" | "deuda_desc" | "deuda_asc")}
              >
                <option value="recientes">Más recientes</option>
                <option value="deuda_desc">Deuda / Saldo: mayor a menor</option>
                <option value="deuda_asc">Deuda / Saldo: menor a mayor</option>
              </select>
            </label>
          </div>
          <div className="table-scroll">
            <table className="table-compact">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Código</th>
                  <th>Fecha</th>
                  <th>Proveedor</th>
                  <th>Factura prov.</th>
                  <th>Recibido en</th>
                  <th>Estado Bodega</th>
                  <th>Condición</th>
                  <th className="num">Total</th>
                  <th className="num">Saldo</th>
                  {canManageCompras ? <th>Acciones</th> : null}
                </tr>
              </thead>
              <tbody>
                {(() => {
                  const q = compraSearch.trim().toLowerCase()
                  const lista = (data?.compras ?? [])
                    .filter((c) => {
                      if (compraProveedor && String(c.proveedor_id) !== compraProveedor) return false
                      if (q) {
                        const matchFac = (c.numero_factura || "").toLowerCase().includes(q) || (c.codigo || "").toLowerCase().includes(q)
                        const matchProv = (c.proveedor_nombre || "").toLowerCase().includes(q)
                        if (!matchFac && !matchProv) return false
                      }
                      return true
                    })
                    .sort((a, b) => {
                      if (compraOrden === "deuda_desc") return Number(b.saldo_pendiente) - Number(a.saldo_pendiente)
                      if (compraOrden === "deuda_asc") return Number(a.saldo_pendiente) - Number(b.saldo_pendiente)
                      return b.id - a.id
                    })
                  if (lista.length === 0) {
                    return (
                      <tr>
                        <td colSpan={canManageCompras ? 11 : 10}>No hay compras que coincidan con los filtros seleccionados.</td>
                      </tr>
                    )
                  }
                  return lista.map((c, idx) => (
                    <tr key={c.id}>
                      <td className="muted">{idx + 1}</td>
                      <td className="code-mono">{c.codigo}</td>
                      <td>{fmtDate(c.fecha)}</td>
                      <td><strong>{c.proveedor_nombre}</strong></td>
                      <td className="code-mono">{c.numero_factura}</td>
                      <td><span className="badge-pill badge-info">{c.ubicacion_nombre}</span></td>
                      <td>
                        {c.pendiente_bodega ? (
                          <span className="badge-pill badge-warn">Pendiente en Bodega</span>
                        ) : c.tiene_discrepancias ? (
                          <span className="badge-pill badge-info">Confirmada (c/ discrepancias)</span>
                        ) : (
                          <span className="badge-pill badge-ok">Confirmada en Bodega</span>
                        )}
                      </td>
                      <td>{c.condicion_label}</td>
                      <td className="num">
                        <strong>{money(c.total)}</strong>
                        {Number(c.monto_retencion || 0) > 0 ? (
                          <div className="perm-help">
                            Ret: -{money(c.monto_retencion || "0")} · Neto: {money(c.neto_a_pagar || c.total)}
                          </div>
                        ) : null}
                      </td>
                      <td className="num">
                        {Number(c.saldo_pendiente) > 0 ? (
                          <span className="badge-pill badge-warn">{money(c.saldo_pendiente)}</span>
                        ) : (
                          <span className="badge-pill badge-ok">Pagada</span>
                        )}
                      </td>
                      {canManageCompras ? (
                        <td>
                          {c.estado === "confirmada" ? (
                            <div className="table-actions">
                              <button
                                type="button"
                                className="button button-quiet button-sm"
                                onClick={() => {
                                  setDevolucionTarget(c)
                                  setDevNotaProv("")
                                  setDevMotivo("")
                                  setDevCantidades({})
                                  setDevError("")
                                }}
                              >
                                Devolver
                              </button>
                            </div>
                          ) : (
                            "—"
                          )}
                        </td>
                      ) : null}
                    </tr>
                  ))
                })()}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "cxp" ? (
        <section className="panel">
          <h2>Facturas pendientes de pago a proveedores</h2>
          <div className="filter-grid" style={{ marginBottom: "0.75rem" }}>
            <label>
              Buscar factura o proveedor
              <input
                value={compraSearch}
                onChange={(e) => setCompraSearch(e.target.value)}
                placeholder="# Factura o proveedor..."
              />
            </label>
            <label>
              Proveedor
              <select value={compraProveedor} onChange={(e) => setCompraProveedor(e.target.value)}>
                <option value="">Todos los proveedores</option>
                {(data?.proveedores ?? []).map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.nombre}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Ordenar por
              <select
                value={compraOrden}
                onChange={(e) => setCompraOrden(e.target.value as "recientes" | "deuda_desc" | "deuda_asc")}
              >
                <option value="recientes">Más recientes</option>
                <option value="deuda_desc">Deuda / Saldo: mayor a menor</option>
                <option value="deuda_asc">Deuda / Saldo: menor a mayor</option>
              </select>
            </label>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Proveedor</th>
                  <th>Factura</th>
                  <th>Fecha / Vence</th>
                  <th className="num">Total</th>
                  <th className="num">Pagado</th>
                  <th className="num">Saldo pendiente</th>
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {(() => {
                  const q = compraSearch.trim().toLowerCase()
                  const lista = (cxp?.facturas ?? [])
                    .filter((c) => {
                      if (compraProveedor && String(c.proveedor_id) !== compraProveedor) return false
                      if (q) {
                        const matchFac = (c.numero_factura || "").toLowerCase().includes(q) || (c.codigo || "").toLowerCase().includes(q)
                        const matchProv = (c.proveedor_nombre || "").toLowerCase().includes(q)
                        if (!matchFac && !matchProv) return false
                      }
                      return true
                    })
                    .sort((a, b) => {
                      if (compraOrden === "deuda_desc") return Number(b.saldo_pendiente) - Number(a.saldo_pendiente)
                      if (compraOrden === "deuda_asc") return Number(a.saldo_pendiente) - Number(b.saldo_pendiente)
                      return b.id - a.id
                    })
                  if (lista.length === 0) {
                    return (
                      <tr>
                        <td colSpan={8}>No hay cuentas por pagar que coincidan con los filtros.</td>
                      </tr>
                    )
                  }
                  return lista.map((c, idx) => (
                    <tr key={c.id}>
                      <td className="muted">{idx + 1}</td>
                      <td><strong>{c.proveedor_nombre}</strong></td>
                      <td className="code-mono">{c.numero_factura}</td>
                      <td>
                        <div>{fmtDate(c.fecha)}</div>
                        <div className="perm-help">
                          Vence: {fmtDate(c.fecha_vencimiento)}{" "}
                          {c.vencida ? <span className="badge-pill badge-danger">Vencida ({c.dias_vencidos}d)</span> : null}
                        </div>
                      </td>
                      <td className="num">
                        {money(c.total)}
                        {Number(c.monto_retencion || 0) > 0 ? (
                          <div className="perm-help">
                            Ret: -{money(c.monto_retencion || "0")} ({c.numero_comprobante_retencion || "SAR"})
                          </div>
                        ) : null}
                      </td>
                      <td className="num">{money(c.pagado)}</td>
                      <td className="num"><strong>{money(c.saldo_pendiente)}</strong></td>
                      <td>
                        <button
                          type="button"
                          className="button"
                          onClick={() => {
                            setAbonoTarget(c)
                            setAbonoMonto(c.saldo_pendiente)
                          }}
                        >
                          Registrar pago
                        </button>
                      </td>
                    </tr>
                  ))
                })()}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "programacion" ? (
        <ProgramacionPagosCxPPanel
          facturasPendientes={cxp?.facturas ?? []}
          canManage={canManageCompras}
          onExecuted={() => {
            void loadAll()
          }}
        />
      ) : null}

      {tab === "proveedores" ? (
        <section className="panel">
          <h2>Catálogo de proveedores</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Proveedor</th>
                  <th>RTN</th>
                  <th>Contacto / Teléfono</th>
                  <th>Condición</th>
                  <th className="num">Total comprado</th>
                  <th className="num">Saldo CxP</th>
                  {isGerencia ? <th>Acción</th> : null}
                </tr>
              </thead>
              <tbody>
                {!data || data.proveedores.length === 0 ? (
                  <tr>
                    <td colSpan={isGerencia ? 8 : 7}>Sin proveedores registrados.</td>
                  </tr>
                ) : (
                  (data.proveedores ?? []).map((p, idx) => (
                    <tr key={p.id}>
                      <td className="muted">{idx + 1}</td>
                      <td><strong>{p.nombre}</strong></td>
                      <td className="code-mono">{p.rtn || "—"}</td>
                      <td>
                        <div>{p.contacto || "—"}</div>
                        <div className="perm-help">{p.telefono || "—"}</div>
                      </td>
                      <td>
                        {p.condicion_pago === "contado" ? (
                          <span className="pill">Solo Contado</span>
                        ) : (
                          <span>{p.condicion_label} ({p.dias_credito} días)</span>
                        )}
                      </td>
                      <td className="num">{money(p.total_comprado)}</td>
                      <td className="num"><strong>{money(p.saldo_cxp)}</strong></td>
                      {isGerencia ? (
                        <td>
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => openEditProveedor(p)}
                            >
                              Editar
                            </button>
                            <button
                              type="button"
                              className="button button-quiet text-red-600 hover:text-red-700"
                              disabled={saving}
                              onClick={() => void onDeleteProveedor(p)}
                            >
                              Eliminar
                            </button>
                          </div>
                        </td>
                      ) : null}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* Modal bloqueante: Registrar factura de compra */}
      {showCompraModal && data ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 820 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Compras · Recepción de mercadería</p>
                <h2>Registrar factura de proveedor</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowCompraModal(false)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "0.75rem",
                  padding: "0.75rem 0.9rem",
                  marginBottom: "0.9rem",
                  borderRadius: 10,
                  background: "#eff6ff",
                  border: "1px solid #bfdbfe",
                }}
              >
                <div>
                  <p style={{ margin: 0, fontWeight: 700, color: "#1e3a8a" }}>
                    Lectura inteligente de factura o guía (Gemini 2.5 Flash)
                  </p>
                  <p className="perm-help" style={{ margin: "0.2rem 0 0", color: "#1e40af" }}>
                    Sube una foto (JPG, PNG) o PDF para pre-llenar proveedor, factura, cestas y líneas automáticamente.
                  </p>
                </div>
                <div>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf"
                    style={{ display: "none" }}
                    onChange={onUploadFacturaAi}
                  />
                  <button
                    type="button"
                    className="button"
                    disabled={scanningAi || saving}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    {scanningAi ? "Analizando documento…" : "Subir foto de factura / guía (Lectura automática)"}
                  </button>
                </div>
              </div>

              {aiStatus ? (
                <p
                  className={aiStatus.tone === "ok" ? "success-banner" : "perm-help"}
                  style={
                    aiStatus.tone === "ok"
                      ? { marginBottom: "0.9rem" }
                      : {
                          margin: "0 0 0.9rem",
                          padding: "0.6rem 0.8rem",
                          borderRadius: 8,
                          background: "#fffbeb",
                          border: "1px solid #f59e0b",
                          color: "#92400e",
                          fontWeight: 600,
                        }
                  }
                >
                  {aiStatus.text}
                </p>
              ) : null}

              <form className="stack" onSubmit={onCreateCompra} noValidate>
                <div className="filter-grid">
                  <label>
                    Proveedor *
                    <SearchableSelect
                      ref={provRef}
                      value={provId}
                      onChange={handleSelectProveedor}
                      placeholder="Selecciona proveedor…"
                      searchPlaceholder="Buscar proveedor por nombre o RTN…"
                      options={(data.proveedores ?? []).map((p) => ({
                        value: String(p.id),
                        label: p.nombre,
                        sublabel: p.condicion_pago === "contado" ? "Solo Contado" : undefined,
                        keywords: p.rtn ?? "",
                      }))}
                    />
                  </label>
                  <label>
                    Número de factura / guía *
                    <input
                      ref={numFacturaRef}
                      autoComplete="off"
                      value={numFactura}
                      onChange={(e) => setNumFactura(e.target.value)}
                      placeholder="Ej. 010-001-01-00311621"
                    />
                  </label>
                  <label>
                    Fecha factura *
                    <input type="date" value={fechaCompra} onChange={(e) => setFechaCompra(e.target.value)} required />
                  </label>
                  <label>
                    Condición de pago
                    <select value={condicion} onChange={(e) => setCondicion(e.target.value)}>
                      <option value="credito">Crédito (genera CxP)</option>
                      <option value="contado">Contado (pagada al momento)</option>
                    </select>
                  </label>
                  <label>
                    Recibir mercadería en *
                    <select value={ubicacionId} onChange={(e) => setUbicacionId(e.target.value)} required>
                      {(data.ubicaciones ?? []).map((u) => (
                        <option key={u.id} value={u.id}>{u.nombre}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Cestas / Bultos facturados
                    <SmartNumberInput
                      decimals={0}
                      min={0}
                      value={cestasFacturadas}
                      onChange={setCestasFacturadas}
                      placeholder="0"
                    />
                  </label>
                  <label>
                    Total impreso en factura (L)
                    <input
                      type="text"
                      inputMode="decimal"
                      value={totalFacturaDeclarado}
                      onChange={(e) => setTotalFacturaDeclarado(sanitizeMoneyInput(e.target.value))}
                      onBlur={() => setTotalFacturaDeclarado((v) => (v ? formatMoneyBlur(v) : ""))}
                      placeholder="Opcional (valida suma)"
                    />
                  </label>
                </div>

                {selectedProveedor?.condicion_pago === "contado" && condicion === "credito" ? (
                  <p className="warning-banner">
                    Aviso: <strong>{selectedProveedor.nombre}</strong> está configurado como <strong>Solo Contado</strong>. Verifica con Gerencia antes de registrar esta factura a crédito.
                  </p>
                ) : null}

                <div style={{ padding: "0.75rem", background: "#f8fafc", borderRadius: 8, border: "1px solid var(--line)" }}>
                  <p style={{ fontWeight: 700, marginBottom: "0.5rem" }}>Agregar productos de la factura / guía</p>
                  <div style={{ marginBottom: "0.65rem" }}>
                    <label style={{ display: "block", fontSize: "0.85rem", fontWeight: 600 }}>
                      Escanear código de barras (Enter)
                      <input
                        ref={compraScanRef}
                        value={scanCode}
                        onChange={(e) => setScanCode(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key !== "Enter") return
                          e.preventDefault()
                          e.stopPropagation()
                          void handlePurchaseBarcodeEnter()
                        }}
                        placeholder={resolvingScan ? "Buscando código…" : "Escanea código de barras y presiona Enter…"}
                        autoComplete="off"
                      />
                    </label>
                    {scanFeedback ? (
                      <p style={{ margin: "0.3rem 0 0", fontSize: "0.82rem", color: "#15803d", fontWeight: 600 }}>
                        ✓ {scanFeedback} (presiona Enter en Cantidad para agregar la línea)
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
                  <div className="filter-grid">
                    <label>
                      Producto
                      <SearchableSelect
                        ref={prodRef}
                        value={selProd}
                        onChange={(val) => {
                          setSelProd(val)
                          const p = data.productos.find((x) => String(x.id) === val)
                          if (p && Number(p.costo_ultimo) > 0) setSelCosto(String(Number(p.costo_ultimo)))
                          if (p && p.unidad === "unidad") setSelPesoLb("")
                        }}
                        placeholder="Selecciona producto…"
                        searchPlaceholder="Buscar por nombre, código o código de barras…"
                        options={(data.productos ?? []).map((p) => ({
                          value: String(p.id),
                          label: p.nombre,
                          sublabel: `ISV ${Number(p.tasa_impuesto)}%`,
                          keywords: `${p.codigo ?? ""} ${p.codigo_barra ?? ""} ${(p.codigos_barra ?? [])
                            .map((cb) => (typeof cb === "string" ? cb : cb.codigo))
                            .join(" ")}`,
                        }))}
                      />
                    </label>
                    <label>
                      Cantidad (Kárdex)
                      <SmartNumberInput
                        ref={cantRef}
                        decimals={3}
                        min={0.001}
                        autoComplete="off"
                        value={selCant}
                        onChange={setSelCant}
                        onEnter={addLinea}
                        placeholder="0"
                      />
                    </label>
                    <label>
                      Unidades
                      <SmartNumberInput
                        decimals={3}
                        min={0}
                        autoComplete="off"
                        value={selUnidades}
                        onChange={setSelUnidades}
                        placeholder="Opcional"
                      />
                    </label>
                    <label>
                      Peso (Libras)
                      {data.productos.find((x) => String(x.id) === selProd)?.unidad === "unidad" ? (
                        <input value="No aplica" readOnly disabled />
                      ) : (
                        <SmartNumberInput
                          decimals={3}
                          min={0}
                          autoComplete="off"
                          value={selPesoLb}
                          onChange={setSelPesoLb}
                          placeholder="Opcional"
                        />
                      )}
                    </label>
                    <label>
                      Costo unitario (L)
                      <input
                        ref={costoRef}
                        type="text"
                        inputMode="decimal"
                        autoComplete="off"
                        value={selCosto}
                        onChange={(e) => setSelCosto(sanitizeMoneyInput(e.target.value, 4))}
                        onBlur={() => setSelCosto((v) => formatMoneyBlur(v, 4))}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault()
                            addLinea()
                          }
                        }}
                        placeholder="0.00"
                      />
                    </label>
                    <label>
                      Lote
                      <input autoComplete="off" value={selLote} onChange={(e) => setSelLote(e.target.value)} placeholder="Opcional" />
                    </label>
                    <label>
                      Vence
                      <input type="date" value={selVence} onChange={(e) => setSelVence(e.target.value)} />
                    </label>
                    <div style={{ display: "flex", alignItems: "flex-end" }}>
                      <button
                        type="button"
                        className={lineaListaParaAgregar ? "button" : "button button-secondary"}
                        onClick={addLinea}
                      >
                        {lineaListaParaAgregar ? "+ Agregar línea (listo)" : "+ Agregar línea"}
                      </button>
                    </div>
                  </div>
                </div>

                {lineas.length > 0 ? (
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>Producto</th>
                          <th className="num">Unid. / Lb</th>
                          <th className="num">Cant.</th>
                          <th className="num">Costo</th>
                          <th className="num">ISV</th>
                          <th className="num">Total</th>
                          <th></th>
                        </tr>
                      </thead>
                      <tbody>
                        {lineas.map((l, idx) => {
                          const base = Number(l.cantidad || 0) * Number(l.costo_unitario || 0)
                          const imp = base * (l.tasa / 100)
                          return (
                            <tr key={idx} style={!l.producto_id ? { background: "#fef2f2" } : undefined}>
                              <td className="muted">{idx + 1}</td>
                              <td>
                                {l.producto_id ? (
                                  <div>
                                    <strong>{l.nombre}</strong> {l.lote ? `(${l.lote})` : ""}
                                    {l.fecha_vencimiento ? (
                                      <div className="perm-help">Vence: {fmtDate(l.fecha_vencimiento)}</div>
                                    ) : null}
                                  </div>
                                ) : (
                                  <div className="stack" style={{ gap: "0.35rem" }}>
                                    <span className="badge-pill badge-danger">
                                      No encontrado: {l.codigo_extraido || l.descripcion_extraida || l.nombre}
                                    </span>
                                    <SearchableSelect
                                      value=""
                                      onChange={(val) => assignCatalogProductToLine(idx, val)}
                                      placeholder="Asignar producto del catálogo…"
                                      searchPlaceholder="Buscar en catálogo…"
                                      options={(data.productos ?? []).map((p) => ({
                                        value: String(p.id),
                                        label: p.nombre,
                                        sublabel: p.codigo ? `Cód. ${p.codigo}` : p.unidad,
                                        keywords: `${p.codigo ?? ""} ${p.codigo_barra ?? ""} ${(p.codigos_barra ?? [])
                                          .map((cb) => (typeof cb === "string" ? cb : cb.codigo))
                                          .join(" ")}`,
                                      }))}
                                    />
                                  </div>
                                )}
                              </td>
                              <td className="num">
                                <div className="perm-help">
                                  {Number(l.unidades_facturadas || 0) > 0 ? `${l.unidades_facturadas} un` : "—"} /{" "}
                                  {Number(l.peso_libras_facturado || 0) > 0 ? `${l.peso_libras_facturado} lb` : "—"}
                                </div>
                              </td>
                              <td className="num">{l.cantidad || "0"}</td>
                              <td className="num">{money(l.costo_unitario)}</td>
                              <td className="num">{l.tasa}% ({money(imp)})</td>
                              <td className="num"><strong>{money(base + imp)}</strong></td>
                              <td>
                                <button
                                  type="button"
                                  className="button button-quiet"
                                  onClick={() => setLineas((prev) => prev.filter((_, i) => i !== idx))}
                                >
                                  Quitar
                                </button>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                      <tfoot>
                        <tr>
                          <td colSpan={6} className="num"><strong>Suma calculada de líneas (con ISV):</strong></td>
                          <td className="num"><strong>{money(sumaLineasCalculada)}</strong></td>
                          <td></td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                ) : null}

                <div style={{ padding: "0.75rem", background: "#f8fafc", borderRadius: 8, border: "1px solid var(--line)" }}>
                  <p style={{ fontWeight: 700, marginBottom: "0.5rem" }}>Retención fiscal SAR (Honduras · opcional)</p>
                  <div className="filter-grid">
                    <label>
                      Tipo de retención
                      <select
                        value={tipoRetencion}
                        onChange={(e) => {
                          const nextTipo = e.target.value
                          setTipoRetencion(nextTipo)
                          const pct =
                            nextTipo === "isr_12_5"
                              ? "12.5"
                              : nextTipo === "isr_1"
                                ? "1"
                                : nextTipo === "ninguna"
                                  ? "0"
                                  : pctRetencion
                          setPctRetencion(pct)
                          const sub = lineas.reduce((acc, l) => acc + Number(l.cantidad || 0) * Number(l.costo_unitario || 0), 0)
                          const isv = lineas.reduce(
                            (acc, l) => acc + (Number(l.cantidad || 0) * Number(l.costo_unitario || 0) * l.tasa) / 100,
                            0,
                          )
                          const base = nextTipo === "isv_retenido" && isv > 0 ? isv : sub
                          const calc = nextTipo === "ninguna" ? 0 : (base * Number(pct || 0)) / 100
                          setMontoRetencion(calc.toFixed(2))
                        }}
                      >
                        <option value="ninguna">Sin retención</option>
                        <option value="isr_12_5">ISR 12.5% (Honorarios / Servicios)</option>
                        <option value="isr_1">ISR 1% (Compras / Servicios)</option>
                        <option value="isr_otro">ISR Otro %</option>
                        <option value="isv_retenido">ISV Retenido</option>
                      </select>
                    </label>
                    {tipoRetencion !== "ninguna" ? (
                      <>
                        <label>
                          Porcentaje (%)
                          <SmartNumberInput
                            decimals={2}
                            min={0}
                            max={100}
                            value={pctRetencion}
                            onChange={(pct) => {
                              setPctRetencion(pct)
                              const sub = lineas.reduce((acc, l) => acc + Number(l.cantidad || 0) * Number(l.costo_unitario || 0), 0)
                              const isv = lineas.reduce(
                                (acc, l) => acc + (Number(l.cantidad || 0) * Number(l.costo_unitario || 0) * l.tasa) / 100,
                                0,
                              )
                              const base = tipoRetencion === "isv_retenido" && isv > 0 ? isv : sub
                              setMontoRetencion(((base * Number(pct || 0)) / 100).toFixed(2))
                            }}
                          />
                        </label>
                        <label>
                          Monto retenido (L)
                          <input
                            type="text"
                            inputMode="decimal"
                            value={montoRetencion}
                            onChange={(e) => setMontoRetencion(sanitizeMoneyInput(e.target.value))}
                            onBlur={() => setMontoRetencion((v) => formatMoneyBlur(v))}
                          />
                        </label>
                        <label>
                          N° Comprobante retención SAR
                          <input
                            value={compRetencion}
                            onChange={(e) => setCompRetencion(e.target.value)}
                            placeholder="Ej. RET-001-000123"
                          />
                        </label>
                      </>
                    ) : null}
                  </div>
                  {tipoRetencion !== "ninguna" ? (
                    <p className="perm-help" style={{ marginTop: "0.45rem" }}>
                      Neto a pagar al proveedor:{" "}
                      <strong>{money(Math.max(sumaLineasCalculada - Number(montoRetencion || 0), 0))}</strong>
                    </p>
                  ) : null}
                </div>

                <label>
                  Observaciones
                  <input value={notaCompra} onChange={(e) => setNotaCompra(e.target.value)} placeholder="Notas de factura o guía" />
                </label>

                {anomaliasDetectadas.length > 0 ? (
                  <div
                    role="alert"
                    style={{
                      padding: "0.75rem 0.9rem",
                      borderRadius: 10,
                      background: "#fffbeb",
                      border: "1px solid #f59e0b",
                      color: "#92400e",
                    }}
                  >
                    <p style={{ margin: "0 0 0.4rem", fontWeight: 700 }}>
                      Análisis automático de anomalías ({anomaliasDetectadas.length} hallazgo{anomaliasDetectadas.length === 1 ? "" : "s"})
                    </p>
                    <ul style={{ margin: "0 0 0.5rem", paddingLeft: "1.2rem" }}>
                      {anomaliasDetectadas.map((a, idx) => (
                        <li key={idx} style={{ marginBottom: "0.2rem" }}>
                          {a.mensaje}
                        </li>
                      ))}
                    </ul>
                    {tieneAdvertenciasAnomalia ? (
                      <label
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: "0.5rem",
                          fontWeight: 700,
                          color: "#78350f",
                          cursor: "pointer",
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={guardarBajoResponsabilidad}
                          onChange={(e) => setGuardarBajoResponsabilidad(e.target.checked)}
                          style={{ width: "auto" }}
                        />
                        Guardar de todos modos bajo mi responsabilidad
                      </label>
                    ) : null}
                  </div>
                ) : null}

                {compraError ? (
                  <p className="notice" role="alert" style={{ margin: 0 }}>
                    {compraError}
                  </p>
                ) : null}

                <p className="perm-help" style={{ margin: 0 }}>
                  Esta compra se guardará como <strong>Pendiente de comprobación en Bodega</strong>. El stock no se habilitará para venta hasta que Bodega confirme la recepción física.
                </p>

                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowCompraModal(false)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving || scanningAi}>
                    {saving ? "Guardando…" : "Guardar compra (Enviar a Bodega)"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      <AsociarCodigoBarraModal
        open={showAsociarModal}
        codigo={unknownScanCode}
        productos={data?.productos}
        onClose={() => {
          setShowAsociarModal(false)
          window.setTimeout(() => {
            compraScanRef.current?.focus()
          }, 0)
        }}
        onAsociado={(res) => {
          applyPurchaseResolvedScan(res)
        }}
      />

      {/* Modal: Nuevo proveedor */}
      <Modal
        open={showProvModal}
        onClose={() => setShowProvModal(false)}
        title="Nuevo proveedor"
        maxWidthClass="max-w-2xl"
      >
        <form className="stack" onSubmit={onCreateProveedor} noValidate>
                <div className="filter-grid">
                  <label>
                    Nombre o razón social *
                    <input value={pNombre} onChange={(e) => setPNombre(e.target.value)} required placeholder="Ej. CADECA / Pollo Rey" />
                  </label>
                  <label>
                    RTN
                    <input value={pRtn} onChange={(e) => setPRtn(e.target.value)} placeholder="08019003259634" />
                  </label>
                  <label>
                    Contacto
                    <input value={pContacto} onChange={(e) => setPContacto(e.target.value)} placeholder="Nombre del representante" />
                  </label>
                  <label>
                    Teléfono
                    <input value={pTelefono} onChange={(e) => setPTelefono(e.target.value)} placeholder="2275-3000" />
                  </label>
                  <label>
                    Condición habitual
                    <select value={pCondicion} onChange={(e) => setPCondicion(e.target.value)}>
                      <option value="credito">Crédito</option>
                      <option value="contado">Contado</option>
                    </select>
                  </label>
                  <label>
                    Días de crédito
                    <SmartNumberInput decimals={0} min={0} value={pDias} onChange={setPDias} />
                  </label>
                </div>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowProvModal(false)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Guardar proveedor"}
                  </button>
                </div>
              </form>
      </Modal>

      {/* Modal bloqueante: Registrar pago a proveedor (CxP) */}
      {abonoTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 520 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Cuentas por pagar</p>
                <h2>Registrar pago · {abonoTarget.proveedor_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setAbonoTarget(null)}>Cancelar</button>
            </div>
            <div className="modal-body-blocking">
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Factura <strong>{abonoTarget.numero_factura}</strong> · Saldo pendiente: <strong>{money(abonoTarget.saldo_pendiente)}</strong>
              </p>
              <form className="stack" onSubmit={onSaveAbono} noValidate>
                <label>
                  Monto a pagar (L) *
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={abonoMonto}
                    onChange={(e) => setAbonoMonto(sanitizeMoneyInput(e.target.value))}
                    onBlur={() => setAbonoMonto((v) => formatMoneyBlur(v))}
                    required
                  />
                </label>
                <label>
                  Forma de pago
                  <select value={abonoForma} onChange={(e) => setAbonoForma(e.target.value)}>
                    <option value="efectivo">Efectivo</option>
                    {TIPOS_PAGO_BANCO.map((t) => (
                      <option key={t.code} value={t.code}>
                        {t.label}
                      </option>
                    ))}
                    <option value="cheque">Cheque</option>
                  </select>
                </label>
                {abonoForma !== "efectivo" ? (
                  <label>
                    Banco
                    <select value={abonoBanco} onChange={(e) => setAbonoBanco(e.target.value)}>
                      {BANCOS_HONDURAS.map((b) => (
                        <option key={b.code} value={b.code}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
                <label>
                  Referencia / Comprobante
                  <input value={abonoRef} onChange={(e) => setAbonoRef(e.target.value)} placeholder="# Transferencia o cheque" />
                </label>
                <div style={{ padding: "0.65rem", background: "#f8fafc", borderRadius: 8, border: "1px solid var(--line)" }}>
                  <p style={{ fontWeight: 700, marginBottom: "0.4rem", fontSize: "0.9rem" }}>Retención fiscal al pagar (opcional)</p>
                  <label>
                    Tipo de retención
                    <select
                      value={abonoTipoRet}
                      onChange={(e) => {
                        const t = e.target.value
                        setAbonoTipoRet(t)
                        const pct = t === "isr_12_5" ? "12.5" : t === "isr_1" ? "1" : t === "ninguna" ? "0" : abonoPctRet
                        setAbonoPctRet(pct)
                        const base = t === "isv_retenido" && Number(abonoTarget.impuesto) > 0
                          ? Number(abonoTarget.impuesto)
                          : Number(abonoTarget.subtotal)
                        const ret = t === "ninguna" ? 0 : (base * Number(pct || 0)) / 100
                        setAbonoMontoRet(ret.toFixed(2))
                      }}
                    >
                      <option value="ninguna">Sin retención</option>
                      <option value="isr_12_5">ISR 12.5% (Honorarios / Servicios)</option>
                      <option value="isr_1">ISR 1% (Compras / Servicios)</option>
                      <option value="isr_otro">ISR Otro %</option>
                      <option value="isv_retenido">ISV Retenido</option>
                    </select>
                  </label>
                  {abonoTipoRet !== "ninguna" ? (
                    <div className="filter-grid" style={{ marginTop: "0.4rem" }}>
                      <label>
                        % Retención
                        <SmartNumberInput
                          decimals={2}
                          min={0}
                          max={100}
                          value={abonoPctRet}
                          onChange={setAbonoPctRet}
                        />
                      </label>
                      <label>
                        Monto retenido (L)
                        <input
                          type="text"
                          inputMode="decimal"
                          value={abonoMontoRet}
                          onChange={(e) => setAbonoMontoRet(sanitizeMoneyInput(e.target.value))}
                          onBlur={() => setAbonoMontoRet((v) => formatMoneyBlur(v))}
                        />
                      </label>
                      <label>
                        Comprobante SAR
                        <input
                          value={abonoCompRet}
                          onChange={(e) => setAbonoCompRet(e.target.value)}
                          placeholder="RET-..."
                        />
                      </label>
                    </div>
                  ) : null}
                </div>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setAbonoTarget(null)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Registrando…" : "Confirmar pago"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      <AsociarCodigoBarraModal
        open={showAsociarModal}
        codigo={unknownScanCode}
        productos={data?.productos}
        onClose={() => {
          setShowAsociarModal(false)
          window.setTimeout(() => {
            compraScanRef.current?.focus()
          }, 0)
        }}
        onAsociado={(res) => {
          applyPurchaseResolvedScan(res)
        }}
      />
      <Modal
        open={Boolean(editProvTarget)}
        onClose={() => setEditProvTarget(null)}
        title={editProvTarget ? `Editar proveedor: ${editProvTarget.nombre}` : "Editar proveedor"}
        maxWidthClass="max-w-lg"
      >
        <form className="stack" onSubmit={onSaveEditProveedor} noValidate>
          {editProvError ? <p className="error-banner">{editProvError}</p> : null}
          <div className="filter-grid">
            <label>
              Condición de pago *
              <select value={editProvCondicion} onChange={(e) => setEditProvCondicion(e.target.value)}>
                <option value="contado">Solo Contado</option>
                <option value="credito">Acepta Crédito</option>
              </select>
            </label>
            {editProvCondicion === "credito" ? (
              <label>
                Días de crédito
                <SmartNumberInput
                  decimals={0}
                  min={0}
                  max={365}
                  value={editProvDias}
                  onChange={setEditProvDias}
                />
              </label>
            ) : null}
            <label>
              RTN
              <input value={editProvRtn} onChange={(e) => setEditProvRtn(e.target.value)} placeholder="Opcional" />
            </label>
            <label>
              Contacto
              <input value={editProvContacto} onChange={(e) => setEditProvContacto(e.target.value)} placeholder="Nombre de contacto" />
            </label>
            <label>
              Teléfono
              <input value={editProvTelefono} onChange={(e) => setEditProvTelefono(e.target.value)} placeholder="Ej. 9988-7766" />
            </label>
          </div>
          <div className="actions" style={{ justifyContent: "flex-end" }}>
            <button type="button" className="button button-quiet" onClick={() => setEditProvTarget(null)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving}>
              {saving ? "Guardando…" : "Guardar cambios"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(devolucionTarget)}
        title={devolucionTarget ? `Devolución a proveedor · ${devolucionTarget.codigo}` : "Devolución a proveedor"}
        onClose={() => setDevolucionTarget(null)}
      >
        {devolucionTarget ? (
          <form
            className="stack"
            noValidate
            onSubmit={async (e) => {
              e.preventDefault()
              if (!devNotaProv.trim()) {
                setDevError("Ingresa el N° de Nota de Crédito / Débito del proveedor.")
                return
              }
              if (!devMotivo.trim()) {
                setDevError("Ingresa el motivo de la devolución.")
                return
              }
              const lineas = (devolucionTarget.lineas ?? [])
                .filter((l) => Number(devCantidades[l.id] || 0) > 0)
                .map((l) => ({ compra_linea_id: l.id, cantidad: devCantidades[l.id] }))
              if (lineas.length === 0) {
                setDevError("Indica la cantidad a devolver en al menos un producto.")
                return
              }
              setSaving(true)
              setDevError("")
              try {
                await api(`/api/compras/${devolucionTarget.id}/devoluciones/`, {
                  method: "POST",
                  body: JSON.stringify({
                    numero_nota_proveedor: devNotaProv.trim(),
                    motivo: devMotivo.trim(),
                    lineas,
                  }),
                })
                setDevolucionTarget(null)
                setSuccess(`Devolución registrada sobre compra ${devolucionTarget.codigo}. Inventario, Kárdex y CxP actualizados.`)
                await loadAll()
              } catch (err) {
                setDevError(err instanceof ApiError ? err.message : "No se pudo registrar la devolución.")
              } finally {
                setSaving(false)
              }
            }}
          >
            {devError ? <p className="alert-error">{devError}</p> : null}
            <p className="muted" style={{ margin: 0 }}>
              Proveedor: <strong>{devolucionTarget.proveedor_nombre}</strong> · Factura:{" "}
              <strong className="code-mono">{devolucionTarget.numero_factura}</strong> · Ubicación:{" "}
              <strong>{devolucionTarget.ubicacion_nombre}</strong>
            </p>
            <div className="filter-grid">
              <label>
                N° Nota de Crédito / Débito del proveedor
                <input
                  value={devNotaProv}
                  onChange={(e) => setDevNotaProv(e.target.value)}
                  placeholder="Ej. NC-PROV-0012"
                  required
                />
              </label>
              <label>
                Motivo de la devolución
                <input
                  value={devMotivo}
                  onChange={(e) => setDevMotivo(e.target.value)}
                  placeholder="Producto dañado, vencido, discrepancia..."
                  required
                />
              </label>
            </div>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Producto</th>
                    <th>Lote</th>
                    <th className="num">Recibido</th>
                    <th className="num">Costo</th>
                    <th className="num">Cant. a devolver</th>
                  </tr>
                </thead>
                <tbody>
                  {(devolucionTarget.lineas ?? []).map((l) => (
                    <tr key={l.id}>
                      <td><strong>{l.producto_nombre}</strong></td>
                      <td className="code-mono">{l.lote_recibido || l.lote || "—"}</td>
                      <td className="num">{l.cantidad_recibida ?? l.cantidad}</td>
                      <td className="num">{money(l.costo_unitario)}</td>
                      <td className="num" style={{ minWidth: 120 }}>
                        <SmartNumberInput
                          decimals={3}
                          min={0}
                          max={l.cantidad_recibida ?? l.cantidad}
                          value={devCantidades[l.id] ?? ""}
                          onChange={(val) => setDevCantidades((prev) => ({ ...prev, [l.id]: val }))}
                          placeholder="0.000"
                          style={{ width: "100%", textAlign: "right" }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="button button-quiet" onClick={() => setDevolucionTarget(null)}>
                Cancelar
              </button>
              <button type="submit" className="button button-primary" disabled={saving}>
                {saving ? "Procesando..." : "Confirmar Devolución"}
              </button>
            </div>
          </form>
        ) : null}
      </Modal>

      <VouchersBancosPanel mode="proveedores" title="Vouchers y Transferencias de Pagos a Proveedores" />
    </div>
  )
}
