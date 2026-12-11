import { useCallback, useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"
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
  subtotal: string
  impuesto: string
  total: string
  pagado: string
  saldo_pendiente: string
  vencida: boolean
  dias_vencidos: number
  nota: string
}

type ComprasPayload = {
  compras: CompraItem[]
  proveedores: Proveedor[]
  ubicaciones: { id: number; nombre: string; tipo: string }[]
  productos: {
    id: number
    codigo: string
    nombre: string
    unidad: string
    tipo_impuesto: string
    tasa_impuesto: string
    costo_ultimo: string
  }[]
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
  const [tab, setTab] = useState<"compras" | "cxp" | "proveedores">("compras")
  const [data, setData] = useState<ComprasPayload | null>(null)
  const [cxp, setCxp] = useState<CxPPayload | null>(null)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // Modal: Nueva compra
  const [showCompraModal, setShowCompraModal] = useState(false)
  const [compraError, setCompraError] = useState("")
  const provRef = useRef<HTMLSelectElement>(null)
  const numFacturaRef = useRef<HTMLInputElement>(null)
  const prodRef = useRef<HTMLSelectElement>(null)
  const cantRef = useRef<HTMLInputElement>(null)
  const costoRef = useRef<HTMLInputElement>(null)
  const [provId, setProvId] = useState("")
  const [numFactura, setNumFactura] = useState("")
  const [fechaCompra, setFechaCompra] = useState(() => new Date().toISOString().slice(0, 10))
  const [condicion, setCondicion] = useState("credito")
  const [ubicacionId, setUbicacionId] = useState("")
  const [notaCompra, setNotaCompra] = useState("")
  const [selProd, setSelProd] = useState("")
  const [selCant, setSelCant] = useState("")
  const [selCosto, setSelCosto] = useState("")
  const [selLote, setSelLote] = useState("")
  const [selVence, setSelVence] = useState("")
  const [lineas, setLineas] = useState<
    {
      producto_id: number
      nombre: string
      unidad: string
      tasa: number
      cantidad: string
      costo_unitario: string
      lote: string
      fecha_vencimiento: string
    }[]
  >([])

  // Modal: Nuevo proveedor
  const [showProvModal, setShowProvModal] = useState(false)
  const [pNombre, setPNombre] = useState("")
  const [pRtn, setPRtn] = useState("")
  const [pContacto, setPContacto] = useState("")
  const [pTelefono, setPTelefono] = useState("")
  const [pCondicion, setPCondicion] = useState("credito")
  const [pDias, setPDias] = useState("15")

  // Modal: Abono CxP
  const [abonoTarget, setAbonoTarget] = useState<CompraItem | null>(null)
  const [abonoMonto, setAbonoMonto] = useState("")
  const [abonoForma, setAbonoForma] = useState("transferencia")
  const [abonoRef, setAbonoRef] = useState("")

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
    }
  }, [ubicacionId, provId])

  useEffect(() => {
    void loadAll().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudieron cargar compras y cuentas por pagar."),
    )
  }, [loadAll])

  const lineaListaParaAgregar = Boolean(data && selProd && Number(selCant) > 0 && Number(selCosto) > 0)

  function buildPendingLinea() {
    if (!data || !selProd || Number(selCant) <= 0 || Number(selCosto) <= 0) return null
    const p = data.productos.find((x) => String(x.id) === selProd)
    if (!p) return null
    return {
      producto_id: p.id,
      nombre: p.nombre,
      unidad: p.unidad,
      tasa: Number(p.tasa_impuesto || 0),
      cantidad: selCant,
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
    setSelCosto("")
    setSelLote("")
    setSelVence("")
  }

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
          nota: notaCompra,
          lineas: lineasFinales.map((l) => ({
            producto_id: l.producto_id,
            cantidad: l.cantidad,
            costo_unitario: l.costo_unitario,
            lote: l.lote,
            fecha_vencimiento: l.fecha_vencimiento || null,
          })),
        }),
      })
      setSuccess("Compra recibida en inventario y registrada correctamente.")
      setShowCompraModal(false)
      setNumFactura("")
      setNotaCompra("")
      setLineas([])
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar la compra.")
    } finally {
      setSaving(false)
    }
  }

  async function onCreateProveedor(e: FormEvent) {
    e.preventDefault()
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

  async function onSaveAbono(e: FormEvent) {
    e.preventDefault()
    if (!abonoTarget) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/cxp/${abonoTarget.id}/abonos/`, {
        method: "POST",
        body: JSON.stringify({
          monto: abonoMonto,
          forma_pago: abonoForma,
          referencia: abonoRef,
        }),
      })
      setSuccess(`Pago registrado a factura ${abonoTarget.numero_factura} (${abonoTarget.proveedor_nombre}).`)
      setAbonoTarget(null)
      setAbonoMonto("")
      setAbonoRef("")
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el abono.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Abastecimiento y obligaciones · Fase 1</p>
          <h1>Compras, Recepción y Cuentas por Pagar</h1>
          <p className="lede">
            Registra facturas de proveedores con recepción directa en Bodega Principal o Cuarto Frío y controla los pagos pendientes.
          </p>
        </div>
        <div className="actions">
          <button type="button" className="button button-quiet" onClick={() => setShowProvModal(true)}>
            + Nuevo proveedor
          </button>
          <button type="button" className="button" onClick={() => setShowCompraModal(true)}>
            + Registrar compra
          </button>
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
        <button type="button" className={tab === "proveedores" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("proveedores")}>
          Proveedores ({data?.proveedores.length ?? 0})
        </button>
      </div>

      {tab === "compras" ? (
        <section className="panel">
          <h2>Historial de compras y recepciones</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Código</th>
                  <th>Fecha</th>
                  <th>Proveedor</th>
                  <th>Factura prov.</th>
                  <th>Recibido en</th>
                  <th>Condición</th>
                  <th className="num">Total</th>
                  <th className="num">Saldo</th>
                </tr>
              </thead>
              <tbody>
                {!data || data.compras.length === 0 ? (
                  <tr>
                    <td colSpan={9}>No hay compras registradas todavía. Pulsa "+ Registrar compra" para ingresar la primera.</td>
                  </tr>
                ) : (
                  data.compras.map((c, idx) => (
                    <tr key={c.id}>
                      <td className="muted">{idx + 1}</td>
                      <td className="code-mono">{c.codigo}</td>
                      <td>{fmtDate(c.fecha)}</td>
                      <td><strong>{c.proveedor_nombre}</strong></td>
                      <td className="code-mono">{c.numero_factura}</td>
                      <td><span className="badge-pill badge-info">{c.ubicacion_nombre}</span></td>
                      <td>{c.condicion_label}</td>
                      <td className="num"><strong>{money(c.total)}</strong></td>
                      <td className="num">
                        {Number(c.saldo_pendiente) > 0 ? (
                          <span className="badge-pill badge-warn">{money(c.saldo_pendiente)}</span>
                        ) : (
                          <span className="badge-pill badge-ok">Pagada</span>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "cxp" ? (
        <section className="panel">
          <h2>Facturas pendientes de pago a proveedores</h2>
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
                {!cxp || cxp.facturas.length === 0 ? (
                  <tr>
                    <td colSpan={8}>No hay cuentas por pagar pendientes.</td>
                  </tr>
                ) : (
                  cxp.facturas.map((c, idx) => (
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
                      <td className="num">{money(c.total)}</td>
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
                )}
              </tbody>
            </table>
          </div>
        </section>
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
                </tr>
              </thead>
              <tbody>
                {!data || data.proveedores.length === 0 ? (
                  <tr>
                    <td colSpan={7}>Sin proveedores registrados.</td>
                  </tr>
                ) : (
                  data.proveedores.map((p, idx) => (
                    <tr key={p.id}>
                      <td className="muted">{idx + 1}</td>
                      <td><strong>{p.nombre}</strong></td>
                      <td className="code-mono">{p.rtn || "—"}</td>
                      <td>
                        <div>{p.contacto || "—"}</div>
                        <div className="perm-help">{p.telefono || "—"}</div>
                      </td>
                      <td>{p.condicion_label} ({p.dias_credito} días)</td>
                      <td className="num">{money(p.total_comprado)}</td>
                      <td className="num"><strong>{money(p.saldo_cxp)}</strong></td>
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
              <form className="stack" onSubmit={onCreateCompra} noValidate>
                <div className="filter-grid">
                  <label>
                    Proveedor *
                    <select ref={provRef} value={provId} onChange={(e) => setProvId(e.target.value)}>
                      <option value="">Selecciona proveedor…</option>
                      {data.proveedores.map((p) => (
                        <option key={p.id} value={p.id}>{p.nombre}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Número de factura proveedor *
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
                      {data.ubicaciones.map((u) => (
                        <option key={u.id} value={u.id}>{u.nombre}</option>
                      ))}
                    </select>
                  </label>
                </div>

                <div style={{ padding: "0.75rem", background: "#f8fafc", borderRadius: 8, border: "1px solid var(--line)" }}>
                  <p style={{ fontWeight: 700, marginBottom: "0.5rem" }}>Agregar productos recibidos</p>
                  <div className="filter-grid">
                    <label>
                      Producto
                      <select
                        ref={prodRef}
                        value={selProd}
                        onChange={(e) => {
                          setSelProd(e.target.value)
                          const p = data.productos.find((x) => String(x.id) === e.target.value)
                          if (p && Number(p.costo_ultimo) > 0) setSelCosto(String(Number(p.costo_ultimo)))
                        }}
                      >
                        <option value="">Selecciona producto…</option>
                        {data.productos.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.codigo ? `[${p.codigo}] ` : ""}{p.nombre} (ISV {Number(p.tasa_impuesto)}%)
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Cantidad
                      <input
                        ref={cantRef}
                        type="number"
                        step="0.001"
                        min="0.001"
                        autoComplete="off"
                        value={selCant}
                        onChange={(e) => setSelCant(e.target.value)}
                        placeholder="0"
                      />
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
                          <th className="num">Cant.</th>
                          <th className="num">Costo</th>
                          <th className="num">ISV</th>
                          <th className="num">Total</th>
                          <th></th>
                        </tr>
                      </thead>
                      <tbody>
                        {lineas.map((l, idx) => {
                          const base = Number(l.cantidad) * Number(l.costo_unitario)
                          const imp = base * (l.tasa / 100)
                          return (
                            <tr key={idx}>
                              <td className="muted">{idx + 1}</td>
                              <td>{l.nombre} {l.lote ? `(${l.lote})` : ""}</td>
                              <td className="num">{l.cantidad}</td>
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
                    </table>
                  </div>
                ) : null}

                <label>
                  Observaciones
                  <input value={notaCompra} onChange={(e) => setNotaCompra(e.target.value)} placeholder="Notas de recepción" />
                </label>
                {compraError ? (
                  <p className="notice" role="alert" style={{ margin: 0 }}>
                    {compraError}
                  </p>
                ) : (!provId || !numFactura.trim() || (lineas.length === 0 && !lineaListaParaAgregar)) ? (
                  <p
                    className="perm-help"
                    style={{
                      margin: 0,
                      padding: "0.55rem 0.75rem",
                      borderRadius: 8,
                      background: "#fffbeb",
                      border: "1px solid #f59e0b",
                      color: "#92400e",
                      fontWeight: 600,
                    }}
                  >
                    {!provId
                      ? "Falta seleccionar el Proveedor."
                      : !numFactura.trim()
                        ? "Falta ingresar el Número de factura del proveedor."
                        : "Debes pulsar '+ Agregar línea' para añadir al menos un producto."}
                  </p>
                ) : null}
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowCompraModal(false)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Confirmar compra y recibir en inventario"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal bloqueante: Nuevo proveedor */}
      {showProvModal ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 620 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Catálogo maestro</p>
                <h2>Nuevo proveedor</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowProvModal(false)}>Cancelar</button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onCreateProveedor}>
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
                    <input type="number" min="0" value={pDias} onChange={(e) => setPDias(e.target.value)} />
                  </label>
                </div>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowProvModal(false)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Guardar proveedor"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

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
              <form className="stack" onSubmit={onSaveAbono}>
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
                    <option value="transferencia">Transferencia bancaria</option>
                    <option value="efectivo">Efectivo</option>
                    <option value="cheque">Cheque</option>
                  </select>
                </label>
                <label>
                  Referencia / Comprobante
                  <input value={abonoRef} onChange={(e) => setAbonoRef(e.target.value)} placeholder="# Transferencia o cheque" />
                </label>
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
    </div>
  )
}
