import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api, downloadAuthorized } from "../api.ts"

type KardexProducto = {
  id: number
  codigo: string
  nombre: string
  unidad_codigo: string
  costo_promedio: string
  costo_ultimo: string
}

type KardexUbicacion = {
  id: number
  codigo: string
  nombre: string
  tipo: string
  tipo_label: string
}

type KardexTipo = {
  code: string
  label: string
}

type KardexRow = {
  id: number
  fecha: string
  fecha_corta: string
  producto_id: number
  producto_codigo: string
  producto_nombre: string
  unidad_codigo: string
  ubicacion_id: number | null
  ubicacion_nombre: string
  documento: string
  tipo_movimiento: string
  tipo_label: string
  lote: string
  nota: string
  entrada_cantidad: string
  entrada_costo_unitario: string
  entrada_costo_total: string
  salida_cantidad: string
  salida_costo_unitario: string
  salida_costo_total: string
  saldo_cantidad: string
  saldo_costo_promedio: string
  saldo_valor_total: string
  usuario: string
}

type KardexResponse = {
  count: number
  por_ubicacion: boolean
  resumen: {
    movimientos: number
    entrada_cantidad: string
    entrada_valor: string
    salida_cantidad: string
    salida_valor: string
    saldo_cantidad: string
    saldo_costo_promedio: string
    saldo_valor_total: string
  }
  productos: KardexProducto[]
  ubicaciones: KardexUbicacion[]
  tipos: KardexTipo[]
  results: KardexRow[]
}

const moneyFmt = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function fmtMoney(val: string | number) {
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return moneyFmt.format(n)
}

function fmtCost(val: string | number) {
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return `L ${n.toLocaleString("es-HN", { minimumFractionDigits: 4, maximumFractionDigits: 4 })}`
}

