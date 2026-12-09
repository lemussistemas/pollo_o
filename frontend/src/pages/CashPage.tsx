import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"

type TurnoCaja = {
  id: number
  punto_id: number
  punto_nombre: string
  estado: "abierta" | "cerrada"
  estado_label: string
  usuario_apertura: string
  fecha_apertura: string
  monto_inicial: string
  ingresos_efectivo: string
  egresos_efectivo: string
  efectivo_esperado: string
  efectivo_contado: string | null
  transferencias_verificadas: string
  diferencia_efectivo: string
  usuario_cierre: string
  fecha_cierre: string | null
  notas_cierre: string
}

type CajaPayload = {
  puntos: { id: number; code: string; name: string }[]
  turnos: TurnoCaja[]
}

type CuentaCxC = {
  factura_id: number
  codigo: string
  numero_fiscal: string
  fecha: string
  fecha_vencimiento: string | null
  vencida: boolean
  dias_mora: number
  punto_nombre: string
  cliente_nombre: string
  cliente_telefono: string
  total: string
  pagado: string
  saldo: string
}

type CxCPayload = {
  total_cartera: string
  total_vencido: string
  cuentas: CuentaCxC[]
}

function money(val: string | number | null | undefined) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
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

export function CashPage() {
  const [tab, setTab] = useState<"caja" | "cxc">("caja")
  const [caja, setCaja] = useState<CajaPayload | null>(null)
  const [cxc, setCxc] = useState<CxCPayload | null>(null)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // Modal abrir caja
  const [showOpenModal, setShowOpenModal] = useState(false)
  const [puntoId, setPuntoId] = useState("")
  const [montoInicial, setMontoInicial] = useState("0.00")

  // Modal cerrar caja / arqueo
  const [closeTarget, setCloseTarget] = useState<TurnoCaja | null>(null)
  const [efectivoContado, setEfectivoContado] = useState("")
  const [notasCierre, setNotasCierre] = useState("")

  // Modal abono CxC
  const [abonoTarget, setAbonoTarget] = useState<CuentaCxC | null>(null)
  const [abonoMonto, setAbonoMonto] = useState("")
  const [abonoForma, setAbonoForma] = useState("efectivo")
  const [abonoRef, setAbonoRef] = useState("")

  const loadAll = useCallback(async () => {
    const [cRes, cxcRes] = await Promise.all([
      api<CajaPayload>("/api/caja/turnos/"),
      api<CxCPayload>("/api/cxc/"),
    ])
    setCaja(cRes)
    setCxc(cxcRes)
    if (!puntoId && cRes.puntos.length > 0) {
      setPuntoId(String(cRes.puntos[0].id))
    }
  }, [puntoId])

  useEffect(() => {
    void loadAll().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar Caja y Cuentas por Cobrar."),
    )
  }, [loadAll])

  async function onOpenCaja(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/caja/turnos/", {
        method: "POST",
        body: JSON.stringify({ punto_id: Number(puntoId), monto_inicial: montoInicial }),
      })
      setSuccess("Turno de caja abierto correctamente.")
      setShowOpenModal(false)
      setMontoInicial("0.00")
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo abrir la caja.")
    } finally {
      setSaving(false)
    }
  }

  async function onCloseCaja(e: FormEvent) {
    e.preventDefault()
    if (!closeTarget) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/caja/turnos/${closeTarget.id}/cerrar/`, {
        method: "POST",
        body: JSON.stringify({ efectivo_contado: efectivoContado, notas_cierre: notasCierre }),
      })
      setSuccess(`Arqueo y cierre de caja completado para ${closeTarget.punto_nombre}.`)
      setCloseTarget(null)
      setEfectivoContado("")
      setNotasCierre("")
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cerrar la caja.")
    } finally {
      setSaving(false)
    }
  }

  async function onAbonoCxC(e: FormEvent) {
    e.preventDefault()
    if (!abonoTarget) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/facturacion/facturas/${abonoTarget.factura_id}/abonos/`, {
        method: "POST",
        body: JSON.stringify({
          forma: abonoForma,
          monto: abonoMonto,
          referencia: abonoRef,
        }),
      })
      setSuccess(`Abono registrado a factura ${abonoTarget.codigo} (${abonoTarget.cliente_nombre}).`)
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

  const cajasAbiertas = (caja?.turnos ?? []).filter((t) => t.estado === "abierta")

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Tesorería y cartera · Fase 1</p>
          <h1>Caja Operativa y Cuentas por Cobrar</h1>
          <p className="lede">
            Controla la apertura y cierre de caja por punto de venta separando efectivo físico y transferencias bancarias, y gestiona el cobro a clientes.
          </p>
        </div>
        <button type="button" className="button" onClick={() => setShowOpenModal(true)}>
          + Abrir turno de caja
        </button>
      </header>

      {error ? <p className="notice" role="alert">{error}</p> : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <section className="kpi-strip" style={{ marginBottom: "1rem" }}>
        <div className="kpi-box">
          <p className="kpi-label">Cajas abiertas ahora</p>
          <p className="kpi-value">{cajasAbiertas.length}</p>
        </div>
        <div className="kpi-box kpi-gold">
          <p className="kpi-label">Total por cobrar (CxC)</p>
          <p className="kpi-value">{money(cxc?.total_cartera ?? 0)}</p>
        </div>
        <div className="kpi-box kpi-red">
          <p className="kpi-label">Cartera vencida</p>
          <p className="kpi-value">{money(cxc?.total_vencido ?? 0)}</p>
        </div>
      </section>

      <div className="tabs-bar" style={{ marginBottom: "1rem" }}>
        <button type="button" className={tab === "caja" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("caja")}>
          Caja y Arqueos ({caja?.turnos.length ?? 0})
        </button>
        <button type="button" className={tab === "cxc" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("cxc")}>
          Cuentas por Cobrar ({cxc?.cuentas.length ?? 0})
        </button>
      </div>

      {tab === "caja" ? (
        <section className="panel">
          <h2>Turnos de caja</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Punto de venta</th>
                  <th>Apertura</th>
                  <th className="num">Fondo inicial</th>
                  <th className="num">Efectivo esperado</th>
                  <th className="num">Transferencias</th>
                  <th className="num">Diferencia</th>
                  <th>Estado</th>
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {!caja || caja.turnos.length === 0 ? (
                  <tr>
                    <td colSpan={9}>No hay turnos de caja registrados. Pulsa "+ Abrir turno de caja" para iniciar.</td>
                  </tr>
                ) : (
                  caja.turnos.map((t, idx) => (
                    <tr key={t.id}>
                      <td className="muted">{idx + 1}</td>
                      <td><strong>{t.punto_nombre}</strong></td>
                      <td>
                        <div>{fmtDateTime(t.fecha_apertura)}</div>
                        <div className="perm-help">{t.usuario_apertura}</div>
                      </td>
                      <td className="num">{money(t.monto_inicial)}</td>
                      <td className="num"><strong>{money(t.efectivo_esperado)}</strong></td>
                      <td className="num"><span className="badge-pill badge-info">{money(t.transferencias_verificadas)}</span></td>
                      <td className="num">
                        {t.estado === "cerrada" ? (
                          <strong style={{ color: Number(t.diferencia_efectivo) < 0 ? "#b91c1c" : "#15803d" }}>
                            {money(t.diferencia_efectivo)}
                          </strong>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        <span className={t.estado === "abierta" ? "badge-pill badge-ok" : "badge-pill badge-muted"}>
                          {t.estado_label}
                        </span>
                      </td>
                      <td>
                        {t.estado === "abierta" ? (
                          <button
                            type="button"
                            className="button"
                            onClick={() => {
                              setCloseTarget(t)
                              setEfectivoContado(t.efectivo_esperado)
                            }}
                          >
                            Cerrar y arquear
                          </button>
                        ) : (
                          <span className="perm-help">{fmtDateTime(t.fecha_cierre)}</span>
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

      {tab === "cxc" ? (
        <section className="panel">
          <h2>Cartera de Cuentas por Cobrar (Clientes)</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Cliente</th>
                  <th>Factura</th>
                  <th>Fecha / Vencimiento</th>
                  <th className="num">Total</th>
                  <th className="num">Pagado</th>
                  <th className="num">Saldo pendiente</th>
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {!cxc || cxc.cuentas.length === 0 ? (
                  <tr>
                    <td colSpan={8}>No hay facturas al crédito pendientes de cobro.</td>
                  </tr>
                ) : (
                  cxc.cuentas.map((c, idx) => (
                    <tr key={c.factura_id}>
                      <td className="muted">{idx + 1}</td>
                      <td>
                        <strong>{c.cliente_nombre}</strong>
                        <div className="perm-help">{c.cliente_telefono || "Sin teléfono"} · {c.punto_nombre}</div>
                      </td>
                      <td className="code-mono">{c.numero_fiscal}</td>
                      <td>
                        <div>{fmtDate(c.fecha)}</div>
                        <div className="perm-help">
                          Vence: {fmtDate(c.fecha_vencimiento)}{" "}
                          {c.vencida ? <span className="badge-pill badge-danger">Mora {c.dias_mora}d</span> : null}
                        </div>
                      </td>
                      <td className="num">{money(c.total)}</td>
                      <td className="num">{money(c.pagado)}</td>
                      <td className="num"><strong>{money(c.saldo)}</strong></td>
                      <td>
                        <button
                          type="button"
                          className="button"
                          onClick={() => {
                            setAbonoTarget(c)
                            setAbonoMonto(c.saldo)
                          }}
                        >
                          Cobrar abono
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

      {/* Modal bloqueante: Abrir turno de caja */}
      {showOpenModal && caja ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 480 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Caja operativa</p>
                <h2>Abrir turno de caja</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowOpenModal(false)}>Cancelar</button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onOpenCaja}>
                <label>
                  Punto de venta *
                  <select value={puntoId} onChange={(e) => setPuntoId(e.target.value)} required>
                    {caja.puntos.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Fondo inicial en efectivo (L) *
                  <input type="number" step="0.01" min="0" value={montoInicial} onChange={(e) => setMontoInicial(e.target.value)} required />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowOpenModal(false)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Abriendo…" : "Abrir caja"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal bloqueante: Cierre y arqueo de caja */}
      {closeTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 540 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Arqueo y cierre de turno</p>
                <h2>Cerrar caja · {closeTarget.punto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setCloseTarget(null)}>Cancelar</button>
            </div>
            <div className="modal-body-blocking">
              <div className="kpi-strip" style={{ marginBottom: "0.75rem" }}>
                <div className="kpi-box">
                  <p className="kpi-label">Efectivo esperado</p>
                  <p className="kpi-value">{money(closeTarget.efectivo_esperado)}</p>
                </div>
                <div className="kpi-box kpi-gold">
                  <p className="kpi-label">Transferencias bancarias</p>
                  <p className="kpi-value">{money(closeTarget.transferencias_verificadas)}</p>
                </div>
              </div>
              <form className="stack" onSubmit={onCloseCaja}>
                <label>
                  Efectivo físico contado en caja (L) *
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={efectivoContado}
                    onChange={(e) => setEfectivoContado(e.target.value)}
                    required
                  />
                </label>
                <p className="perm-help">
                  Diferencia estimada:{" "}
                  <strong>{money((Number(efectivoContado) || 0) - Number(closeTarget.efectivo_esperado))}</strong>
                </p>
                <label>
                  Observaciones de cierre
                  <input value={notasCierre} onChange={(e) => setNotasCierre(e.target.value)} placeholder="Detalle de billetes o diferencias" />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setCloseTarget(null)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Cerrando…" : "Confirmar cierre de caja"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal bloqueante: Cobrar abono CxC */}
      {abonoTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 500 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Cuentas por cobrar</p>
                <h2>Cobrar abono · {abonoTarget.cliente_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setAbonoTarget(null)}>Cancelar</button>
            </div>
            <div className="modal-body-blocking">
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Factura <strong>{abonoTarget.numero_fiscal}</strong> · Saldo pendiente: <strong>{money(abonoTarget.saldo)}</strong>
              </p>
              <form className="stack" onSubmit={onAbonoCxC}>
                <label>
                  Monto recibido (L) *
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    max={Number(abonoTarget.saldo)}
                    value={abonoMonto}
                    onChange={(e) => setAbonoMonto(e.target.value)}
                    required
                  />
                </label>
                <label>
                  Forma de cobro
                  <select value={abonoForma} onChange={(e) => setAbonoForma(e.target.value)}>
                    <option value="efectivo">Efectivo</option>
                    <option value="transferencia">Transferencia bancaria</option>
                  </select>
                </label>
                <label>
                  Referencia (opcional)
                  <input value={abonoRef} onChange={(e) => setAbonoRef(e.target.value)} placeholder="# Comprobante" />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setAbonoTarget(null)}>Cancelar</button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Registrando…" : "Registrar abono"}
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
