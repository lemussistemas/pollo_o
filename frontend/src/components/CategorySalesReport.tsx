import { useCallback, useEffect, useState } from "react"

import { ApiError, api, downloadAuthorized } from "../api.ts"
import { SortableTh, useSortableData } from "./SortableTable.tsx"
import { TableFullscreenContainer } from "./TableFullscreenContainer.tsx"

type BucketRow = {
  categoria: string
  unidades: string
  libras: string
  efectivo: string
  transferencia: string
  credito: string
  descuento?: string
  total: string
  lineas: number
}

type SellerGroup = {
  vendedor_id: number
  vendedor: string
  categorias: BucketRow[]
  totales: BucketRow
}

type RouteGroup = {
  ruta: string
  ruta_label: string
  categorias: BucketRow[]
  totales: BucketRow
}

type PointGroup = {
  punto_id: number
  punto: string
  categorias: BucketRow[]
  totales: BucketRow
}

type DetailRow = {
  fecha: string
  factura: string
  cliente: string
  vendedor: string
  ruta: string
  punto: string
  codigo_articulo: string
  descripcion: string
  categoria: string
  unidad_medida: string
  unidades: string
  libras: string
  precio_historico: string
  precio_lista?: string
  precio_aplicado?: string
  descuento_total?: string
  tipo_precio?: string
  importe: string
}

type CategoryReportPayload = {
  general: BucketRow[]
  totales: BucketRow
  por_vendedor: SellerGroup[]
  por_ruta: RouteGroup[]
  por_punto: PointGroup[]
  detalle_historico: DetailRow[]
  opciones: {
    vendedores: { id: number; nombre: string }[]
    puntos: { id: number; code: string; name: string }[]
    rutas: { code: string; name: string }[]
    zonas: { code: string; name: string }[]
    categorias: string[]
  }
}

function money(val: string | number) {
  const num = Number(val)
  if (Number.isNaN(num)) return String(val)
  return num.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function qty(val: string | number) {
  const num = Number(val)
  if (Number.isNaN(num)) return String(val)
  return num.toLocaleString("es-HN", { maximumFractionDigits: 3 })
}

function CategoryTable({ rows, total }: { rows: BucketRow[]; total: BucketRow }) {
  const { sortedItems: sortedRows, sortConfig, requestSort } = useSortableData(rows)
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <SortableTh label="Categoría" sortKey="categoria" sortConfig={sortConfig} onSort={requestSort} />
            <SortableTh label="Unidades" sortKey="unidades" sortConfig={sortConfig} onSort={requestSort} align="right" />
            <SortableTh label="Libras" sortKey="libras" sortConfig={sortConfig} onSort={requestSort} align="right" />
            <SortableTh label="Efectivo" sortKey="efectivo" sortConfig={sortConfig} onSort={requestSort} align="right" />
            <SortableTh label="Transferencia" sortKey="transferencia" sortConfig={sortConfig} onSort={requestSort} align="right" />
            <SortableTh label="Crédito" sortKey="credito" sortConfig={sortConfig} onSort={requestSort} align="right" />
            <SortableTh label="Descuento" sortKey="descuento" sortConfig={sortConfig} onSort={requestSort} align="right" />
            <SortableTh label="Total" sortKey="total" sortConfig={sortConfig} onSort={requestSort} align="right" />
          </tr>
        </thead>
        <tbody>
          {sortedRows.length === 0 ? (
            <tr>
              <td colSpan={8}>No hay ventas registradas para los filtros seleccionados.</td>
            </tr>
          ) : (
            <>
              {sortedRows.map((row) => (
                <tr key={row.categoria}>
                  <td>
                    <strong>{row.categoria}</strong>
                  </td>
                  <td className="num">{qty(row.unidades)}</td>
                  <td className="num">{qty(row.libras)}</td>
                  <td className="num">{money(row.efectivo)}</td>
                  <td className="num">{money(row.transferencia)}</td>
                  <td className="num">{money(row.credito)}</td>
                  <td className="num" style={{ color: Number(row.descuento || 0) > 0 ? "#b45309" : undefined }}>
                    {money(row.descuento || "0.00")}
                  </td>
                  <td className="num">
                    <strong>{money(row.total)}</strong>
                  </td>
                </tr>
              ))}
              <tr className="row-total">
                <td>TOTAL</td>
                <td className="num">{qty(total.unidades)}</td>
                <td className="num">{qty(total.libras)}</td>
                <td className="num">{money(total.efectivo)}</td>
                <td className="num">{money(total.transferencia)}</td>
                <td className="num">{money(total.credito)}</td>
                <td className="num">{money(total.descuento || "0.00")}</td>
                <td className="num">{money(total.total)}</td>
              </tr>
            </>
          )}
        </tbody>
      </table>
    </div>
  )
}

