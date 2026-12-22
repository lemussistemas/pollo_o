import { useCallback, useEffect, useState } from "react"
import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { downloadExcel } from "../export.ts"
import { formatLempiras } from "./GerenciaResumenEjecutivo.tsx"
import { Modal } from "./Modal.tsx"

type ProductoComprado = {
  producto_id: number | null
  codigo: string
  nombre: string
  cantidad: string
  monto: string
  descuentos: string
  numero_facturas: number
}

type RankingClienteRow = {
  posicion: number
  cliente_id: number
  codigo: string
  nombre: string
  telefono: string
  zona: string
  zona_label: string
  vendedor_id: number | null
  vendedor_nombre: string
  categoria_precio: number
  categoria_label: string
  monto_total: string
  cantidad_total: string
  numero_facturas: number
  ticket_promedio: string
  descuentos_acumulados: string
  ultima_compra: string | null
  producto_estrella: ProductoComprado | null
  productos_comprados: ProductoComprado[]
}

type RankingPayload = {
  resumen: {
    total_clientes: number
    total_vendido: string
    total_unidades: string
    total_facturas: number
    total_descuentos: string
    cliente_numero_1: {
      cliente_id: number
      nombre: string
      monto_total: string
      cantidad_total: string
      numero_facturas: number
    } | null
    producto_numero_1: {
      producto_id: number | null
      codigo: string
      nombre: string
      cantidad: string
      monto: string
    } | null
  }
  ranking: RankingClienteRow[]
  opciones: {
    zonas: { id: number; code: string; name: string }[]
    vendedores: { id: number; full_name: string }[]
    productos: { id: number; codigo: string; nombre: string }[]
    categorias: { value: number; label: string }[]
  }
}

const MESES = [
  { value: "", label: "Todos los meses" },
  { value: "1", label: "Enero" },
  { value: "2", label: "Febrero" },
  { value: "3", label: "Marzo" },
  { value: "4", label: "Abril" },
  { value: "5", label: "Mayo" },
  { value: "6", label: "Junio" },
  { value: "7", label: "Julio" },
  { value: "8", label: "Agosto" },
  { value: "9", label: "Septiembre" },
  { value: "10", label: "Octubre" },
  { value: "11", label: "Noviembre" },
  { value: "12", label: "Diciembre" },
]

function formatFecha(iso: string | null): string {
  if (!iso) return "—"
  const parts = iso.split("-")
  if (parts.length !== 3) return iso
  return `${parts[2]}/${parts[1]}/${parts[0]}`
}

