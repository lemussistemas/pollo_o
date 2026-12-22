import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { downloadExcel, downloadPdf, type Hoja } from "../export.ts"
import { ExportBar } from "./ExportBar.tsx"
import { Modal } from "./Modal.tsx"

export type FinanzasMode =
  | "diario"
  | "mayor"
  | "balanza"
  | "resultados"
  | "balance"
  | "ventas_sar"
  | "compras_sar"

type CuentaSimple = {
  id: number
  codigo: string
  nombre: string
  naturaleza_label: string
}

type PartidaLinea = {
  id: number
  cuenta_id: number
  cuenta_codigo: string
  cuenta_nombre: string
  descripcion: string
  debe: string
  haber: string
}

type Partida = {
  id: number
  numero: string
  fecha: string
  tipo: string
  tipo_label: string
  estado: string
  estado_label: string
  concepto: string
  referencia: string
  origen_modulo: string
  origen_evento: string
  total_debe: string
  total_haber: string
  creado_por: string
  lineas: PartidaLinea[]
}

const moneyFmt = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function lempiras(val: string | number) {
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return moneyFmt.format(n)
}

function fmtFecha(val: string | null | undefined) {
  if (!val) return ""
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

export function ContabilidadFinancieraPanel({
  mode,
  razonSocial = "Depósito Olanchito",
}: {
  mode: FinanzasMode
  razonSocial?: string
}) {
  const hoy = getLocalDateISO()
  const inicioMes = `${hoy.slice(0, 8)}01`

  const [desde, setDesde] = useState(inicioMes)
  const [hasta, setHasta] = useState(hoy)
  const [fechaCorte, setFechaCorte] = useState(hoy)
  const [q, setQ] = useState("")
  const [tipoPartida, setTipoPartida] = useState("")
  const [cuentaId, setCuentaId] = useState("")
  const [tipoDocSar, setTipoDocSar] = useState<"fiscal" | "interno">("fiscal")

  const [cuentasMov, setCuentasMov] = useState<CuentaSimple[]>([])
  const [diario, setDiario] = useState<{ total_debe: string; total_haber: string; partidas: Partida[] } | null>(null)
  const [mayor, setMayor] = useState<{
    cuentas: CuentaSimple[]
    cuenta: CuentaSimple | null
    saldo_inicial: string
    total_debe: string
    total_haber: string
    saldo_final: string
    movimientos: {
      id: number
      fecha: string
      partida_numero: string
      concepto: string
      referencia: string
      descripcion: string
      debe: string
      haber: string
      saldo: string
    }[]
  } | null>(null)
  const [balanza, setBalanza] = useState<{
    filas: {
      cuenta_id: number
      codigo: string
      nombre: string
      saldo_inicial_deudor: string
      saldo_inicial_acreedor: string
      mov_debe: string
      mov_haber: string
      saldo_final_deudor: string
      saldo_final_acreedor: string
    }[]
    totales: {
      saldo_inicial_deudor: string
      saldo_inicial_acreedor: string
      mov_debe: string
      mov_haber: string
      saldo_final_deudor: string
      saldo_final_acreedor: string
      cuadra_movimientos: boolean
      cuadra_saldos: boolean
    }
  } | null>(null)
  const [resultados, setResultados] = useState<{
    ingresos: { codigo: string; nombre: string; monto: string }[]
    costos: { codigo: string; nombre: string; monto: string }[]
    gastos: { codigo: string; nombre: string; monto: string }[]
    total_ingresos: string
    total_costos: string
    utilidad_bruta: string
    total_gastos: string
    utilidad_neta: string
  } | null>(null)
  const [balance, setBalance] = useState<{
    fecha_corte: string
    activos: { codigo: string; nombre: string; monto: string }[]
    pasivos: { codigo: string; nombre: string; monto: string }[]
    patrimonio: { codigo: string; nombre: string; monto: string }[]
    total_activos: string
    total_pasivos: string
    total_patrimonio: string
    total_pasivo_patrimonio: string
    cuadra: boolean
  } | null>(null)
  const [ventasSar, setVentasSar] = useState<{
    tipo_doc: string
    documentos: {
      id: number
      codigo: string
      fecha: string
      correlativo_cai: string
      cai: string
      cliente: string
      rtn: string
      condicion: string
      estado: string
      exenta: string
      gravada_15: string
      isv_15: string
      gravada_18: string
      isv_18: string
      total: string
    }[]
    totales: {
      exenta: string
      gravada_15: string
      isv_15: string
      gravada_18: string
      isv_18: string
      total: string
    }
  } | null>(null)
  const [comprasSar, setComprasSar] = useState<{
    compras: {
      id: number
      codigo: string
      fecha: string
      numero_factura: string
      proveedor: string
      rtn: string
      condicion: string
      exenta: string
      gravada_15: string
      gravada_18: string
      isv_credito: string
      tipo_retencion?: string
      porcentaje_retencion?: string
      monto_retencion?: string
      numero_comprobante_retencion?: string
      neto_pagar?: string
      total: string
    }[]
    totales: {
      exenta: string
      gravada_15: string
      gravada_18: string
      isv_credito: string
      monto_retencion?: string
      neto_pagar?: string
      total: string
    }
  } | null>(null)

  // Modal Partida Manual
  const [modalOpen, setModalOpen] = useState(false)
  const [mFecha, setMFecha] = useState(hoy)
  const [mTipo, setMTipo] = useState("manual")
  const [mConcepto, setMConcepto] = useState("")
  const [mReferencia, setMReferencia] = useState("")
  const [mLineas, setMLineas] = useState<{ cuenta_id: string; descripcion: string; debe: string; haber: string }[]>([
    { cuenta_id: "", descripcion: "", debe: "", haber: "" },
    { cuenta_id: "", descripcion: "", debe: "", haber: "" },
  ])

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [aviso, setAviso] = useState("")

  const cargar = useCallback(async () => {
    setError("")
    try {
      if (mode === "diario") {
        const params = new URLSearchParams()
        if (desde) params.set("desde", desde)
        if (hasta) params.set("hasta", hasta)
        if (tipoPartida) params.set("tipo", tipoPartida)
        if (q.trim()) params.set("q", q.trim())
        const [res, cat] = await Promise.all([
          api<{ total_debe: string; total_haber: string; partidas: Partida[] }>(
            `/api/contabilidad/libro-diario/?${params.toString()}`,
          ),
          api<{ cuentas: CuentaSimple[] }>("/api/contabilidad/catalogo/?solo_movimiento=1&solo_activas=1"),
        ])
        setDiario(res)
        setCuentasMov(cat.cuentas)
      } else if (mode === "mayor") {
        const params = new URLSearchParams()
        if (desde) params.set("desde", desde)
        if (hasta) params.set("hasta", hasta)
        if (cuentaId) params.set("cuenta_id", cuentaId)
        const res = await api<typeof mayor>(`/api/contabilidad/libro-mayor/?${params.toString()}`)
        setMayor(res)
        if (res && !cuentaId && res.cuenta) setCuentaId(String(res.cuenta.id))
      } else if (mode === "balanza") {
        const params = new URLSearchParams()
        if (desde) params.set("desde", desde)
        if (hasta) params.set("hasta", hasta)
        setBalanza(await api<typeof balanza>(`/api/contabilidad/balanza/?${params.toString()}`))
      } else if (mode === "resultados") {
        const params = new URLSearchParams()
        if (desde) params.set("desde", desde)
        if (hasta) params.set("hasta", hasta)
        setResultados(await api<typeof resultados>(`/api/contabilidad/estado-resultados/?${params.toString()}`))
      } else if (mode === "balance") {
        const params = new URLSearchParams()
        if (fechaCorte) params.set("fecha_corte", fechaCorte)
        setBalance(await api<typeof balance>(`/api/contabilidad/balance-general/?${params.toString()}`))
      } else if (mode === "ventas_sar") {
        const params = new URLSearchParams({ tipo_doc: tipoDocSar })
        if (desde) params.set("desde", desde)
        if (hasta) params.set("hasta", hasta)
        if (q.trim()) params.set("q", q.trim())
        setVentasSar(await api<typeof ventasSar>(`/api/contabilidad/libro-ventas-sar/?${params.toString()}`))
      } else if (mode === "compras_sar") {
        const params = new URLSearchParams()
        if (desde) params.set("desde", desde)
        if (hasta) params.set("hasta", hasta)
        if (q.trim()) params.set("q", q.trim())
        setComprasSar(await api<typeof comprasSar>(`/api/contabilidad/libro-compras-sar/?${params.toString()}`))
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cargar el reporte contable.")
    }
  }, [mode, desde, hasta, fechaCorte, q, tipoPartida, cuentaId, tipoDocSar])

  useEffect(() => {
    void cargar()
  }, [cargar])

  const sumaDebeManual = mLineas.reduce((acc, l) => acc + (Number(l.debe) || 0), 0)
  const sumaHaberManual = mLineas.reduce((acc, l) => acc + (Number(l.haber) || 0), 0)
  const cuadraManual = sumaDebeManual > 0 && Math.abs(sumaDebeManual - sumaHaberManual) < 0.005

  async function guardarPartidaManual(e: FormEvent) {
    e.preventDefault()
    if (!cuadraManual) {
      setError("La partida debe estar cuadrada (Debe == Haber y mayor que cero) antes de guardar.")
      return
    }
    setBusy(true)
    setError("")
    setAviso("")
    try {
      await api("/api/contabilidad/partidas/", {
        method: "POST",
        body: JSON.stringify({
          fecha: mFecha,
          tipo: mTipo,
          concepto: mConcepto.trim(),
          referencia: mReferencia.trim(),
          lineas: mLineas
            .filter((l) => l.cuenta_id && (Number(l.debe) > 0 || Number(l.haber) > 0))
            .map((l) => ({
              cuenta_id: Number(l.cuenta_id),
              descripcion: l.descripcion.trim(),
              debe: Number(l.debe || 0),
              haber: Number(l.haber || 0),
            })),
        }),
      })
      setModalOpen(false)
      setMConcepto("")
      setMReferencia("")
      setMLineas([
        { cuenta_id: "", descripcion: "", debe: "", haber: "" },
        { cuenta_id: "", descripcion: "", debe: "", haber: "" },
      ])
      setAviso("Partida manual contabilizada correctamente.")
      await cargar()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar la partida manual.")
    } finally {
      setBusy(false)
    }
  }

  function construirHojas(): { titulo: string; archivo: string; subtitulo: string; hojas: Hoja[] } {
    const rango = mode === "balance" ? `Corte al ${fmtFecha(fechaCorte)}` : `Del ${fmtFecha(desde)} al ${fmtFecha(hasta)}`
    const subtitulo = `${razonSocial} · ${rango}`

    if (mode === "diario" && diario) {
      const filas: (string | number | null)[][] = [["Fecha", "Partida", "Tipo", "Cuenta", "Descripción", "Debe", "Haber"]]
      for (const p of diario.partidas) {
        for (const l of p.lineas) {
          filas.push([
            fmtFecha(p.fecha),
            p.numero,
            p.tipo_label,
            `${l.cuenta_codigo} ${l.cuenta_nombre}`,
            l.descripcion || p.concepto,
            Number(l.debe),
            Number(l.haber),
          ])
        }
      }
      filas.push(["", "", "", "", "TOTALES", Number(diario.total_debe), Number(diario.total_haber)])
      return { titulo: "Libro Diario", archivo: "libro-diario", subtitulo, hojas: [{ nombre: "Libro Diario", columnasMonto: [5, 6], filas }] }
    }

    if (mode === "mayor" && mayor) {
      const filas: (string | number | null)[][] = [
        ["Fecha", "Partida", "Concepto", "Referencia", "Debe", "Haber", "Saldo"],
        ["", "", "Saldo Inicial", "", 0, 0, Number(mayor.saldo_inicial)],
        ...mayor.movimientos.map((m) => [
          fmtFecha(m.fecha),
          m.partida_numero,
          m.concepto,
          m.referencia,
          Number(m.debe),
          Number(m.haber),
          Number(m.saldo),
        ]),
        ["", "", "TOTALES / SALDO FINAL", "", Number(mayor.total_debe), Number(mayor.total_haber), Number(mayor.saldo_final)],
      ]
      return {
        titulo: `Libro Mayor · ${mayor.cuenta ? `${mayor.cuenta.codigo} ${mayor.cuenta.nombre}` : ""}`,
        archivo: "libro-mayor",
        subtitulo,
        hojas: [{ nombre: "Libro Mayor", columnasMonto: [4, 5, 6], filas }],
      }
    }

    if (mode === "balanza" && balanza) {
      const filas: (string | number | null)[][] = [
        ["Código", "Cuenta", "Ini. Deudor", "Ini. Acreedor", "Mov. Debe", "Mov. Haber", "Fin. Deudor", "Fin. Acreedor"],
        ...balanza.filas.map((f) => [
          f.codigo,
          f.nombre,
          Number(f.saldo_inicial_deudor),
          Number(f.saldo_inicial_acreedor),
          Number(f.mov_debe),
          Number(f.mov_haber),
          Number(f.saldo_final_deudor),
          Number(f.saldo_final_acreedor),
        ]),
        [
          "",
          "TOTALES",
          Number(balanza.totales.saldo_inicial_deudor),
          Number(balanza.totales.saldo_inicial_acreedor),
          Number(balanza.totales.mov_debe),
          Number(balanza.totales.mov_haber),
          Number(balanza.totales.saldo_final_deudor),
          Number(balanza.totales.saldo_final_acreedor),
        ],
      ]
      return {
        titulo: "Balanza de Comprobación",
        archivo: "balanza-comprobacion",
        subtitulo,
        hojas: [{ nombre: "Balanza", columnasMonto: [2, 3, 4, 5, 6, 7], filas }],
      }
    }

    if (mode === "resultados" && resultados) {
      const filas: (string | number | null)[][] = [
        ["Grupo", "Código", "Cuenta", "Monto"],
        ...resultados.ingresos.map((r) => ["Ingresos", r.codigo, r.nombre, Number(r.monto)]),
        ["", "", "Total Ingresos", Number(resultados.total_ingresos)],
        ...resultados.costos.map((r) => ["Costos", r.codigo, r.nombre, Number(r.monto)]),
        ["", "", "Total Costos", Number(resultados.total_costos)],
        ["", "", "UTILIDAD BRUTA", Number(resultados.utilidad_bruta)],
        ...resultados.gastos.map((r) => ["Gastos", r.codigo, r.nombre, Number(r.monto)]),
        ["", "", "Total Gastos", Number(resultados.total_gastos)],
        ["", "", "UTILIDAD NETA", Number(resultados.utilidad_neta)],
      ]
      return {
        titulo: "Estado de Resultados",
        archivo: "estado-resultados",
        subtitulo,
        hojas: [{ nombre: "Estado de Resultados", columnasMonto: [3], filas }],
      }
    }

    if (mode === "balance" && balance) {
      const filas: (string | number | null)[][] = [
        ["Sección", "Código", "Cuenta", "Saldo"],
        ...balance.activos.map((r) => ["Activo", r.codigo, r.nombre, Number(r.monto)]),
        ["", "", "TOTAL ACTIVOS", Number(balance.total_activos)],
        ...balance.pasivos.map((r) => ["Pasivo", r.codigo, r.nombre, Number(r.monto)]),
        ["", "", "TOTAL PASIVOS", Number(balance.total_pasivos)],
        ...balance.patrimonio.map((r) => ["Patrimonio", r.codigo, r.nombre, Number(r.monto)]),
        ["", "", "TOTAL PATRIMONIO", Number(balance.total_patrimonio)],
        ["", "", "TOTAL PASIVO + PATRIMONIO", Number(balance.total_pasivo_patrimonio)],
      ]
      return {
        titulo: "Balance General (Estado de Situación Financiera)",
        archivo: "balance-general",
        subtitulo,
        hojas: [{ nombre: "Balance General", columnasMonto: [3], filas }],
      }
    }

    if (mode === "ventas_sar" && ventasSar) {
      const label = tipoDocSar === "fiscal" ? "Libro de Ventas Fiscal (SAR)" : "Comprobantes Internos (Control Interno)"
      const filas: (string | number | null)[][] = [
        ["Fecha", "Correlativo", "CAI", "Cliente", "RTN", "Estado", "Exenta", "Gravada 15%", "ISV 15%", "Gravada 18%", "ISV 18%", "Total"],
        ...ventasSar.documentos.map((d) => [
          fmtFecha(d.fecha),
          d.correlativo_cai,
          d.cai || "Interno",
          d.cliente,
          d.rtn,
          d.estado,
          Number(d.exenta),
          Number(d.gravada_15),
          Number(d.isv_15),
          Number(d.gravada_18),
          Number(d.isv_18),
          Number(d.total),
        ]),
        [
          "",
          "",
          "",
          "",
          "",
          "TOTALES VIGENTES",
          Number(ventasSar.totales.exenta),
          Number(ventasSar.totales.gravada_15),
          Number(ventasSar.totales.isv_15),
          Number(ventasSar.totales.gravada_18),
          Number(ventasSar.totales.isv_18),
          Number(ventasSar.totales.total),
        ],
      ]
      return {
        titulo: label,
        archivo: tipoDocSar === "fiscal" ? "libro-ventas-sar" : "comprobantes-internos",
        subtitulo,
        hojas: [{ nombre: "Ventas SAR", columnasMonto: [6, 7, 8, 9, 10, 11], filas }],
      }
    }

    if (mode === "compras_sar" && comprasSar) {
      const filas: (string | number | null)[][] = [
        ["Fecha", "Código", "Factura Proveedor", "Proveedor", "RTN", "Condición", "Exenta", "Gravada 15%", "Gravada 18%", "ISV Crédito", "Retención SAR", "Comp. Retención", "Neto a Pagar", "Total"],
        ...comprasSar.compras.map((c) => [
          fmtFecha(c.fecha),
          c.codigo,
          c.numero_factura,
          c.proveedor,
          c.rtn,
          c.condicion,
          Number(c.exenta),
          Number(c.gravada_15),
          Number(c.gravada_18),
          Number(c.isv_credito),
          Number(c.monto_retencion || 0),
          c.numero_comprobante_retencion || "",
          Number(c.neto_pagar || c.total),
          Number(c.total),
        ]),
        [
          "",
          "",
          "",
          "",
          "",
          "TOTALES",
          Number(comprasSar.totales.exenta),
          Number(comprasSar.totales.gravada_15),
          Number(comprasSar.totales.gravada_18),
          Number(comprasSar.totales.isv_credito),
          Number(comprasSar.totales.monto_retencion || 0),
          "",
          Number(comprasSar.totales.neto_pagar || comprasSar.totales.total),
          Number(comprasSar.totales.total),
        ],
      ]
      return {
        titulo: "Libro de Compras Fiscal (SAR)",
        archivo: "libro-compras-sar",
        subtitulo,
        hojas: [{ nombre: "Compras SAR", columnasMonto: [6, 7, 8, 9, 10, 12, 13], filas }],
      }
    }

    return { titulo: "Contabilidad", archivo: "reporte-contable", subtitulo, hojas: [] }
  }

  function exportarExcel() {
    const info = construirHojas()
    if (info.hojas.length === 0) return
    void downloadExcel(info.archivo, info.hojas, { titulo: info.titulo, subtitulo: info.subtitulo }).catch(() =>
      setAviso("No se pudo generar el archivo Excel."),
    )
  }

  function exportarPdf() {
    const info = construirHojas()
    if (info.hojas.length === 0) return
    const ok = downloadPdf(`${info.archivo}.pdf`, info.titulo, info.subtitulo, info.hojas)
    setAviso(ok ? "" : "El navegador bloqueó la ventana emergente del PDF.")
  }

  return (
    <div className="stack">
      <div className="report-tools" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
        <div className="filters" style={{ margin: 0 }}>
          {mode === "balance" ? (
            <label>
              Fecha de corte
              <input type="date" value={fechaCorte} onChange={(e) => setFechaCorte(e.target.value)} />
            </label>
          ) : (
            <>
              <label>
                Desde
                <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} />
              </label>
              <label>
                Hasta
                <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} />
              </label>
            </>
          )}
          {mode === "mayor" && mayor ? (
            <label>
              Cuenta contable
              <select value={cuentaId} onChange={(e) => setCuentaId(e.target.value)}>
                {mayor.cuentas.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.codigo} · {c.nombre}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {mode === "diario" ? (
            <>
              <label>
                Tipo
                <select value={tipoPartida} onChange={(e) => setTipoPartida(e.target.value)}>
                  <option value="">Todos</option>
                  <option value="automatica">Automática</option>
                  <option value="manual">Manual</option>
                  <option value="apertura">Apertura</option>
                  <option value="ajuste">Ajuste</option>
                  <option value="depreciacion">Depreciación</option>
                </select>
              </label>
              <label>
                Buscar
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Partida, cuenta, ref..." />
              </label>
            </>
          ) : null}
          {mode === "ventas_sar" || mode === "compras_sar" ? (
            <label>
              Buscar
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Cliente/Proveedor, RTN, No..." />
            </label>
          ) : null}
        </div>
        <div style={{ display: "flex", alignItems: "flex-end", gap: "0.5rem" }}>
          {mode === "diario" ? (
            <button type="button" onClick={() => setModalOpen(true)}>
              + Nueva Partida Manual
            </button>
          ) : null}
          <ExportBar excel={exportarExcel} pdf={exportarPdf} busy={busy} />
        </div>
      </div>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {aviso ? <p className="notice">{aviso}</p> : null}

      {mode === "diario" && diario ? (
        <div className="stack">
          <section className="stats">
            <article className="stat">
              <span>Partidas</span>
              <strong>{diario.partidas.length}</strong>
            </article>
            <article className="stat">
              <span>Total Debe</span>
              <strong>{lempiras(diario.total_debe)}</strong>
            </article>
            <article className="stat">
              <span>Total Haber</span>
              <strong>{lempiras(diario.total_haber)}</strong>
            </article>
          </section>
          <div className="table-wrap">
            <table>
              <caption>Libro Diario Cronológico</caption>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Partida</th>
                  <th>Origen / Tipo</th>
                  <th>Cuenta Contable</th>
                  <th>Concepto / Detalle</th>
                  <th className="money">Debe</th>
                  <th className="money">Haber</th>
                </tr>
              </thead>
              <tbody>
                {diario.partidas.length === 0 ? (
                  <tr>
                    <td colSpan={7}>Sin partidas contables en el rango seleccionado.</td>
                  </tr>
                ) : (
                  diario.partidas.flatMap((p) =>
                    p.lineas.map((l, idx) => (
                      <tr key={`${p.id}-${l.id}`} style={idx === 0 ? { borderTop: "2px solid #cbd5e1" } : undefined}>
                        <td>{idx === 0 ? fmtFecha(p.fecha) : ""}</td>
                        <td>{idx === 0 ? <strong>{p.numero}</strong> : ""}</td>
                        <td>
                          {idx === 0 ? (
                            <span className="pill">
                              {p.tipo_label}
                              {p.referencia ? ` · ${p.referencia}` : ""}
                            </span>
                          ) : (
                            ""
                          )}
                        </td>
                        <td>
                          <strong>{l.cuenta_codigo}</strong> · {l.cuenta_nombre}
                        </td>
                        <td>{l.descripcion || p.concepto}</td>
                        <td className="money">{Number(l.debe) > 0 ? lempiras(l.debe) : "—"}</td>
                        <td className="money">{Number(l.haber) > 0 ? lempiras(l.haber) : "—"}</td>
                      </tr>
                    )),
                  )
                )}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {mode === "mayor" && mayor ? (
        <div className="stack">
          <section className="stats">
            <article className="stat">
              <span>Saldo Inicial</span>
              <strong>{lempiras(mayor.saldo_inicial)}</strong>
            </article>
            <article className="stat">
              <span>Movimientos Debe</span>
              <strong>{lempiras(mayor.total_debe)}</strong>
            </article>
            <article className="stat">
              <span>Movimientos Haber</span>
              <strong>{lempiras(mayor.total_haber)}</strong>
            </article>
            <article className="stat">
              <span>Saldo Final</span>
              <strong>{lempiras(mayor.saldo_final)}</strong>
            </article>
          </section>
          <div className="table-wrap">
            <table>
              <caption>
                Libro Mayor · {mayor.cuenta ? `${mayor.cuenta.codigo} ${mayor.cuenta.nombre} (${mayor.cuenta.naturaleza_label})` : ""}
              </caption>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Partida</th>
                  <th>Concepto</th>
                  <th>Referencia</th>
                  <th className="money">Debe</th>
                  <th className="money">Haber</th>
                  <th className="money">Saldo</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td colSpan={6}>
                    <strong>Saldo Inicial al {fmtFecha(desde)}</strong>
                  </td>
                  <td className="money">
                    <strong>{lempiras(mayor.saldo_inicial)}</strong>
                  </td>
                </tr>
                {mayor.movimientos.map((m) => (
                  <tr key={m.id}>
                    <td>{fmtFecha(m.fecha)}</td>
                    <td>{m.partida_numero}</td>
                    <td>{m.concepto}</td>
                    <td>{m.referencia}</td>
                    <td className="money">{Number(m.debe) > 0 ? lempiras(m.debe) : "—"}</td>
                    <td className="money">{Number(m.haber) > 0 ? lempiras(m.haber) : "—"}</td>
                    <td className="money">
                      <strong>{lempiras(m.saldo)}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {mode === "balanza" && balanza ? (
        <div className="stack">
          <p className="notice">
            Estado de cuadre:{" "}
            <strong>
              {balanza.totales.cuadra_movimientos && balanza.totales.cuadra_saldos
                ? "CUADRADA (Debe == Haber)"
                : "DESCUADRADA — Revisar asientos"}
            </strong>
          </p>
          <div className="table-wrap">
            <table>
              <caption>Balanza de Comprobación</caption>
              <thead>
                <tr>
                  <th>Código</th>
                  <th>Cuenta</th>
                  <th className="money">Ini. Deudor</th>
                  <th className="money">Ini. Acreedor</th>
                  <th className="money">Mov. Debe</th>
                  <th className="money">Mov. Haber</th>
                  <th className="money">Fin. Deudor</th>
                  <th className="money">Fin. Acreedor</th>
                </tr>
              </thead>
              <tbody>
                {balanza.filas.map((f) => (
                  <tr key={f.cuenta_id}>
                    <td>{f.codigo}</td>
                    <td>{f.nombre}</td>
                    <td className="money">{lempiras(f.saldo_inicial_deudor)}</td>
                    <td className="money">{lempiras(f.saldo_inicial_acreedor)}</td>
                    <td className="money">{lempiras(f.mov_debe)}</td>
                    <td className="money">{lempiras(f.mov_haber)}</td>
                    <td className="money">{lempiras(f.saldo_final_deudor)}</td>
                    <td className="money">{lempiras(f.saldo_final_acreedor)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <th colSpan={2}>TOTALES GLOBALES</th>
                  <th className="money">{lempiras(balanza.totales.saldo_inicial_deudor)}</th>
                  <th className="money">{lempiras(balanza.totales.saldo_inicial_acreedor)}</th>
                  <th className="money">{lempiras(balanza.totales.mov_debe)}</th>
                  <th className="money">{lempiras(balanza.totales.mov_haber)}</th>
                  <th className="money">{lempiras(balanza.totales.saldo_final_deudor)}</th>
                  <th className="money">{lempiras(balanza.totales.saldo_final_acreedor)}</th>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>
      ) : null}

      {mode === "resultados" && resultados ? (
        <div className="stack">
          <section className="stats">
            <article className="stat">
              <span>Ingresos Netos</span>
              <strong>{lempiras(resultados.total_ingresos)}</strong>
            </article>
            <article className="stat">
              <span>Costo de Ventas</span>
              <strong>{lempiras(resultados.total_costos)}</strong>
            </article>
            <article className="stat">
              <span>Utilidad Bruta</span>
              <strong>{lempiras(resultados.utilidad_bruta)}</strong>
            </article>
            <article className="stat">
              <span>Gastos Operativos</span>
              <strong>{lempiras(resultados.total_gastos)}</strong>
            </article>
            <article className="stat">
              <span>Utilidad / Pérdida Neta</span>
              <strong>{lempiras(resultados.utilidad_neta)}</strong>
            </article>
          </section>
          <div className="table-wrap">
            <table>
              <caption>Estado de Resultados</caption>
              <thead>
                <tr>
                  <th>Grupo</th>
                  <th>Código</th>
                  <th>Cuenta</th>
                  <th className="money">Monto</th>
                </tr>
              </thead>
              <tbody>
                {resultados.ingresos.map((r) => (
                  <tr key={r.codigo}>
                    <td>Ingresos</td>
                    <td>{r.codigo}</td>
                    <td>{r.nombre}</td>
                    <td className="money">{lempiras(r.monto)}</td>
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, backgroundColor: "#f8fafc" }}>
                  <td colSpan={3}>Total Ingresos Netos</td>
                  <td className="money">{lempiras(resultados.total_ingresos)}</td>
                </tr>
                {resultados.costos.map((r) => (
                  <tr key={r.codigo}>
                    <td>Costos</td>
                    <td>{r.codigo}</td>
                    <td>{r.nombre}</td>
                    <td className="money">{lempiras(r.monto)}</td>
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, backgroundColor: "#f8fafc" }}>
                  <td colSpan={3}>Utilidad Bruta</td>
                  <td className="money">{lempiras(resultados.utilidad_bruta)}</td>
                </tr>
                {resultados.gastos.map((r) => (
                  <tr key={r.codigo}>
                    <td>Gastos</td>
                    <td>{r.codigo}</td>
                    <td>{r.nombre}</td>
                    <td className="money">{lempiras(r.monto)}</td>
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, backgroundColor: "#eef2ff" }}>
                  <td colSpan={3}>UTILIDAD / PÉRDIDA NETA DEL PERÍODO</td>
                  <td className="money">{lempiras(resultados.utilidad_neta)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {mode === "balance" && balance ? (
        <div className="stack">
          <section className="stats">
            <article className="stat">
              <span>Total Activos</span>
              <strong>{lempiras(balance.total_activos)}</strong>
            </article>
            <article className="stat">
              <span>Total Pasivos</span>
              <strong>{lempiras(balance.total_pasivos)}</strong>
            </article>
            <article className="stat">
              <span>Total Patrimonio</span>
              <strong>{lempiras(balance.total_patrimonio)}</strong>
            </article>
            <article className="stat">
              <span>Pasivo + Patrimonio</span>
              <strong>{lempiras(balance.total_pasivo_patrimonio)}</strong>
            </article>
          </section>
          <div className="table-wrap">
            <table>
              <caption>
                Balance General al {fmtFecha(balance.fecha_corte)} ({balance.cuadra ? "Cuadrado" : "Descuadrado"})
              </caption>
              <thead>
                <tr>
                  <th>Sección</th>
                  <th>Código</th>
                  <th>Cuenta</th>
                  <th className="money">Saldo</th>
                </tr>
              </thead>
              <tbody>
                {balance.activos.map((r) => (
                  <tr key={r.codigo}>
                    <td>Activo</td>
                    <td>{r.codigo}</td>
                    <td>{r.nombre}</td>
                    <td className="money">{lempiras(r.monto)}</td>
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, backgroundColor: "#f8fafc" }}>
                  <td colSpan={3}>TOTAL ACTIVOS</td>
                  <td className="money">{lempiras(balance.total_activos)}</td>
                </tr>
                {balance.pasivos.map((r) => (
                  <tr key={r.codigo}>
                    <td>Pasivo</td>
                    <td>{r.codigo}</td>
                    <td>{r.nombre}</td>
                    <td className="money">{lempiras(r.monto)}</td>
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, backgroundColor: "#f8fafc" }}>
                  <td colSpan={3}>TOTAL PASIVOS</td>
                  <td className="money">{lempiras(balance.total_pasivos)}</td>
                </tr>
                {balance.patrimonio.map((r) => (
                  <tr key={r.codigo}>
                    <td>Patrimonio</td>
                    <td>{r.codigo}</td>
                    <td>{r.nombre}</td>
                    <td className="money">{lempiras(r.monto)}</td>
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, backgroundColor: "#eef2ff" }}>
                  <td colSpan={3}>TOTAL PASIVO + PATRIMONIO</td>
                  <td className="money">{lempiras(balance.total_pasivo_patrimonio)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {mode === "ventas_sar" && ventasSar ? (
        <div className="stack">
          <div className="account-tabs">
            <button
              type="button"
              className={tipoDocSar === "fiscal" ? "active" : ""}
              onClick={() => setTipoDocSar("fiscal")}
            >
              Facturas Fiscales (CAI · SAR)
            </button>
            <button
              type="button"
              className={tipoDocSar === "interno" ? "active" : ""}
              onClick={() => setTipoDocSar("interno")}
            >
              Comprobantes Internos (Control Interno)
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <caption>
                {tipoDocSar === "fiscal"
                  ? "Libro de Ventas Fiscal SAR Honduras (Solo Facturas con CAI)"
                  : "Reporte de Control Interno — Comprobantes sin CAI"}
              </caption>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Correlativo</th>
                  <th>CAI</th>
                  <th>Cliente</th>
                  <th>RTN</th>
                  <th>Estado</th>
                  <th className="money">Exento</th>
                  <th className="money">Grav. 15%</th>
                  <th className="money">ISV 15%</th>
                  <th className="money">Grav. 18%</th>
                  <th className="money">ISV 18%</th>
                  <th className="money">Total</th>
                </tr>
              </thead>
              <tbody>
                {ventasSar.documentos.length === 0 ? (
                  <tr>
                    <td colSpan={12}>Sin documentos en el rango seleccionado.</td>
                  </tr>
                ) : (
                  ventasSar.documentos.map((d) => (
                    <tr key={d.id}>
                      <td>{fmtFecha(d.fecha)}</td>
                      <td>{d.correlativo_cai}</td>
                      <td style={{ fontSize: "0.78rem" }}>{d.cai || "Sin CAI"}</td>
                      <td>{d.cliente}</td>
                      <td>{d.rtn || "—"}</td>
                      <td>
                        <span className={`pill ${d.estado === "vigente" ? "ok" : "bad"}`}>{d.estado}</span>
                      </td>
                      <td className="money">{lempiras(d.exenta)}</td>
                      <td className="money">{lempiras(d.gravada_15)}</td>
                      <td className="money">{lempiras(d.isv_15)}</td>
                      <td className="money">{lempiras(d.gravada_18)}</td>
                      <td className="money">{lempiras(d.isv_18)}</td>
                      <td className="money">
                        <strong>{lempiras(d.total)}</strong>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
              <tfoot>
                <tr>
                  <th colSpan={6}>TOTALES VIGENTES</th>
                  <th className="money">{lempiras(ventasSar.totales.exenta)}</th>
                  <th className="money">{lempiras(ventasSar.totales.gravada_15)}</th>
                  <th className="money">{lempiras(ventasSar.totales.isv_15)}</th>
                  <th className="money">{lempiras(ventasSar.totales.gravada_18)}</th>
                  <th className="money">{lempiras(ventasSar.totales.isv_18)}</th>
                  <th className="money">{lempiras(ventasSar.totales.total)}</th>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>
      ) : null}

      {mode === "compras_sar" && comprasSar ? (
        <div className="table-wrap">
          <table>
            <caption>Libro de Compras Fiscal SAR Honduras (Compras Confirmadas)</caption>
            <thead>
              <tr>
                <th>Fecha</th>
                <th>Código</th>
                <th>Factura Proveedor</th>
                <th>Proveedor</th>
                <th>RTN</th>
                <th>Condición</th>
                <th className="money">Exento</th>
                <th className="money">Grav. 15%</th>
                <th className="money">Grav. 18%</th>
                <th className="money">ISV Crédito</th>
                <th className="money">Retención SAR</th>
                <th>Comp. Retención</th>
                <th className="money">Neto a Pagar</th>
                <th className="money">Total</th>
              </tr>
            </thead>
            <tbody>
              {comprasSar.compras.length === 0 ? (
                <tr>
                  <td colSpan={14}>Sin compras confirmadas en el rango seleccionado.</td>
                </tr>
              ) : (
                comprasSar.compras.map((c) => (
                  <tr key={c.id}>
                    <td>{fmtFecha(c.fecha)}</td>
                    <td>{c.codigo}</td>
                    <td>{c.numero_factura}</td>
                    <td>{c.proveedor}</td>
                    <td>{c.rtn || "—"}</td>
                    <td>{c.condicion}</td>
                    <td className="money">{lempiras(c.exenta)}</td>
                    <td className="money">{lempiras(c.gravada_15)}</td>
                    <td className="money">{lempiras(c.gravada_18)}</td>
                    <td className="money">{lempiras(c.isv_credito)}</td>
                    <td className="money">{lempiras(c.monto_retencion || "0")}</td>
                    <td>{c.numero_comprobante_retencion || "—"}</td>
                    <td className="money">{lempiras(c.neto_pagar || c.total)}</td>
                    <td className="money">
                      <strong>{lempiras(c.total)}</strong>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={6}>TOTALES</th>
                <th className="money">{lempiras(comprasSar.totales.exenta)}</th>
                <th className="money">{lempiras(comprasSar.totales.gravada_15)}</th>
                <th className="money">{lempiras(comprasSar.totales.gravada_18)}</th>
                <th className="money">{lempiras(comprasSar.totales.isv_credito)}</th>
                <th className="money">{lempiras(comprasSar.totales.monto_retencion || "0")}</th>
                <th></th>
                <th className="money">{lempiras(comprasSar.totales.neto_pagar || comprasSar.totales.total)}</th>
                <th className="money">{lempiras(comprasSar.totales.total)}</th>
              </tr>
            </tfoot>
          </table>
        </div>
      ) : null}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Registrar Partida Manual" maxWidthClass="max-w-3xl">
        <form onSubmit={(e) => void guardarPartidaManual(e)} className="stack">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 160px), 1fr))", gap: "0.75rem" }}>
            <label>
              Fecha
              <input type="date" value={mFecha} onChange={(e) => setMFecha(e.target.value)} required />
            </label>
            <label>
              Tipo de partida
              <select value={mTipo} onChange={(e) => setMTipo(e.target.value)}>
                <option value="manual">Manual</option>
                <option value="apertura">Apertura</option>
                <option value="ajuste">Ajuste</option>
                <option value="depreciacion">Depreciación</option>
                <option value="cierre">Cierre</option>
              </select>
            </label>
            <label>
              Referencia
              <input value={mReferencia} onChange={(e) => setMReferencia(e.target.value)} placeholder="Doc / Memo" />
            </label>
          </div>
          <label>
            Concepto general
            <input
              value={mConcepto}
              onChange={(e) => setMConcepto(e.target.value)}
              placeholder="Ej. Registro de depreciación mensual de equipo frío"
              required
            />
          </label>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Cuenta de Movimiento</th>
                  <th>Detalle</th>
                  <th className="money">Debe</th>
                  <th className="money">Haber</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {mLineas.map((l, idx) => (
                  <tr key={idx}>
                    <td>
                      <select
                        value={l.cuenta_id}
                        onChange={(e) =>
                          setMLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, cuenta_id: e.target.value } : row)),
                          )
                        }
                        required
                      >
                        <option value="">-- Seleccionar cuenta --</option>
                        {cuentasMov.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.codigo} · {c.nombre}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <input
                        value={l.descripcion}
                        onChange={(e) =>
                          setMLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, descripcion: e.target.value } : row)),
                          )
                        }
                        placeholder="Opcional"
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        value={l.debe}
                        onChange={(e) =>
                          setMLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, debe: e.target.value, haber: e.target.value ? "" : row.haber } : row)),
                          )
                        }
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        value={l.haber}
                        onChange={(e) =>
                          setMLineas((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, haber: e.target.value, debe: e.target.value ? "" : row.debe } : row)),
                          )
                        }
                      />
                    </td>
                    <td>
                      {mLineas.length > 2 ? (
                        <button
                          type="button"
                          className="ghost"
                          onClick={() => setMLineas((prev) => prev.filter((_, i) => i !== idx))}
                        >
                          Quitar
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <th colSpan={2}>
                    <button
                      type="button"
                      className="ghost"
                      onClick={() =>
                        setMLineas((prev) => [...prev, { cuenta_id: "", descripcion: "", debe: "", haber: "" }])
                      }
                    >
                      + Agregar línea
                    </button>
                  </th>
                  <th className="money">{lempiras(sumaDebeManual)}</th>
                  <th className="money">{lempiras(sumaHaberManual)}</th>
                  <th />
                </tr>
              </tfoot>
            </table>
          </div>

          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span className={`pill ${cuadraManual ? "ok" : "bad"}`}>
              {cuadraManual
                ? "Partida Cuadrada (Debe == Haber)"
                : `Diferencia: ${lempiras(Math.abs(sumaDebeManual - sumaHaberManual))}`}
            </span>
            <div style={{ display: "flex", gap: "0.5rem" }}>
              <button type="button" className="ghost" onClick={() => setModalOpen(false)}>
                Cancelar
              </button>
              <button type="submit" disabled={busy || !cuadraManual}>
                {busy ? "Contabilizando..." : "Contabilizar Partida"}
              </button>
            </div>
          </div>
        </form>
      </Modal>
    </div>
  )
}
