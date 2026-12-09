import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Link, Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { InvoiceSheet, type Documento } from "../components/InvoiceSheet.tsx"

type Punto = { id: number; code: string; name: string }

type ClienteOpt = {
  id: number
  nombre: string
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
}

type HistoricoPayload = {
  empresa: string
  puntos: Punto[]
  total_count: number
  facturas: Documento[]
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

export function InvoicesPage() {
  const { can } = useAuth()
  const allowed = can("facturacion.pdv") || can("facturacion.ruta") || can("contabilidad.libros")
  const canOperate = can("facturacion.pdv", "operate")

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
  const [qtys, setQtys] = useState<Record<string, string>>({})
  const [condicionVenta, setCondicionVenta] = useState<"contado" | "credito">("contado")
  const [efectivo, setEfectivo] = useState("0.00")
  const [transferencia, setTransferencia] = useState("0.00")
  const [refTransferencia, setRefTransferencia] = useState("")
  const [llevaCai, setLlevaCai] = useState(false)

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
  }, [allowed, tab, loadDia])

  if (!allowed) return <Navigate to="/" replace />

  const selectedPuntoName = dia?.puntos.find((p) => String(p.id) === puntoId)?.name || "este punto"
  const selectedCliente = dia?.clientes.find((c) => String(c.id) === clienteId) || null
  const limiteCredito = Number(selectedCliente?.limite_credito || 0)
  const creditoDisponible = Boolean(selectedCliente?.credito_habilitado && limiteCredito > 0)
  const creditoUsado = Number(selectedCliente?.credito_usado || 0)
  const creditoRestante = Math.max(0, limiteCredito - creditoUsado)

  const getItemKey = (item: PendienteItem) => item.key ?? String(item.id)

  const totalCalculado = (dia?.pendientes ?? []).reduce((acc, item) => {
    const q = Number(qtys[getItemKey(item)] || "0")
    const p = Number(item.precio || "0")
    if (q > 0 && p > 0) return acc + q * p
    return acc
  }, 0)

  const pagoTotal = (Number(efectivo) || 0) + (Number(transferencia) || 0)
  const saldoCalculado = Math.max(0, totalCalculado - pagoTotal)

  function onSelectCondicion(next: "contado" | "credito") {
    if (next === "credito" && !creditoDisponible) return
    setCondicionVenta(next)
    if (next === "credito") {
      setEfectivo("0.00")
      setTransferencia("0.00")
      setRefTransferencia("")
    }
  }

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
    const pagos: { forma: string; monto: string; referencia?: string }[] = []
    if (Number(efectivo) > 0) pagos.push({ forma: "efectivo", monto: efectivo })
    if (Number(transferencia) > 0) {
      pagos.push({ forma: "transferencia", monto: transferencia, referencia: refTransferencia })
    }

    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<DiaPayload & { factura_id: number }>("/api/facturacion/facturas/", {
        method: "POST",
        body: JSON.stringify({
          punto_id: Number(puntoId),
          cliente_id: Number(clienteId),
          fecha,
          lleva_cai: llevaCai,
          lineas,
          pagos,
        }),
      })
      setDia(res)
      setQtys({})
      setCondicionVenta("contado")
      setEfectivo("0.00")
      setTransferencia("0.00")
      setRefTransferencia("")
      setLlevaCai(false)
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
          <section className="panel">
            <h2>Paso 1: Selecciona punto de venta y cliente</h2>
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
                      {c.nombre} {c.credito_habilitado ? `(Crédito L ${c.limite_credito})` : "(Contado)"}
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
            <section className="panel">
              <h2>Paso 2: Mercadería despachada a {selectedPuntoName} lista para facturar</h2>
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Aquí solo aparece el producto que fue despachado a <strong>{selectedPuntoName}</strong> y todavía está disponible para facturar.
              </p>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Punto / Origen</th>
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
                              padding: "0.5rem 0",
                            }}
                          >
                            <span>No hay mercadería despachada pendiente de facturar en {selectedPuntoName}.</span>
                            <Link
                              to={puntoId ? `/despacho?tab=puntos&punto=${puntoId}` : "/despacho?tab=puntos"}
                              className="button"
                            >
                              Trasladar producto desde Bodega
                            </Link>
                          </div>
                        </td>
                      </tr>
                    ) : (
                      dia.pendientes.map((item) => {
                        const itemKey = getItemKey(item)
                        const qtyVal = Number(qtys[itemKey] || "0")
                        const priceVal = Number(item.precio || "0")
                        const sub = qtyVal > 0 && priceVal > 0 ? qtyVal * priceVal : 0
                        return (
                          <tr key={itemKey}>
                            <td>
                              <strong>{item.punto_name || selectedPuntoName}</strong>
                              <div className="perm-help">
                                {item.vehiculo_nombre} · {fmtDate(item.fecha)}
                              </div>
                            </td>
                            <td>
                              {item.codigo_articulo ? <span className="code-mono">{item.codigo_articulo} </span> : null}
                              <strong>{item.producto_nombre}</strong>
                              {item.lote ? (
                                <div className="perm-help">
                                  Lote {item.lote}
                                  {item.fecha_vencimiento ? ` · vence ${fmtDate(item.fecha_vencimiento)}` : ""}
                                </div>
                              ) : null}
                            </td>
                            <td className="num">
                              {Number(item.pendiente).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                              {item.unidad === "libra" ? "LB" : "UN"}
                            </td>
                            <td className="num">{item.precio ? money(item.precio) : "Elige cliente"}</td>
                            <td className="num">
                              <input
                                type="number"
                                step="0.001"
                                min="0"
                                max={Number(item.pendiente)}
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
            </section>

            <section className="panel">
              <h2>Paso 3: Tipo de documento (CAI), cobro y emisión</h2>
              <div
                style={{
                  padding: "0.75rem 1rem",
                  borderRadius: "8px",
                  border: "1px solid var(--border)",
                  background: llevaCai ? "#fef2f2" : "#f0fdf4",
                  marginBottom: "0.85rem",
                }}
              >
                <p style={{ fontWeight: 700, marginBottom: "0.4rem" }}>¿La factura llevará CAI?</p>
                <div style={{ display: "flex", gap: "1.25rem", flexWrap: "wrap" }}>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", cursor: "pointer" }}>
                    <input
                      type="radio"
                      name="lleva_cai_pdv"
                      checked={!llevaCai}
                      onChange={() => setLlevaCai(false)}
                    />
                    <span>
                      <strong>NO – Comprobante interno</strong> (por defecto, no consume correlativo CAI)
                    </span>
                  </label>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.4rem", cursor: "pointer" }}>
                    <input
                      type="radio"
                      name="lleva_cai_pdv"
                      checked={llevaCai}
                      onChange={() => setLlevaCai(true)}
                    />
                    <span>
                      <strong>SÍ – Factura fiscal con CAI</strong> (requiere rango CAI activo y vigente de Depósito Olanchito)
                    </span>
                  </label>
                </div>
              </div>
              <div
                style={{
                  padding: "0.75rem 1rem",
                  borderRadius: "8px",
                  border: "1px solid var(--border)",
                  background: condicionVenta === "credito" ? "#fffbeb" : "#f8fafc",
                  marginBottom: "0.85rem",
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
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={efectivo}
                    onChange={(e) => setEfectivo(e.target.value)}
                  />
                </label>
                <label>
                  {condicionVenta === "credito" ? "Abono inicial por transferencia (L)" : "Pago por transferencia (L)"}
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={transferencia}
                    onChange={(e) => setTransferencia(e.target.value)}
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
                <button type="submit" className="button" disabled={saving || !canOperate}>
                  {saving ? "Emitiendo…" : "Emitir factura"}
                </button>
              </div>
            </section>
          </form>

          {canOperate ? (
            <details className="panel">
              <summary style={{ cursor: "pointer", fontWeight: 700 }}>
                Configuración de rango fiscal (CAI) para {selectedPuntoName}
              </summary>
              <form className="filter-grid" style={{ marginTop: "0.85rem" }} onSubmit={onSaveRange}>
                <label>
                  Tipo
                  <select value={rangoTipo} onChange={(e) => setRangoTipo(e.target.value)}>
                    <option value="FACTURA">Factura</option>
                    <option value="TALONARIO">Talonario</option>
                  </select>
                </label>
                <label>
                  Serie *
                  <input value={rangoSerie} onChange={(e) => setRangoSerie(e.target.value)} placeholder="000-001-01" required />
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
        </div>
      ) : null}
    </div>
  )
}