function fmtQty(val: string | number) {
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return n.toLocaleString("es-HN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })
}

function tipoBadgeClass(tipo: string) {
  if (tipo === "compra" || tipo === "ingreso" || tipo === "ajuste_entrada") return "badge-pill badge-ok"
  if (tipo === "venta" || tipo === "merma" || tipo === "ajuste_salida") return "badge-pill badge-danger"
  if (tipo === "anulacion" || tipo === "compensacion") return "badge-pill badge-warn"
  return "badge-pill badge-info"
}

export function KardexValorizadoPanel() {
  const [data, setData] = useState<KardexResponse | null>(null)
  const [productoId, setProductoId] = useState("")
  const [ubicacionId, setUbicacionId] = useState("")
  const [tipo, setTipo] = useState("")
  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [q, setQ] = useState("")

  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState<"excel" | "csv" | null>(null)
  const [error, setError] = useState("")

  const buildParams = useCallback(() => {
    const params = new URLSearchParams()
    if (productoId) params.set("producto", productoId)
    if (ubicacionId) params.set("ubicacion", ubicacionId)
    if (tipo) params.set("tipo", tipo)
    if (desde) params.set("desde", desde)
    if (hasta) params.set("hasta", hasta)
    if (q.trim()) params.set("q", q.trim())
    return params
  }, [productoId, ubicacionId, tipo, desde, hasta, q])

  const loadKardex = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const qs = buildParams().toString()
      const res = await api<KardexResponse>(`/api/contabilidad/kardex/${qs ? `?${qs}` : ""}`)
      setData(res)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cargar el Kárdex Valorizado.")
    } finally {
      setLoading(false)
    }
  }, [buildParams])

  useEffect(() => {
    void loadKardex()
  }, [loadKardex])

  function onFilterSubmit(event: FormEvent) {
    event.preventDefault()
    void loadKardex()
  }

  function clearFilters() {
    setProductoId("")
    setUbicacionId("")
    setTipo("")
    setDesde("")
    setHasta("")
    setQ("")
  }

  async function onExport(format: "excel" | "csv") {
    setExporting(format)
    setError("")
    try {
      const qs = buildParams().toString()
      const suffix = qs ? `?${qs}` : ""
      if (format === "excel") {
        await downloadAuthorized(`/api/contabilidad/kardex/excel/${suffix}`, "kardex-valorizado.xlsx")
      } else {
        await downloadAuthorized(`/api/contabilidad/kardex/csv/${suffix}`, "kardex-valorizado.csv")
      }
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo exportar el Kárdex Valorizado.")
    } finally {
      setExporting(null)
    }
  }

  const resumen = data?.resumen

  return (
    <div className="stack">
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}

      {resumen ? (
        <section className="stats">
          <article className="stat">
            <span>Movimientos</span>
            <strong>{resumen.movimientos.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Entradas (Valor)</span>
            <strong>{fmtMoney(resumen.entrada_valor)}</strong>
          </article>
          <article className="stat">
            <span>Salidas (Costo)</span>
            <strong>{fmtMoney(resumen.salida_valor)}</strong>
          </article>
          <article className="stat">
            <span>Costo Prom. Vigente</span>
            <strong>{fmtCost(resumen.saldo_costo_promedio)}</strong>
          </article>
          <article className="stat">
            <span>Saldo Final ({data?.por_ubicacion ? "Ubicación" : "Global"})</span>
            <strong>{fmtMoney(resumen.saldo_valor_total)}</strong>
          </article>
        </section>
      ) : null}

      <section className="panel">
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.75rem",
            marginBottom: "0.75rem",
          }}
        >
          <div>
            <h2>Kárdex Valorizado — Costo Promedio Ponderado</h2>
            <p className="perm-help">
              Recalcula automáticamente el costo promedio en cada compra confirmada físicamente por Bodega, congela el costo en ventas y mermas, revierte costos en anulaciones/compensaciones y mantiene intacto el costo unitario en traslados internos.
            </p>
          </div>
          <div className="actions" style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className="button"
              disabled={exporting !== null}
              onClick={() => void onExport("excel")}
            >
              {exporting === "excel" ? "Exportando…" : "Exportar Excel"}
            </button>
            <button
              type="button"
              className="button button-quiet"
              disabled={exporting !== null}
              onClick={() => void onExport("csv")}
            >
              {exporting === "csv" ? "Exportando…" : "Exportar CSV"}
            </button>
          </div>
        </div>

        <form className="filter-grid" onSubmit={onFilterSubmit} style={{ marginBottom: "1rem" }}>
          <label>
            Producto
            <select value={productoId} onChange={(e) => setProductoId(e.target.value)}>
              <option value="">Todos los productos</option>
              {(data?.productos ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.codigo ? `${p.codigo} · ` : ""}
                  {p.nombre} ({p.unidad_codigo})
                </option>
              ))}
            </select>
          </label>
          <label>
            Ubicación
            <select value={ubicacionId} onChange={(e) => setUbicacionId(e.target.value)}>
              <option value="">Todas las ubicaciones (Global)</option>
              {(data?.ubicaciones ?? []).map((u) => (
                <option key={u.id} value={u.id}>
                  {u.nombre} ({u.tipo_label})
                </option>
              ))}
            </select>
          </label>
          <label>
            Tipo de movimiento
            <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
              <option value="">Todos los tipos</option>
              {(data?.tipos ?? []).map((t) => (
                <option key={t.code} value={t.code}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Desde
            <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} />
          </label>
          <label>
            Hasta
            <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} />
          </label>
          <label>
            Documento / Lote
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Ej. CMP-00001, FAC-00010, NC…"
            />
          </label>
          <div className="actions" style={{ display: "flex", gap: "0.4rem", alignItems: "flex-end" }}>
            <button type="submit" className="button" disabled={loading}>
              {loading ? "Consultando…" : "Filtrar"}
            </button>
            <button type="button" className="button button-quiet" onClick={clearFilters}>
              Limpiar
            </button>
          </div>
        </form>

        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th rowSpan={2}>Fecha</th>
                <th rowSpan={2}>Documento / Referencia</th>
                <th rowSpan={2}>Tipo de movimiento</th>
                <th colSpan={3} style={{ textAlign: "center", borderBottom: "1px solid #cbd5e1" }}>
                  Entrada
                </th>
                <th colSpan={3} style={{ textAlign: "center", borderBottom: "1px solid #cbd5e1" }}>
                  Salida
                </th>
                <th colSpan={3} style={{ textAlign: "center", borderBottom: "1px solid #cbd5e1" }}>
                  Saldo ({data?.por_ubicacion ? "Ubicación" : "Global"})
                </th>
              </tr>
              <tr>
                <th className="num">Cant.</th>
                <th className="num">Costo</th>
                <th className="num">Total</th>
                <th className="num">Cant.</th>
                <th className="num">Costo</th>
                <th className="num">Total</th>
                <th className="num">Cant.</th>
                <th className="num">Costo Prom.</th>
                <th className="num">Valor Total</th>
              </tr>
            </thead>
            <tbody>
              {!data || data.results.length === 0 ? (
                <tr>
                  <td colSpan={12}>
                    {loading
                      ? "Cargando movimientos de kárdex…"
                      : "No hay movimientos valorizados para los filtros seleccionados."}
                  </td>
                </tr>
              ) : (
                data.results.map((row) => {
                  const hasIn = Number(row.entrada_cantidad) > 0
                  const hasOut = Number(row.salida_cantidad) > 0
                  return (
                    <tr key={row.id}>
                      <td style={{ whiteSpace: "nowrap" }}>{row.fecha_corta}</td>
                      <td>
                        <strong className="code-mono">{row.documento}</strong>
                        <div className="perm-help">
                          {row.producto_codigo ? `${row.producto_codigo} · ` : ""}
                          {row.producto_nombre} ({row.unidad_codigo}) · {row.ubicacion_nombre}
                          {row.lote ? ` · Lote ${row.lote}` : ""}
                        </div>
                        {row.nota ? <div className="perm-help">{row.nota}</div> : null}
                      </td>
                      <td>
                        <span className={tipoBadgeClass(row.tipo_movimiento)}>{row.tipo_label}</span>
                        <div className="perm-help">{row.usuario}</div>
                      </td>
                      <td className="num">{hasIn ? fmtQty(row.entrada_cantidad) : "—"}</td>
                      <td className="num">{hasIn ? fmtCost(row.entrada_costo_unitario) : "—"}</td>
                      <td className="num">{hasIn ? <strong>{fmtMoney(row.entrada_costo_total)}</strong> : "—"}</td>
                      <td className="num">{hasOut ? fmtQty(row.salida_cantidad) : "—"}</td>
                      <td className="num">{hasOut ? fmtCost(row.salida_costo_unitario) : "—"}</td>
                      <td className="num">{hasOut ? <strong>{fmtMoney(row.salida_costo_total)}</strong> : "—"}</td>
                      <td className="num">
                        <strong>{fmtQty(row.saldo_cantidad)}</strong>
                      </td>
                      <td className="num">{fmtCost(row.saldo_costo_promedio)}</td>
                      <td className="num">
                        <strong>{fmtMoney(row.saldo_valor_total)}</strong>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
