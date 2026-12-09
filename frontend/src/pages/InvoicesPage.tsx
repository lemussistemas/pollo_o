import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Link, Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"
import {
  DENOMINACIONES,
  emptyDesglose,
  hasAnyDesglose,
  sumDesglose,
  type DesgloseBilletes,
} from "../components/BillDenominationInputs.tsx"
import { InvoiceSheet, type Documento } from "../components/InvoiceSheet.tsx"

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
  const isGerenciaOrContabilidad = roleCode === "gerencia" || roleCode === "contador"

  const [tab, setTab] = useState<"historico" | "nueva">("historico")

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

  // New PDV invoice view
  const [puntoId, setPuntoId] = useState("")
  const [clienteId, setClienteId] = useState("")
  const [fecha, setFecha] = useState(() => new Date().toISOString().slice(0, 10))
  const [dia, setDia] = useState<DiaPayload | null>(null)
  const [prodSearch, setProdSearch] = useState("")
  const [qtys, setQtys] = useState<Record<string, string>>({})
  const [condicionVenta, setCondicionVenta] = useState<"contado" | "credito">("contado")
  const [efectivo, setEfectivo] = useState("")
  const [transferencia, setTransferencia] = useState("")
  const [refTransferencia, setRefTransferencia] = useState("")
  const [llevaCai, setLlevaCai] = useState(false)
  const [cfLoading, setCfLoading] = useState(false)
  const [desgloseEntrada, setDesgloseEntrada] = useState<DesgloseBilletes>(() => emptyDesglose())
  const [desgloseSalida, setDesgloseSalida] = useState<DesgloseBilletes>(() => emptyDesglose())
  const [vueltoAviso, setVueltoAviso] = useState("")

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
      setPuntoId(String(data.puntos[0].id))
    }
  }, [histQ, histPunto, histCanal, histEstado, histDesde, histHasta, histOrden, puntoId])

  const loadDia = useCallback(async () => {
    if (!can("facturacion.pdv") || !puntoId) return
    const params = new URLSearchParams({ punto: puntoId })
    if (clienteId) params.set("cliente", clienteId)
    const data = await api<DiaPayload>(`/api/facturacion/facturas/?${params.toString()}`)
    setDia(data)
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
  }, [allowed, loadHistorico])

  useEffect(() => {
    if (!allowed || tab !== "nueva") return
    void loadDia().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el punto de venta."),
    )
    void loadReabastecimientos().catch(() => {})
  }, [allowed, tab, loadDia, loadReabastecimientos])

  if (!allowed) return <Navigate to="/" replace />

  const selectedPuntoName = dia?.puntos.find((p) => String(p.id) === puntoId)?.name || "este punto"
  const selectedCliente = dia?.clientes.find((c) => String(c.id) === clienteId) || null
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
  const faltanteEfectivo = Math.max(0, Math.round((totalCalculado - transferNum) * 100) / 100)
  const efectivoRecibido = Number(efectivo) || 0
  const efectivoAplicado = Math.min(efectivoRecibido, faltanteEfectivo)
  const pagoTotal = Math.round((efectivoAplicado + transferNum) * 100) / 100
  const saldoCalculado = Math.max(0, Math.round((totalCalculado - pagoTotal) * 100) / 100)
  const vueltoCalculado = Math.max(0, Math.round((efectivoRecibido - faltanteEfectivo) * 100) / 100)
  const totalRecibidoBilletes = sumDesglose(desgloseEntrada)
  const totalVueltoBilletes = sumDesglose(desgloseSalida)
  const mostrarGaveta = Boolean(dia?.caja_abierta) && (condicionVenta === "contado" || efectivoRecibido > 0)

  function onTapBillIn(denom: (typeof DENOMINACIONES)[number], delta: number) {
    setVueltoAviso("")
    setDesgloseEntrada((prev) => {
      const next = { ...prev, [denom]: Math.max(0, (prev[denom] || 0) + delta) }
      setEfectivo(sumDesglose(next).toFixed(2))
      return next
    })
  }

  function onChangeMonedasIn(raw: string) {
    setVueltoAviso("")
    setDesgloseEntrada((prev) => {
      const next = { ...prev, monedas: raw || "0.00" }
      setEfectivo(sumDesglose(next).toFixed(2))
      return next
    })
  }

  function onClearBillsIn() {
    setDesgloseEntrada(emptyDesglose())
    setDesgloseSalida(emptyDesglose())
    setEfectivo("0.00")
    setVueltoAviso("")
  }

  function onTapBillOut(denom: (typeof DENOMINACIONES)[number], delta: number) {
    const disp = Number(dia?.caja_abierta?.desglose_actual?.[denom] || 0)
    setVueltoAviso("")
    setDesgloseSalida((prev) => {
      const nextQty = Math.min(disp, Math.max(0, (prev[denom] || 0) + delta))
      return { ...prev, [denom]: nextQty }
    })
  }

  function onSugerirVueltoAutomatico() {
    if (!dia?.caja_abierta || vueltoCalculado <= 0) return
    const disp = dia.caja_abierta.desglose_actual
    const sugerido = emptyDesglose()
    let restante = Math.round(vueltoCalculado * 100) / 100

    for (const denom of DENOMINACIONES) {
      const valor = Number(denom)
      const disponibles = Number(disp[denom] || 0)
      if (disponibles <= 0 || restante < valor) continue
      const maxNecesario = Math.floor((restante + 0.0001) / valor)
      const tomar = Math.min(disponibles, maxNecesario)
      if (tomar > 0) {
        sugerido[denom] = tomar
        restante = Math.round((restante - tomar * valor) * 100) / 100
      }
    }

    const monedasDisp = Number(disp.monedas || 0)
    if (restante > 0 && monedasDisp > 0) {
      const usarMon = Math.min(restante, monedasDisp)
      sugerido.monedas = usarMon.toFixed(2)
      restante = Math.round((restante - usarMon) * 100) / 100
    }

    setDesgloseSalida(sugerido)
    if (restante > 0.009) {
      setVueltoAviso(
        `Faltan ${money(restante)} en sencillo dentro de la gaveta para completar el vuelto exacto. Ajusta los billetes o solicita cambio.`,
      )
    } else {
      setVueltoAviso("")
    }
  }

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
      setDesgloseEntrada(emptyDesglose())
      setDesgloseSalida(emptyDesglose())
      setVueltoAviso("")
    }
  }

  function onPagoExacto() {
    const faltante = Math.max(0, totalCalculado - (Number(transferencia) || 0))
    setEfectivo(faltante.toFixed(2))
    setDesgloseSalida(emptyDesglose())
    setVueltoAviso("")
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
      (item.lote || "").toLowerCase().includes(term)
    )
  })

  const filteredCatalogo = (reabData?.catalogo ?? []).filter((prod) => {
    const term = reabSearch.trim().toLowerCase()
    if (!term) return true
    return prod.nombre.toLowerCase().includes(term) || prod.codigo.toLowerCase().includes(term)
  })

  const reabSelectedCount = Object.values(reabQtys).filter((q) => Number(q) > 0).length

  async function onEmitInvoice(event: FormEvent) {
    event.preventDefault()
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
    const pagos: { forma: string; monto: string; referencia?: string }[] = []
    if (efectivoAplicado > 0) pagos.push({ forma: "efectivo", monto: efectivoAplicado.toFixed(2) })
    if (transferNum > 0) {
      pagos.push({ forma: "transferencia", monto: transferNum.toFixed(2), referencia: refTransferencia })
    }

    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const payloadBody: Record<string, unknown> = {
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
      const res = await api<DiaPayload & { factura_id: number }>("/api/facturacion/facturas/", {
        method: "POST",
        body: JSON.stringify(payloadBody),
      })
      setDia(res)
      setQtys({})
      setCondicionVenta("contado")
      setEfectivo("")
      setTransferencia("")
      setRefTransferencia("")
      setLlevaCai(false)
      setDesgloseEntrada(emptyDesglose())
      setDesgloseSalida(emptyDesglose())
      setVueltoAviso("")
      setSuccess(
        llevaCai
          ? "Factura fiscal con CAI emitida correctamente."
          : "Comprobante interno (sin CAI) emitido correctamente.",
      )
      const createdDoc = res.facturas.find((f) => f.id === res.factura_id) || null
      if (createdDoc) setSelectedDoc(createdDoc)
      await loadHistorico()
      setTab("historico")
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo emitir la factura.")
    } finally {
      setSaving(false)
    }
  }

  async function onSaveRange(event: FormEvent) {
    event.preventDefault()
    if (!puntoId) return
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

  async function onAnular(id: number, motivo: string) {
    setError("")
    const isRoute = selectedDoc && (selectedDoc as Documento & { canal?: string }).canal === "ruta"
    const url = isRoute ? `/api/facturacion/ruta/${id}/anular/` : `/api/facturacion/facturas/${id}/anular/`
    await api(url, { method: "POST", body: JSON.stringify({ motivo }) })
    setSuccess("Factura anulada.")
    setSelectedDoc(null)
    await loadHistorico()
  }

  async function onAbono(id: number, forma: string, monto: string, referencia: string) {
    setError("")
    const isRoute = selectedDoc && (selectedDoc as Documento & { canal?: string }).canal === "ruta"
    const url = isRoute ? `/api/facturacion/ruta/${id}/abonos/` : `/api/facturacion/facturas/${id}/abonos/`
    await api(url, { method: "POST", body: JSON.stringify({ forma, monto, referencia }) })
    setSuccess("Abono registrado.")
    await loadHistorico()
  }

  async function onNota(id: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) {
    setError("")
    await api(`/api/facturacion/facturas/${id}/notas/`, {
      method: "POST",
      body: JSON.stringify({ motivo, fecha, lineas }),
    })
    setSuccess("Nota de crédito emitida.")
    await loadHistorico()
  }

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
        {canOperate ? (
          <button
            type="button"
            className="button"
            onClick={() => setTab(tab === "nueva" ? "historico" : "nueva")}
          >
            {tab === "nueva" ? "Ver histórico general" : "+ Nueva factura"}
          </button>
        ) : null}
      </header>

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
      </nav>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {tab === "historico" ? (
        <div className="stack">
          {selectedDoc ? (
            <section className="panel">
              <div className="page-head" style={{ marginBottom: "0.75rem" }}>
                <h2>Detalle de documento: {selectedDoc.codigo}</h2>
                <button type="button" className="button button-quiet" onClick={() => setSelectedDoc(null)}>
                  Cerrar detalle
                </button>
              </div>
              <InvoiceSheet
                factura={selectedDoc}
                empresa={historico?.empresa || "Depósito Olanchito"}
                canAct={canOperate}
                onAnular={onAnular}
                onAbono={onAbono}
                onNota={onNota}
              />
            </section>
          ) : null}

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
                    <th>Factura</th>
                    <th>Fecha</th>
                    <th>Dónde se facturó</th>
                    <th>Cliente</th>
                    <th>Condición / Pago</th>
                    <th className="num">Total</th>
                    <th>Estado</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {!historico || historico.facturas.length === 0 ? (
                    <tr>
                      <td colSpan={9}>No hay facturas registradas todavía.</td>
                    </tr>
                  ) : (
                    historico.facturas.map((fac, idx) => (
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
                        <td>
                          <button type="button" className="button button-quiet" onClick={() => setSelectedDoc(fac)}>
                            Ver / Imprimir
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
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
                {dia.caja_abierta.alertas_sencillo.map((al) => (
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
              <label>
                Cliente *
                <select
                  value={clienteId}
                  onChange={(e) => {
                    setClienteId(e.target.value)
                    setCondicionVenta("contado")
                  }}
                >
                  <option value="">Elige un cliente de {selectedPuntoName}…</option>
                  {dia?.clientes.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.nombre}
                      {c.es_consumidor_final
                        ? " — RTN 00000000000000 (Contado)"
                        : c.credito_habilitado
                          ? ` (Crédito L ${c.limite_credito})`
                          : " (Contado)"}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Fecha de factura
                <input type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
              </label>
            </div>
          </section>

          <form onSubmit={onEmitInvoice} className="stack">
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
                    </tr>
                  </thead>
                  <tbody>
                    {!dia || dia.pendientes.length === 0 ? (
                      <tr>
                        <td colSpan={6}>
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
                        <td colSpan={6}>No se encontraron productos que coincidan con "{prodSearch}".</td>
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
                        const sub = base + Math.round((base * tasa) / 100 * 100) / 100
                        return (
                          <tr key={itemKey}>
                            <td>
                              <strong>{item.vehiculo_nombre}</strong>
                              <div className="perm-help">{fmtDate(item.fecha)}</div>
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
                            <td className="num">{item.precio ? money(item.precio) : "Elige cliente"}</td>
                            <td className="num">
                              <input
                                type="number"
                                step={item.unidad === "libra" ? "0.5" : "1"}
                                min="0"
                                max={avail}
                                style={{ width: "110px", textAlign: "right" }}
                                value={qtys[itemKey] ?? ""}
                                placeholder="0"
                                onChange={(e) => setQtys({ ...qtys, [itemKey]: e.target.value })}
                              />
                            </td>
                            <td className="num">
                              <strong>{money(sub)}</strong>
                            </td>
                          </tr>
                        )
                      })
                    )}
                  </tbody>
                </table>
              </div>

              {reabData && reabData.solicitudes.length > 0 ? (
                <div style={{ marginTop: "1rem", paddingTop: "0.85rem", borderTop: "1px solid #f1f5f9" }}>
                  <p style={{ fontWeight: 700, marginBottom: "0.5rem", fontSize: "0.92rem" }}>
                    Solicitudes recientes de reabastecimiento ({selectedPuntoName})
                  </p>
                  <div style={{ display: "grid", gap: "0.45rem" }}>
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
                </div>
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
              <div className="pos-step-head">
                <div className="pos-step-title">
                  <span className="pos-step-num">3</span>
                  <h2>Tipo de documento, cobro y emisión</h2>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div className="perm-help">
                    Subtotal: {money(subtotalBase)} · ISV: {money(totalIsv)}
                  </div>
                  <div style={{ fontSize: "1.1rem", fontWeight: 800, color: "#0a2540" }}>
                    Total: {money(totalCalculado)}
                  </div>
                </div>
              </div>

              <p style={{ fontWeight: 700, marginBottom: "0.45rem" }}>Tipo de documento</p>
              <div className="cai-card-grid">
                <button
                  type="button"
                  className={!llevaCai ? "cai-choice-card active" : "cai-choice-card"}
                  onClick={() => setLlevaCai(false)}
                >
                  <span className="cai-choice-title">Comprobante Interno (Sin CAI)</span>
                  <span className="cai-choice-sub">Por defecto · No consume correlativo fiscal SAR.</span>
                </button>
                <button
                  type="button"
                  className={llevaCai ? "cai-choice-card active-fiscal" : "cai-choice-card"}
                  onClick={() => setLlevaCai(true)}
                >
                  <span className="cai-choice-title">Factura Fiscal (Con CAI)</span>
                  <span className="cai-choice-sub">Usa correlativo SAR vigente (XXX-XXX-XX-00000000).</span>
                </button>
              </div>

              <div
                style={{
                  padding: "0.85rem 1rem",
                  borderRadius: "10px",
                  border: "1px solid #e2e8f0",
                  background: condicionVenta === "credito" ? "#fffbeb" : "#f8fafc",
                  marginBottom: "0.95rem",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "0.75rem",
                    flexWrap: "wrap",
                    marginBottom: "0.5rem",
                  }}
                >
                  <p style={{ fontWeight: 700, margin: 0 }}>Condición de venta</p>
                  {selectedCliente ? (
                    creditoDisponible ? (
                      <span className="badge-pill badge-info">
                        Crédito aprobado: {money(limiteCredito)} · Disponible: {money(creditoRestante)}
                      </span>
                    ) : (
                      <span className="badge-pill badge-muted">Cliente solo contado</span>
                    )
                  ) : (
                    <span className="perm-help">Selecciona un cliente para validar límite de crédito</span>
                  )}
                </div>

                <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap", alignItems: "center" }}>
                  <button
                    type="button"
                    className={condicionVenta === "contado" ? "button" : "button button-quiet"}
                    onClick={() => onSelectCondicion("contado")}
                  >
                    CONTADO
                  </button>
                  <button
                    type="button"
                    className={condicionVenta === "credito" ? "button" : "button button-quiet"}
                    disabled={!creditoDisponible}
                    onClick={() => onSelectCondicion("credito")}
                  >
                    CRÉDITO
                  </button>
                  {!creditoDisponible && selectedCliente ? (
                    <span className="perm-help">Cliente solo contado (sin límite de crédito aprobado).</span>
                  ) : null}
                </div>

                {condicionVenta === "credito" ? (
                  <div style={{ marginTop: "0.65rem" }}>
                    <p style={{ margin: 0, fontWeight: 600 }}>
                      Saldo que pasará a Cuentas por Cobrar: <strong>{money(saldoCalculado)}</strong>
                      {pagoTotal > 0 ? (
                        <span className="perm-help"> (Abono inicial: {money(pagoTotal)})</span>
                      ) : (
                        <span className="perm-help"> (Puedes registrar un abono inicial en efectivo o transferencia si aplica)</span>
                      )}
                    </p>
                    {saldoCalculado > creditoRestante ? (
                      <p className="notice" style={{ marginTop: "0.45rem", marginBottom: 0 }}>
                        El saldo ({money(saldoCalculado)}) excede el crédito disponible del cliente ({money(creditoRestante)}).
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </div>

              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Total a cobrar: <strong>{money(totalCalculado)}</strong> · Pagado: <strong>{money(pagoTotal)}</strong> · Saldo:{" "}
                <strong>{money(saldoCalculado)}</strong>.{" "}
                {condicionVenta === "credito"
                  ? `Venta a CRÉDITO: ${money(saldoCalculado)} pasará a Cuentas por Cobrar.`
                  : "Venta de CONTADO: el pago en efectivo y/o transferencia debe cubrir el total."}
              </p>
              <div className="filter-grid">
                <label>
                  {condicionVenta === "credito" ? "Abono inicial en efectivo (L)" : "Pago en efectivo (L)"}
                  <div style={{ display: "flex", gap: "0.45rem", alignItems: "center" }}>
                    <input
                      type="text"
                      inputMode="decimal"
                      placeholder="0.00"
                      style={{ flex: 1 }}
                      value={efectivo}
                      onChange={(e) => {
                        setVueltoAviso("")
                        setEfectivo(sanitizeMoneyInput(e.target.value))
                      }}
                      onBlur={() => setEfectivo((v) => formatMoneyBlur(v))}
                    />
                    <button
                      type="button"
                      className="button button-quiet"
                      style={{ whiteSpace: "nowrap" }}
                      disabled={totalCalculado <= 0}
                      onClick={onPagoExacto}
                    >
                      Pago exacto
                    </button>
                  </div>
                </label>
                <label>
                  {condicionVenta === "credito" ? "Abono inicial por transferencia (L)" : "Pago por transferencia (L)"}
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={transferencia}
                    onChange={(e) => setTransferencia(sanitizeMoneyInput(e.target.value))}
                    onBlur={() => setTransferencia((v) => formatMoneyBlur(v))}
                  />
                </label>
                <label>
                  Referencia de transferencia (opcional)
                  <input
                    value={refTransferencia}
                    onChange={(e) => setRefTransferencia(e.target.value)}
                    placeholder="# Comprobante"
                  />
                </label>
                <div style={{ display: "flex", alignItems: "flex-end" }}>
                  <button type="submit" className="button" style={{ width: "100%" }} disabled={saving || !canOperate}>
                    {saving ? "Emitiendo…" : "Emitir factura"}
                  </button>
                </div>
              </div>

              {mostrarGaveta && dia?.caja_abierta ? (
                <div className="cash-drawer-panel">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                    <div>
                      <strong style={{ fontSize: "1rem", color: "#0a2540" }}>
                        Gaveta de billetes · {selectedPuntoName}
                      </strong>
                      <div className="perm-help">
                        Pulsa los billetes que entrega el cliente para sumar el pago en efectivo, o escribe el monto arriba.
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: "0.45rem", alignItems: "center", flexWrap: "wrap" }}>
                      <span className="badge-pill badge-info">
                        Recibido en billetes: {money(totalRecibidoBilletes)}
                      </span>
                      {hasAnyDesglose(desgloseEntrada) ? (
                        <button type="button" className="button button-quiet" onClick={onClearBillsIn}>
                          Limpiar billetes
                        </button>
                      ) : null}
                    </div>
                  </div>

                  <div className="bill-tap-grid">
                    {DENOMINACIONES.map((denom) => {
                      const count = desgloseEntrada[denom] || 0
                      const disp = Number(dia.caja_abierta?.desglose_actual?.[denom] || 0)
                      const isLow = dia.caja_abierta?.alertas_sencillo?.some((a) => a.denominacion === denom)
                      return (
                        <div key={denom} className="bill-tap-wrap">
                          <button
                            type="button"
                            className={count > 0 ? "bill-tap-btn bill-tap-selected" : "bill-tap-btn"}
                            onClick={() => onTapBillIn(denom, 1)}
                          >
                            <span className="bill-tap-top">
                              <span>L {denom}</span>
                              {count > 0 ? <span className="bill-tap-count">×{count}</span> : null}
                            </span>
                            <span className={isLow ? "bill-tap-avail avail-low" : "bill-tap-avail"}>
                              En gaveta: {disp}
                            </span>
                          </button>
                          {count > 0 ? (
                            <button
                              type="button"
                              className="bill-tap-minus"
                              onClick={() => onTapBillIn(denom, -1)}
                            >
                              − Quitar 1
                            </button>
                          ) : null}
                        </div>
                      )
                    })}
                    <div className="bill-card" style={{ margin: 0, justifyContent: "space-between" }}>
                      <span className="bill-denom">
                        <span>Monedas (L)</span>
                      </span>
                      <input
                        type="text"
                        inputMode="decimal"
                        value={desgloseEntrada.monedas === "0.00" ? "" : desgloseEntrada.monedas}
                        placeholder="0.00"
                        style={{ width: "100%", textAlign: "right", padding: "0.25rem 0.4rem" }}
                        onChange={(e) => onChangeMonedasIn(sanitizeMoneyInput(e.target.value))}
                        onBlur={() =>
                          setDesgloseEntrada((prev) => ({
                            ...prev,
                            monedas: formatMoneyBlur(prev.monedas) || "0.00",
                          }))
                        }
                      />
                      <span className="bill-sub">
                        En gaveta: {money(dia.caja_abierta.desglose_actual?.monedas || 0)}
                      </span>
                    </div>
                  </div>

                  {vueltoCalculado > 0 ? (
                    <div className="stack">
                      <div className="change-callout-box" role="status">
                        <div>
                          <div className="change-callout-label">CAMBIO / VUELTO A ENTREGAR</div>
                          <div className="change-callout-amount">{money(vueltoCalculado)}</div>
                          <div style={{ fontSize: "0.86rem", marginTop: "0.2rem" }}>
                            Efectivo recibido: <strong>{money(efectivoRecibido)}</strong> − Total a cobrar en efectivo:{" "}
                            <strong>{money(faltanteEfectivo)}</strong>
                          </div>
                        </div>
                        <button type="button" className="button" onClick={onSugerirVueltoAutomatico}>
                          Sugerir vuelto automático
                        </button>
                      </div>

                      {vueltoAviso ? <p className="notice" style={{ margin: 0 }}>{vueltoAviso}</p> : null}

                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong>Billetes que salen de vuelto (resta de la gaveta al emitir)</strong>
                        <div style={{ display: "flex", gap: "0.45rem", alignItems: "center", flexWrap: "wrap" }}>
                          <span
                            className={
                              Math.abs(totalVueltoBilletes - vueltoCalculado) < 0.01
                                ? "badge-pill badge-ok"
                                : "badge-pill badge-warn"
                            }
                          >
                            Vuelto armado: {money(totalVueltoBilletes)} / {money(vueltoCalculado)}
                          </span>
                          {hasAnyDesglose(desgloseSalida) ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => {
                                setDesgloseSalida(emptyDesglose())
                                setVueltoAviso("")
                              }}
                            >
                              Limpiar vuelto
                            </button>
                          ) : null}
                        </div>
                      </div>

                      <div className="bill-tap-grid">
                        {DENOMINACIONES.map((denom) => {
                          const count = desgloseSalida[denom] || 0
                          const disp = Number(dia.caja_abierta?.desglose_actual?.[denom] || 0)
                          const agotado = disp <= count
                          return (
                            <div key={`out-${denom}`} className="bill-tap-wrap">
                              <button
                                type="button"
                                disabled={agotado}
                                className={count > 0 ? "bill-tap-btn bill-tap-out-selected" : "bill-tap-btn"}
                                onClick={() => onTapBillOut(denom, 1)}
                              >
                                <span className="bill-tap-top">
                                  <span>L {denom}</span>
                                  {count > 0 ? <span className="bill-tap-count bill-tap-count-out">−{count}</span> : null}
                                </span>
                                <span className={disp === 0 ? "bill-tap-avail avail-low" : "bill-tap-avail"}>
                                  Disp: {disp}
                                </span>
                              </button>
                              {count > 0 ? (
                                <button
                                  type="button"
                                  className="bill-tap-minus"
                                  onClick={() => onTapBillOut(denom, -1)}
                                >
                                  − Quitar 1
                                </button>
                              ) : null}
                            </div>
                          )
                        })}
                        <div className="bill-card" style={{ margin: 0, justifyContent: "space-between" }}>
                          <span className="bill-denom">
                            <span>Monedas (L)</span>
                          </span>
                          <input
                            type="text"
                            inputMode="decimal"
                            value={desgloseSalida.monedas === "0.00" ? "" : desgloseSalida.monedas}
                            placeholder="0.00"
                            style={{ width: "100%", textAlign: "right", padding: "0.25rem 0.4rem" }}
                            onChange={(e) =>
                              setDesgloseSalida((prev) => ({ ...prev, monedas: sanitizeMoneyInput(e.target.value) }))
                            }
                            onBlur={() =>
                              setDesgloseSalida((prev) => ({
                                ...prev,
                                monedas: formatMoneyBlur(prev.monedas) || "0.00",
                              }))
                            }
                          />
                          <span className="bill-sub">
                            Disp: {money(dia.caja_abierta.desglose_actual?.monedas || 0)}
                          </span>
                        </div>
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </section>
          </form>

          {isGerenciaOrContabilidad ? (
            <details className="panel">
              <summary style={{ cursor: "pointer", fontWeight: 700 }}>
                Configuración de rango fiscal (CAI) para {selectedPuntoName}
              </summary>
              <p className="perm-help" style={{ marginTop: "0.45rem" }}>
                Formato SAR obligatorio: serie <strong>XXX-XXX-XX</strong> (ej. <code>000-001-01</code>) para generar correlativos{" "}
                <code>XXX-XXX-XX-00000000</code>.
              </p>
              <form className="filter-grid" style={{ marginTop: "0.85rem" }} onSubmit={onSaveRange}>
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
                  <input type="number" min="1" value={rangoDesde} onChange={(e) => setRangoDesde(e.target.value)} required />
                </label>
                <label>
                  Hasta *
                  <input type="number" min="1" value={rangoHasta} onChange={(e) => setRangoHasta(e.target.value)} required />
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
                  <form className="stack" onSubmit={onSubmitReabastecimiento}>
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
                                    <input
                                      type="number"
                                      step={prod.unidad === "libra" ? "0.5" : "1"}
                                      min="0"
                                      style={{ width: "110px", textAlign: "right" }}
                                      placeholder="0"
                                      value={reabQtys[prod.id] ?? ""}
                                      onChange={(e) =>
                                        setReabQtys((prev) => ({ ...prev, [prod.id]: e.target.value }))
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
    </div>
  )
}