export function GerenciaClientesRankingPanel() {
  const now = new Date()
  const [fechaInicio, setFechaInicio] = useState("")
  const [fechaFin, setFechaFin] = useState("")
  const [mes, setMes] = useState(String(now.getMonth() + 1))
  const [anio, setAnio] = useState(String(now.getFullYear()))
  const [productoId, setProductoId] = useState("")
  const [zonaId, setZonaId] = useState("")
  const [vendedorId, setVendedorId] = useState("")
  const [categoria, setCategoria] = useState("")
  const [orden, setOrden] = useState<"monto" | "cantidad" | "frecuencia">("monto")
  const [minCantidad, setMinCantidad] = useState("")
  const [minMonto, setMinMonto] = useState("")
  const [q, setQ] = useState("")

  const [data, setData] = useState<RankingPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [selectedCliente, setSelectedCliente] = useState<RankingClienteRow | null>(null)

  const cargar = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const params = new URLSearchParams()
      if (fechaInicio) params.set("fecha_inicio", fechaInicio)
      if (fechaFin) params.set("fecha_fin", fechaFin)
      if (!fechaInicio && !fechaFin) {
        if (mes) params.set("mes", mes)
        if (anio) params.set("anio", anio)
      }
      if (productoId) params.set("producto_id", productoId)
      if (zonaId) params.set("zona_id", zonaId)
      if (vendedorId) params.set("vendedor_id", vendedorId)
      if (categoria) params.set("categoria", categoria)
      if (orden) params.set("orden", orden)
      if (minCantidad) params.set("min_cantidad", minCantidad)
      if (minMonto) params.set("min_monto", minMonto)
      if (q.trim()) params.set("q", q.trim())

      const res = await api<RankingPayload>(`/api/gerencia/clientes-ranking/?${params.toString()}`)
      setData(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el ranking de clientes.")
    } finally {
      setLoading(false)
    }
  }, [fechaInicio, fechaFin, mes, anio, productoId, zonaId, vendedorId, categoria, orden, minCantidad, minMonto, q])

  useEffect(() => {
    void cargar()
  }, [cargar])

  function limpiarFiltros() {
    setFechaInicio("")
    setFechaFin("")
    setMes("")
    setAnio("")
    setProductoId("")
    setZonaId("")
    setVendedorId("")
    setCategoria("")
    setOrden("monto")
    setMinCantidad("")
    setMinMonto("")
    setQ("")
  }

  function exportarExcel() {
    if (!data) return
    const filas: (string | number | null)[][] = [
      [
        "#",
        "Código",
        "Cliente",
        "Zona",
        "Vendedor",
        "Categoría",
        "Monto Total",
        "Cantidad Total",
        "Facturas",
        "Ticket Promedio",
        "Producto Estrella",
        "Descuentos",
        "Última Compra",
      ],
      ...data.ranking.map((r) => [
        r.posicion,
        r.codigo,
        r.nombre,
        r.zona_label || r.zona,
        r.vendedor_nombre,
        r.categoria_label,
        Number(r.monto_total),
        Number(r.cantidad_total),
        r.numero_facturas,
        Number(r.ticket_promedio),
        r.producto_estrella ? `${r.producto_estrella.nombre} (${r.producto_estrella.cantidad})` : "—",
        Number(r.descuentos_acumulados),
        formatFecha(r.ultima_compra),
      ]),
    ]
    void downloadExcel(
      `ranking-clientes-${getLocalDateISO()}.xlsx`,
      [
        {
          nombre: "Ranking Clientes",
          filas,
          columnasMonto: [6, 9, 11],
        },
      ],
      {
        titulo: "Ranking y Análisis de Clientes",
        subtitulo: `Depósito Olanchito · ${data.resumen.total_clientes} cliente(s)`,
      }
    )
  }

  function exportarCsv() {
    if (!data) return
    const headers = [
      "Posicion",
      "Codigo",
      "Cliente",
      "Zona",
      "Vendedor",
      "Categoria",
      "Monto Total",
      "Cantidad Total",
      "Facturas",
      "Ticket Promedio",
      "Producto Estrella",
      "Descuentos",
      "Ultima Compra",
    ]
    const esc = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`
    const lines = [
      headers.map(esc).join(","),
      ...data.ranking.map((r) =>
        [
          r.posicion,
          r.codigo,
          r.nombre,
          r.zona_label || r.zona,
          r.vendedor_nombre,
          r.categoria_label,
          r.monto_total,
          r.cantidad_total,
          r.numero_facturas,
          r.ticket_promedio,
          r.producto_estrella ? `${r.producto_estrella.nombre} (${r.producto_estrella.cantidad})` : "",
          r.descuentos_acumulados,
          r.ultima_compra || "",
        ]
          .map(esc)
          .join(",")
      ),
    ]
    const blob = new Blob([`\uFEFF${lines.join("\n")}`], { type: "text/csv;charset=utf-8;" })
    const url = URL.createObjectURL(blob)
    const a = document.createElement("a")
    a.href = url
    a.download = `ranking-clientes-${getLocalDateISO()}.csv`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  const resumen = data?.resumen

  return (
    <section className="panel" style={{ padding: "1.15rem", marginTop: "1.25rem" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          flexWrap: "wrap",
          gap: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <div>
          <p className="eyebrow" style={{ marginBottom: "0.2rem" }}>Analítica avanzada · Gerencia</p>
          <h2 style={{ margin: 0 }}>Ranking y Análisis de Clientes</h2>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <button type="button" className="button button-secondary" onClick={limpiarFiltros}>
            Limpiar filtros
          </button>
          <button type="button" className="button button-secondary" onClick={exportarCsv} disabled={!data?.ranking.length}>
            Exportar CSV
          </button>
          <button type="button" className="button" onClick={exportarExcel} disabled={!data?.ranking.length}>
            Exportar Excel
          </button>
        </div>
      </div>

      {/* Barra de filtros completa */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(155px, 1fr))",
          gap: "0.65rem",
          marginBottom: "1rem",
        }}
      >
        <input
          type="search"
          placeholder="Buscar cliente o código…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <input
          type="date"
          title="Fecha inicio"
          value={fechaInicio}
          onChange={(e) => setFechaInicio(e.target.value)}
        />
        <input
          type="date"
          title="Fecha fin"
          value={fechaFin}
          onChange={(e) => setFechaFin(e.target.value)}
        />
        <select
          value={mes}
          disabled={Boolean(fechaInicio || fechaFin)}
          onChange={(e) => setMes(e.target.value)}
        >
          {MESES.map((m) => (
            <option key={m.value || "all"} value={m.value}>
              {m.label}
            </option>
          ))}
        </select>
        <input
          type="number"
          placeholder="Año (ej. 2026)"
          disabled={Boolean(fechaInicio || fechaFin)}
          value={anio}
          onChange={(e) => setAnio(e.target.value)}
        />
        <select value={productoId} onChange={(e) => setProductoId(e.target.value)}>
          <option value="">Todos los productos</option>
          {data?.opciones.productos.map((p) => (
            <option key={p.id} value={String(p.id)}>
              {p.nombre} ({p.codigo})
            </option>
          ))}
        </select>
        <select value={zonaId} onChange={(e) => setZonaId(e.target.value)}>
          <option value="">Todas las zonas</option>
          {data?.opciones.zonas.map((z) => (
            <option key={z.id} value={String(z.id)}>
              {z.name}
            </option>
          ))}
        </select>
        <select value={vendedorId} onChange={(e) => setVendedorId(e.target.value)}>
          <option value="">Todos los vendedores</option>
          <option value="sin_vendedor">Sin vendedor</option>
          {data?.opciones.vendedores.map((v) => (
            <option key={v.id} value={String(v.id)}>
              {v.full_name}
            </option>
          ))}
        </select>
        <select value={categoria} onChange={(e) => setCategoria(e.target.value)}>
          <option value="">Todas las categorías</option>
          {data?.opciones.categorias.map((c) => (
            <option key={c.value} value={String(c.value)}>
              {c.label}
            </option>
          ))}
        </select>
        <select value={orden} onChange={(e) => setOrden(e.target.value as "monto" | "cantidad" | "frecuencia")}>
          <option value="monto">Ordenar por monto</option>
          <option value="cantidad">Ordenar por cantidad</option>
          <option value="frecuencia">Ordenar por frecuencia</option>
        </select>
        <input
          type="number"
          min="0"
          step="1"
          placeholder="Mín. cantidad"
          value={minCantidad}
          onChange={(e) => setMinCantidad(e.target.value)}
        />
        <input
          type="number"
          min="0"
          step="1"
          placeholder="Mín. monto (L)"
          value={minMonto}
          onChange={(e) => setMinMonto(e.target.value)}
        />
      </div>

      {error ? <p className="error">{error}</p> : null}

      {/* Tarjetas KPI */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
          gap: "0.85rem",
          marginBottom: "1rem",
        }}
      >
        <div className="panel" style={{ padding: "0.85rem" }}>
          <p className="eyebrow" style={{ marginBottom: "0.2rem" }}>Total vendido</p>
          <strong style={{ fontSize: "1.35rem" }}>{formatLempiras(resumen?.total_vendido ?? 0)}</strong>
          <p style={{ margin: "0.25rem 0 0", fontSize: "0.82rem", opacity: 0.75 }}>
            {resumen?.total_clientes ?? 0} cliente(s) · {resumen?.total_facturas ?? 0} factura(s)
          </p>
        </div>

        <div className="panel" style={{ padding: "0.85rem" }}>
          <p className="eyebrow" style={{ marginBottom: "0.2rem" }}>Total unidades</p>
          <strong style={{ fontSize: "1.35rem" }}>{Number(resumen?.total_unidades ?? 0).toLocaleString("es-HN")}</strong>
          <p style={{ margin: "0.25rem 0 0", fontSize: "0.82rem", opacity: 0.75 }}>
            Descuentos: {formatLempiras(resumen?.total_descuentos ?? 0)}
          </p>
        </div>

        <div className="panel" style={{ padding: "0.85rem" }}>
          <p className="eyebrow" style={{ marginBottom: "0.2rem" }}>Cliente #1</p>
          <strong style={{ fontSize: "1.1rem" }}>{resumen?.cliente_numero_1?.nombre ?? "—"}</strong>
          <p style={{ margin: "0.25rem 0 0", fontSize: "0.82rem", opacity: 0.75 }}>
            {resumen?.cliente_numero_1
              ? `${formatLempiras(resumen.cliente_numero_1.monto_total)} · ${resumen.cliente_numero_1.numero_facturas} fact.`
              : "Sin compras en el filtro"}
          </p>
        </div>

        <div className="panel" style={{ padding: "0.85rem" }}>
          <p className="eyebrow" style={{ marginBottom: "0.2rem" }}>Producto #1</p>
          <strong style={{ fontSize: "1.1rem" }}>{resumen?.producto_numero_1?.nombre ?? "—"}</strong>
          <p style={{ margin: "0.25rem 0 0", fontSize: "0.82rem", opacity: 0.75 }}>
            {resumen?.producto_numero_1
              ? `${Number(resumen.producto_numero_1.cantidad).toLocaleString("es-HN")} u · ${formatLempiras(resumen.producto_numero_1.monto)}`
              : "Sin productos en el filtro"}
          </p>
        </div>
      </div>

      {/* Tabla Ranking */}
      {loading ? (
        <p>Calculando ranking de clientes…</p>
      ) : (
        <div className="table-wrap table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Cliente</th>
                <th>Zona / Vendedor</th>
                <th>Monto total</th>
                <th>Cantidad</th>
                <th>Facturas</th>
                <th>Ticket prom.</th>
                <th>Producto estrella</th>
                <th>Descuentos</th>
                <th>Última compra</th>
              </tr>
            </thead>
            <tbody>
              {!data?.ranking.length ? (
                <tr>
                  <td colSpan={10} style={{ textAlign: "center", padding: "1.25rem" }}>
                    No se encontraron compras de clientes con los filtros seleccionados.
                  </td>
                </tr>
              ) : (
                data.ranking.map((r) => (
                  <tr
                    key={r.cliente_id}
                    onClick={() => setSelectedCliente(r)}
                    style={{ cursor: "pointer" }}
                    title="Clic para ver desglose de productos comprados"
                  >
                    <td>
                      <strong>#{r.posicion}</strong>
                    </td>
                    <td>
                      <strong>{r.nombre}</strong>
                      <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>
                        {r.codigo} · {r.categoria_label}
                      </div>
                    </td>
                    <td>
                      <div>{r.zona_label || r.zona || "—"}</div>
                      <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>{r.vendedor_nombre}</div>
                    </td>
                    <td>
                      <strong>{formatLempiras(r.monto_total)}</strong>
                    </td>
                    <td>{Number(r.cantidad_total).toLocaleString("es-HN")}</td>
                    <td>{r.numero_facturas}</td>
                    <td>{formatLempiras(r.ticket_promedio)}</td>
                    <td>
                      {r.producto_estrella ? (
                        <div>
                          <strong>{r.producto_estrella.nombre}</strong>
                          <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>
                            {Number(r.producto_estrella.cantidad).toLocaleString("es-HN")} u ·{" "}
                            {formatLempiras(r.producto_estrella.monto)}
                          </div>
                        </div>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>{formatLempiras(r.descuentos_acumulados)}</td>
                    <td>{formatFecha(r.ultima_compra)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* Modal desglose de productos del cliente */}
      <Modal
        open={Boolean(selectedCliente)}
        onClose={() => setSelectedCliente(null)}
        title={selectedCliente ? `Productos comprados — ${selectedCliente.nombre}` : ""}
      >
        {selectedCliente ? (
          <div style={{ display: "grid", gap: "0.85rem" }}>
            <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", fontSize: "0.9rem" }}>
              <div><strong>Ranking:</strong> #{selectedCliente.posicion}</div>
              <div><strong>Monto total:</strong> {formatLempiras(selectedCliente.monto_total)}</div>
              <div><strong>Facturas:</strong> {selectedCliente.numero_facturas}</div>
              <div><strong>Ticket promedio:</strong> {formatLempiras(selectedCliente.ticket_promedio)}</div>
            </div>
            <div className="table-wrap table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Código</th>
                    <th>Producto</th>
                    <th>Cantidad</th>
                    <th>Monto</th>
                    <th>Descuentos</th>
                    <th>Facturas</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedCliente.productos_comprados.map((p, idx) => (
                    <tr key={`${p.producto_id ?? "p"}-${idx}`}>
                      <td>{p.codigo || "—"}</td>
                      <td><strong>{p.nombre}</strong></td>
                      <td>{Number(p.cantidad).toLocaleString("es-HN")}</td>
                      <td><strong>{formatLempiras(p.monto)}</strong></td>
                      <td>{formatLempiras(p.descuentos)}</td>
                      <td>{p.numero_facturas}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </Modal>
    </section>
  )
}
