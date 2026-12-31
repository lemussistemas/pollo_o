import { useCallback, useEffect, useMemo, useState } from "react"

import { ApiError, fetchEstadoCuentaCliente } from "../api.ts"
import { nombreBanco, nombreTipoPago } from "../constants/bancos.ts"
import { getLocalDateISO } from "../date.ts"
import type { EstadoCuentaClienteResponse, MovimientoEstadoCuenta } from "../types.ts"
import { Modal } from "./Modal.tsx"

type Props = {
  open: boolean
  clienteId: number | null
  clienteNombreFallback?: string
  onClose: () => void
}

function money(val: string | number | null | undefined) {
  const n = Number(val ?? 0)
  if (!Number.isFinite(n)) return "L 0.00"
  return n.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function csvCell(val: string | number | null | undefined): string {
  const raw = String(val ?? "")
  if (/[",\n\r;]/.test(raw)) {
    return `"${raw.replaceAll('"', '""')}"`
  }
  return raw
}

function tipoBadgeClass(tipo: string): string {
  if (tipo === "FAC") return "badge-pill badge-info"
  if (tipo === "NC") return "badge-pill badge-warn"
  return "badge-pill badge-ok"
}

function formatMovimientoMeta(m: MovimientoEstadoCuenta): string {
  const parts: string[] = []
  if (m.tipo !== "FAC" && m.tipo !== "NC" && m.medio_pago) {
    parts.push(`Medio: ${nombreTipoPago(m.medio_pago)}`)
  }
  if (m.cuenta_bancaria_nombre) {
    parts.push(`Cuenta: ${m.cuenta_bancaria_nombre}`)
  } else if (m.banco) {
    parts.push(`Banco: ${nombreBanco(m.banco)}`)
  }
  if (m.numero_cheque) {
    parts.push(`Cheque #${m.numero_cheque}`)
  }
  if (m.banco_emisor_cheque) {
    parts.push(`Emisor: ${m.banco_emisor_cheque}`)
  }
  if (m.referencia) {
    parts.push(`Ref: ${m.referencia}`)
  }
  if (m.tipo === "FAC" && m.fecha_vencimiento) {
    parts.push(`Vence: ${fmtDate(m.fecha_vencimiento)}`)
  }
  return parts.join(" · ")
}

function normalizePhoneHonduras(phone: string | null | undefined): string {
  const digits = (phone || "").replace(/\D/g, "")
  if (!digits) return ""
  if (digits.length === 8) return `504${digits}`
  if (digits.length >= 10) return digits
  return ""
}

export function EstadoCuentaClienteModal({ open, clienteId, clienteNombreFallback, onClose }: Props) {
  const [data, setData] = useState<EstadoCuentaClienteResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const [feedback, setFeedback] = useState("")

  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [soloPendientes, setSoloPendientes] = useState(false)
  const [soloVencidas, setSoloVencidas] = useState(false)

  useEffect(() => {
    if (!open) return
    setFeedback("")
    setError("")
  }, [open, clienteId])

  const load = useCallback(async () => {
    if (!open || !clienteId) return
    setLoading(true)
    setError("")
    try {
      const res = await fetchEstadoCuentaCliente(clienteId, {
        desde: desde || undefined,
        hasta: hasta || undefined,
        solo_pendientes: soloPendientes,
        vencidas: soloVencidas,
      })
      setData(res)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cargar el estado de cuenta.")
    } finally {
      setLoading(false)
    }
  }, [open, clienteId, desde, hasta, soloPendientes, soloVencidas])

  useEffect(() => {
    void load()
  }, [load])

  const facturasPendientesResumen = useMemo(() => {
    if (!data) return []
    return data.movimientos.filter(
      (m) => m.tipo === "FAC" && (m.estado_factura === "pendiente" || m.estado_factura === "vencida"),
    )
  }, [data])

  function applyQuickRange(daysBack: number | null) {
    const today = getLocalDateISO()
    if (daysBack === null) {
      setDesde("")
      setHasta("")
      return
    }
    const start = new Date()
    start.setDate(start.getDate() - daysBack)
    setDesde(getLocalDateISO(start))
    setHasta(today)
  }

  function buildWhatsappSummary(): string {
    if (!data) return ""
    const lines: string[] = [
      `*DEPÓSITO OLANCHITO · POLLO REY*`,
      `*Estado de Cuenta — ${data.cliente.nombre}* (${data.cliente.codigo})`,
      `Fecha: ${fmtDate(getLocalDateISO())}`,
      `Saldo actual: *${money(data.saldo_actual)}*`,
    ]
    if (Number(data.monto_vencido) > 0) {
      lines.push(`Monto vencido: *${money(data.monto_vencido)}*`)
    }
    if (facturasPendientesResumen.length > 0) {
      lines.push("")
      lines.push("Facturas pendientes / vencidas:")
      for (const f of facturasPendientesResumen.slice(0, 10)) {
        const estadoTag = f.vencida ? " [VENCIDA]" : ""
        const venceTag = f.fecha_vencimiento ? ` · Vence ${fmtDate(f.fecha_vencimiento)}` : ""
        lines.push(`• ${f.documento} (${fmtDate(f.fecha)})${venceTag}: ${money(f.cargo)}${estadoTag}`)
      }
      if (facturasPendientesResumen.length > 10) {
        lines.push(`… y ${facturasPendientesResumen.length - 10} factura(s) más.`)
      }
    } else {
      lines.push(`Facturas en período: ${data.total_facturas} · Recibos: ${data.total_recibos}`)
    }
    lines.push("")
    lines.push("Gracias por su preferencia.")
    return lines.join("\n")
  }

  async function onWhatsapp() {
    if (!data) return
    setFeedback("")
    const msg = buildWhatsappSummary()
    const phone = normalizePhoneHonduras(data.cliente.telefono)
    if (phone) {
      const url = `https://wa.me/${phone}?text=${encodeURIComponent(msg)}`
      window.open(url, "_blank", "noopener,noreferrer")
      return
    }
    try {
      await navigator.clipboard.writeText(msg)
      setFeedback("El cliente no tiene teléfono válido. Resumen copiado al portapapeles para enviarlo manualmente.")
    } catch {
      setFeedback("El cliente no tiene teléfono registrado y no se pudo copiar automáticamente.")
    }
  }

  function onExportCsv() {
    if (!data) return
    const rows: (string | number)[][] = [
      ["DEPÓSITO OLANCHITO · POLLO REY - ESTADO DE CUENTA"],
      ["Cliente", `${data.cliente.codigo} - ${data.cliente.nombre}`, "RTN", data.cliente.rtn || "—"],
      [
        "Saldo actual",
        data.saldo_actual,
        "Monto vencido",
        data.monto_vencido,
        "Facturas",
        data.total_facturas,
        "Recibos",
        data.total_recibos,
      ],
      ["Filtro desde", desde || "Inicio", "Filtro hasta", hasta || getLocalDateISO()],
      [],
      [
        "Fecha",
        "Tipo",
        "Docto / Recibo",
        "Descripción",
        "Medio de pago",
        "Cuenta bancaria / Banco",
        "N° Cheque",
        "Banco emisor cheque",
        "Referencia",
        "Cargo",
        "Abono",
        "Saldo",
      ],
    ]

    if (desde && Number(data.saldo_anterior) !== 0) {
      rows.push([
        desde,
        "SALDO",
        "—",
        "Saldo anterior al período",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        data.saldo_anterior,
      ])
    }

    for (const m of data.movimientos) {
      rows.push([
        m.fecha,
        m.tipo,
        m.documento,
        m.descripcion,
        m.medio_pago ? nombreTipoPago(m.medio_pago) : "",
        m.cuenta_bancaria_nombre || (m.banco ? nombreBanco(m.banco) : ""),
        m.numero_cheque || "",
        m.banco_emisor_cheque || "",
        m.referencia || "",
        m.cargo,
        m.abono,
        m.saldo_acumulado,
      ])
    }

    rows.push([])
    rows.push([
      "TOTALES",
      "",
      "",
      `${data.total_facturas} facturas · ${data.total_recibos} recibos`,
      "",
      "",
      "",
      "",
      "",
      data.total_cargos,
      data.total_abonos,
      data.saldo_actual,
    ])

    const csvContent = "\uFEFF" + rows.map((r) => r.map(csvCell).join(",")).join("\r\n")
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" })
    const url = URL.createObjectURL(blob)
    const link = document.createElement("a")
    link.href = url
    link.download = `estado-cuenta-${data.cliente.codigo || data.cliente.id}-${getLocalDateISO()}.csv`
    link.click()
    URL.revokeObjectURL(url)
  }

  function onPrint() {
    document.body.classList.add("printing-statement")
    const cleanup = () => {
      document.body.classList.remove("printing-statement")
      window.removeEventListener("afterprint", cleanup)
    }
    window.addEventListener("afterprint", cleanup)
    window.print()
  }

  const titleName = data?.cliente.nombre || clienteNombreFallback || "Cliente"

  return (
    <Modal open={open} onClose={onClose} title={`Estado de cuenta · ${titleName}`} maxWidthClass="max-w-4xl">
      <div id="estado-cuenta-printable" className="stack">
        {/* Encabezado imprimible */}
        <div className="statement-print-head" style={{ display: "none" }}>
          <div style={{ fontWeight: 800, fontSize: "1.1rem", color: "#10284a" }}>
            DEPÓSITO OLANCHITO · POLLO REY
          </div>
          <div style={{ fontSize: "0.95rem", fontWeight: 700 }}>Estado de Cuenta de Cliente (Kárdex CxC)</div>
          <div style={{ fontSize: "0.82rem", color: "#475569" }}>
            Emitido: {fmtDate(getLocalDateISO())}
            {desde || hasta ? ` · Período: ${desde ? fmtDate(desde) : "Inicio"} al ${hasta ? fmtDate(hasta) : "Hoy"}` : ""}
          </div>
        </div>

        {/* Acciones rápidas */}
        <div
          className="no-print"
          style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}
        >
          <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className={!soloPendientes ? "button button-sm" : "button button-quiet button-sm"}
              onClick={() => setSoloPendientes(false)}
            >
              Todo el historial
            </button>
            <button
              type="button"
              className={soloPendientes ? "button button-sm" : "button button-quiet button-sm"}
              onClick={() => setSoloPendientes(true)}
            >
              Solo pendientes
            </button>
            <label className="checkbox-inline" style={{ marginLeft: "0.35rem", fontSize: "0.88rem" }}>
              <input
                type="checkbox"
                checked={soloVencidas}
                onChange={(e) => setSoloVencidas(e.target.checked)}
              />
              Solo vencidas
            </label>
          </div>

          <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className="button button-quiet button-sm"
              disabled={!data}
              onClick={() => void onWhatsapp()}
            >
              WhatsApp
            </button>
            <button
              type="button"
              className="button button-quiet button-sm"
              disabled={!data}
              onClick={onExportCsv}
            >
              Exportar CSV
            </button>
            <button type="button" className="button button-sm" disabled={!data} onClick={onPrint}>
              Imprimir / PDF
            </button>
          </div>
        </div>

        {/* Filtros de fecha */}
        <div className="no-print filter-grid" style={{ alignItems: "end" }}>
          <label>
            Desde
            <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} />
          </label>
          <label>
            Hasta
            <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} />
          </label>
          <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", paddingBottom: "0.2rem" }}>
            <button type="button" className="button button-quiet button-sm" onClick={() => applyQuickRange(0)}>
              Hoy
            </button>
            <button type="button" className="button button-quiet button-sm" onClick={() => applyQuickRange(30)}>
              30 días
            </button>
            {(desde || hasta) ? (
              <button type="button" className="button button-quiet button-sm" onClick={() => applyQuickRange(null)}>
                Limpiar
              </button>
            ) : null}
          </div>
        </div>

        {error ? (
          <p className="notice" role="alert">
            {error}
          </p>
        ) : null}
        {feedback ? <p className="success-banner">{feedback}</p> : null}

        {loading && !data ? <p className="muted">Cargando estado de cuenta…</p> : null}

        {data ? (
          <>
            {/* Cabecera del cliente y KPIs */}
            <section
              style={{
                border: "1px solid var(--line, #d5e0ef)",
                borderRadius: 10,
                padding: "0.85rem 1rem",
                background: "#f8fafc",
              }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "flex-start",
                  gap: "0.75rem",
                  flexWrap: "wrap",
                  marginBottom: "0.65rem",
                }}
              >
                <div>
                  <div style={{ fontSize: "0.82rem", color: "#475569" }}>
                    Código: <strong className="code-mono">{data.cliente.codigo}</strong>
                    {data.cliente.rtn ? ` · RTN: ${data.cliente.rtn}` : ""}
                    {data.cliente.telefono ? ` · Tel: ${data.cliente.telefono}` : " · Sin teléfono"}
                  </div>
                  <div style={{ fontSize: "1.1rem", fontWeight: 800, color: "#10284a" }}>
                    {data.cliente.nombre}
                  </div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div style={{ fontSize: "0.8rem", color: "#475569" }}>Condición de crédito</div>
                  {data.cliente.credito_habilitado ? (
                    <span className="badge-pill badge-ok">
                      Límite {money(data.cliente.limite_credito)} · {data.cliente.dias_credito} días
                    </span>
                  ) : (
                    <span className="badge-pill badge-muted">Contado</span>
                  )}
                </div>
              </div>

              <div className="kpi-strip" style={{ margin: 0 }}>
                <div className="kpi-box kpi-gold">
                  <p className="kpi-label">Saldo actual</p>
                  <p className="kpi-value">{money(data.saldo_actual)}</p>
                </div>
                <div className="kpi-box kpi-red">
                  <p className="kpi-label">Monto vencido</p>
                  <p className="kpi-value">{money(data.monto_vencido)}</p>
                </div>
                <div className="kpi-box">
                  <p className="kpi-label">Facturas / Recibos</p>
                  <p className="kpi-value">
                    {data.total_facturas} / {data.total_recibos}
                  </p>
                </div>
                <div className="kpi-box">
                  <p className="kpi-label">Cargos / Abonos</p>
                  <p className="kpi-value" style={{ fontSize: "1rem" }}>
                    {money(data.total_cargos)} / {money(data.total_abonos)}
                  </p>
                </div>
              </div>
            </section>

            {/* Tabla kárdex */}
            <div className="table-scroll" style={{ maxHeight: "52vh" }}>
              <table className="table-compact">
                <thead>
                  <tr>
                    <th>Fecha</th>
                    <th>Tipo</th>
                    <th>Docto / Recibo</th>
                    <th>Descripción</th>
                    <th className="num">Cargo</th>
                    <th className="num">Abono</th>
                    <th className="num">Saldo</th>
                  </tr>
                </thead>
                <tbody>
                  {desde && Number(data.saldo_anterior) !== 0 ? (
                    <tr>
                      <td>{fmtDate(desde)}</td>
                      <td>
                        <span className="badge-pill badge-muted">SALDO</span>
                      </td>
                      <td className="code-mono">—</td>
                      <td className="muted">Saldo anterior al rango seleccionado</td>
                      <td className="num">—</td>
                      <td className="num">—</td>
                      <td className="num">
                        <strong>{money(data.saldo_anterior)}</strong>
                      </td>
                    </tr>
                  ) : null}

                  {data.movimientos.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="muted">
                        No hay movimientos para los filtros seleccionados.
                      </td>
                    </tr>
                  ) : (
                    data.movimientos.map((m, idx) => {
                      const meta = formatMovimientoMeta(m)
                      return (
                        <tr key={`${m.tipo}-${m.factura_id}-${m.documento}-${idx}`}>
                          <td style={{ whiteSpace: "nowrap" }}>{fmtDate(m.fecha)}</td>
                          <td>
                            <span className={tipoBadgeClass(m.tipo)}>{m.tipo}</span>
                          </td>
                          <td className="code-mono" style={{ whiteSpace: "nowrap" }}>
                            {m.documento}
                            {m.tipo === "FAC" && m.vencida ? (
                              <div>
                                <span className="badge-pill badge-danger">Vencida</span>
                              </div>
                            ) : null}
                          </td>
                          <td>
                            <div>{m.descripcion}</div>
                            {meta ? <div className="perm-help">{meta}</div> : null}
                          </td>
                          <td className="num">{Number(m.cargo) > 0 ? money(m.cargo) : "—"}</td>
                          <td className="num" style={{ color: Number(m.abono) > 0 ? "#15803d" : undefined }}>
                            {Number(m.abono) > 0 ? money(m.abono) : "—"}
                          </td>
                          <td className="num">
                            <strong>{money(m.saldo_acumulado)}</strong>
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </>
        ) : null}
      </div>
    </Modal>
  )
}