export function CategorySalesReport() {
  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [vendedor, setVendedor] = useState("")
  const [ruta, setRuta] = useState("")
  const [zona, setZona] = useState("")
  const [punto, setPunto] = useState("")
  const [categoria, setCategoria] = useState("")
  const [vista, setVista] = useState<"general" | "vendedor" | "ruta" | "punto" | "detalle">("general")

  const [data, setData] = useState<CategoryReportPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState("")

  const buildQuery = useCallback(() => {
    const params = new URLSearchParams()
    if (desde) params.set("desde", desde)
    if (hasta) params.set("hasta", hasta)
    if (vendedor) params.set("vendedor", vendedor)
    if (ruta) params.set("ruta", ruta)
    if (zona) params.set("zona", zona)
    if (punto) params.set("punto", punto)
    if (categoria) params.set("categoria", categoria)
    const qs = params.toString()
    return qs ? `?${qs}` : ""
  }, [desde, hasta, vendedor, ruta, zona, punto, categoria])

  useEffect(() => {
    let cancel = false
    setLoading(true)
    setError("")
    api<CategoryReportPayload>(`/api/reportes/categorias/${buildQuery()}`)
      .then((res) => {
        if (!cancel) setData(res)
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo cargar el informe.")
      })
      .finally(() => {
        if (!cancel) setLoading(false)
      })
    return () => {
      cancel = true
    }
  }, [buildQuery])

  async function onExportExcel() {
    setExporting(true)
    setError("")
    try {
      await downloadAuthorized(`/api/reportes/categorias/excel/${buildQuery()}`, "informe-ventas-categorias.xlsx")
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo exportar a Excel.")
    } finally {
      setExporting(false)
    }
  }

  const { sortedItems: sortedDetalle, sortConfig: detSort, requestSort: sortDet } = useSortableData(
    data?.detalle_historico ?? [],
  )

  return (
    <div className="stack">
      <header className="page-head">
        <div>
          <p className="eyebrow">Informes comerciales · Depósito Olanchito</p>
          <h1>Ventas por categoría, vendedor, ruta y punto</h1>
          <p className="lede">
            Calculado directamente desde las facturas reales del sistema con precios históricos. Unidades y libras se muestran por separado.
          </p>
        </div>
        <div className="actions">
          <button type="button" className="button" onClick={onExportExcel} disabled={exporting || loading}>
            {exporting ? "Exportando…" : "Exportar Excel"}
          </button>
          <button type="button" className="button button-quiet" onClick={() => window.print()}>
            Imprimir / PDF
          </button>
        </div>
      </header>

      <section className="panel">
        <div className="filter-grid">
          <label>
            Fecha inicial
            <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} />
          </label>
          <label>
            Fecha final
            <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} />
          </label>
          <label>
            Vendedor
            <select value={vendedor} onChange={(e) => setVendedor(e.target.value)}>
              <option value="">Todos</option>
              {data?.opciones.vendedores.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Ruta
            <select value={ruta} onChange={(e) => setRuta(e.target.value)}>
              <option value="">Todas</option>
              {data?.opciones.rutas.map((r) => (
                <option key={r.code} value={r.code}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Zona
            <select value={zona} onChange={(e) => setZona(e.target.value)}>
              <option value="">Todas</option>
              {data?.opciones.zonas.map((z) => (
                <option key={z.code} value={z.code}>
                  {z.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Punto de venta
            <select value={punto} onChange={(e) => setPunto(e.target.value)}>
              <option value="">Todos</option>
              {data?.opciones.puntos.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Categoría
            <select value={categoria} onChange={(e) => setCategoria(e.target.value)}>
              <option value="">Todas</option>
              {data?.opciones.categorias.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
              <option value="Sin categoría">Sin categoría</option>
            </select>
          </label>
        </div>
      </section>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}

      {data ? (
        <>
          <section className="kpi-strip">
            <div className="kpi-box">
              <p className="kpi-label">Unidades vendidas</p>
              <p className="kpi-value">{qty(data.totales.unidades)} UN</p>
            </div>
            <div className="kpi-box kpi-gold">
              <p className="kpi-label">Libras vendidas</p>
              <p className="kpi-value">{qty(data.totales.libras)} LB</p>
            </div>
            <div className="kpi-box">
              <p className="kpi-label">Efectivo</p>
              <p className="kpi-value">{money(data.totales.efectivo)}</p>
            </div>
            <div className="kpi-box">
              <p className="kpi-label">Transferencia</p>
              <p className="kpi-value">{money(data.totales.transferencia)}</p>
            </div>
            <div className="kpi-box kpi-red">
              <p className="kpi-label">Total vendido</p>
              <p className="kpi-value">{money(data.totales.total)}</p>
            </div>
          </section>

          <TableFullscreenContainer title="Reporte de Ventas por Categoría">
            <div className="stack">
              <nav className="account-tabs" aria-label="Vistas del informe">
            <button type="button" className={vista === "general" ? "active" : ""} onClick={() => setVista("general")}>
              General
            </button>
            <button type="button" className={vista === "vendedor" ? "active" : ""} onClick={() => setVista("vendedor")}>
              Por vendedor ({data.por_vendedor.length})
            </button>
            <button type="button" className={vista === "ruta" ? "active" : ""} onClick={() => setVista("ruta")}>
              Por ruta ({data.por_ruta.length})
            </button>
            <button type="button" className={vista === "punto" ? "active" : ""} onClick={() => setVista("punto")}>
              Por punto ({data.por_punto.length})
            </button>
            <button type="button" className={vista === "detalle" ? "active" : ""} onClick={() => setVista("detalle")}>
              Precios históricos ({data.detalle_historico.length})
            </button>
          </nav>

          {vista === "general" ? (
            <section className="panel">
              <h2>Consolidado general por categoría</h2>
              <CategoryTable rows={data.general} total={data.totales} />
            </section>
          ) : null}

          {vista === "vendedor" ? (
            <div className="stack">
              {data.por_vendedor.length === 0 ? (
                <section className="panel">
                  <p>No hay ventas registradas por vendedor en este período.</p>
                </section>
              ) : (
                data.por_vendedor.map((grp) => (
                  <section key={grp.vendedor_id} className="panel">
                    <h2>Vendedor: {grp.vendedor}</h2>
                    <CategoryTable rows={grp.categorias} total={grp.totales} />
                  </section>
                ))
              )}
            </div>
          ) : null}

          {vista === "ruta" ? (
            <div className="stack">
              {data.por_ruta.length === 0 ? (
                <section className="panel">
                  <p>No hay ventas registradas por ruta en este período.</p>
                </section>
              ) : (
                data.por_ruta.map((grp) => (
                  <section key={grp.ruta} className="panel">
                    <h2>Ruta: {grp.ruta_label}</h2>
                    <CategoryTable rows={grp.categorias} total={grp.totales} />
                  </section>
                ))
              )}
            </div>
          ) : null}

          {vista === "punto" ? (
            <div className="stack">
              {data.por_punto.length === 0 ? (
                <section className="panel">
                  <p>No hay ventas registradas por punto de venta en este período.</p>
                </section>
              ) : (
                data.por_punto.map((grp) => (
                  <section key={grp.punto_id} className="panel">
                    <h2>Punto de venta: {grp.punto}</h2>
                    <CategoryTable rows={grp.categorias} total={grp.totales} />
                  </section>
                ))
              )}
            </div>
          ) : null}

          {vista === "detalle" ? (
            <section className="panel">
              <h2>Detalle de precios históricos aplicados en facturas</h2>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <SortableTh label="Fecha" sortKey="fecha" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="Factura" sortKey="factura" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="Código" sortKey="codigo_articulo" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="Descripción" sortKey="descripcion" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="Categoría" sortKey="categoria" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="UM" sortKey="um" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="Unidades" sortKey="unidades" sortConfig={detSort} onSort={sortDet} align="right" />
                      <SortableTh label="Libras" sortKey="libras" sortConfig={detSort} onSort={sortDet} align="right" />
                      <SortableTh label="Precio lista" sortKey="precio_lista" sortConfig={detSort} onSort={sortDet} align="right" />
                      <SortableTh label="Precio aplicado" sortKey="precio_aplicado" sortConfig={detSort} onSort={sortDet} align="right" />
                      <SortableTh label="Descuento" sortKey="descuento" sortConfig={detSort} onSort={sortDet} align="right" />
                      <SortableTh label="Tipo" sortKey="tipo_descuento" sortConfig={detSort} onSort={sortDet} />
                      <SortableTh label="Importe" sortKey="total" sortConfig={detSort} onSort={sortDet} align="right" />
                    </tr>
                  </thead>
                  <tbody>
                    {sortedDetalle.length === 0 ? (
                      <tr>
                        <td colSpan={13}>No hay líneas de factura registradas en este período.</td>
                      </tr>
                    ) : (
                      sortedDetalle.map((d, idx) => (
                        <tr key={`${d.factura}-${idx}`}>
                          <td>{d.fecha}</td>
                          <td className="code-mono">{d.factura}</td>
                          <td className="code-mono">{d.codigo_articulo || ""}</td>
                          <td>{d.descripcion}</td>
                          <td>{d.categoria}</td>
                          <td>{d.unidad_medida}</td>
                          <td className="num">{qty(d.unidades)}</td>
                          <td className="num">{qty(d.libras)}</td>
                          <td className="num muted">{money(d.precio_lista || d.precio_historico)}</td>
                          <td className="num">{money(d.precio_aplicado || d.precio_historico)}</td>
                          <td className="num" style={{ color: Number(d.descuento_total || 0) > 0 ? "#b45309" : undefined }}>
                            {money(d.descuento_total || "0.00")}
                          </td>
                          <td>
                            <span className="pill">
                              {d.tipo_precio === "especial_cliente"
                                ? "Especial"
                                : d.tipo_precio === "descuento_manual"
                                  ? "Manual"
                                  : "Lista"}
                            </span>
                          </td>
                          <td className="num">
                            <strong>{money(d.importe)}</strong>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
            </div>
          </TableFullscreenContainer>
        </>
      ) : loading ? (
        <p className="boot">Cargando informe…</p>
      ) : null}
    </div>
  )
}
