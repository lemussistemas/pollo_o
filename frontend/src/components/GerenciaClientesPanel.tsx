import { useCallback, useEffect, useState } from "react"
import { ApiError, api } from "../api.ts"
import { formatLempiras } from "./GerenciaResumenEjecutivo.tsx"

type GerenciaClienteRow = {
  id: number
  codigo: string
  nombre: string
  telefono: string
  zona: string
  zona_label: string
  vendedor_id: number | null
  vendedor_nombre: string
  categoria_precio: number
  categoria_label: string
  activo_en_mes: boolean
  monto_comprado: string
  frecuencia_compra: number
  descuentos_otorgados: string
  ultima_compra: string | null
  precios_especiales_activos: number
  tiene_gps: boolean
}

type InactividadRecienteItem = {
  id: number
  cliente_id: number
  cliente_codigo: string
  cliente_nombre: string
  motivo: string
  detalle: string
  categoria_anterior: number | null
  categoria_nueva: number | null
  descuentos_desactivados: number
  creado_en: string
}

type GerenciaClientesPayload = {
  filtros: {
    mes: number
    anio: number
    zona: string
    vendedor_id: string
    categoria: string
  }
  kpis: {
    total_clientes: number
    clientes_activos_mes: number
    clientes_inactivos_mes: number
    monto_total_mes: string
    descuentos_otorgados_mes: string
    total_compras_mes: number
    frecuencia_promedio: number
  }
  clientes: GerenciaClienteRow[]
  inactividad_reciente: InactividadRecienteItem[]
  opciones: {
    zonas: { code: string; name: string }[]
    vendedores: { id: number; full_name: string }[]
    categorias: { value: number; label: string }[]
  }
}

const MESES = [
  { value: 1, label: "Enero" },
  { value: 2, label: "Febrero" },
  { value: 3, label: "Marzo" },
  { value: 4, label: "Abril" },
  { value: 5, label: "Mayo" },
  { value: 6, label: "Junio" },
  { value: 7, label: "Julio" },
  { value: 8, label: "Agosto" },
  { value: 9, label: "Septiembre" },
  { value: 10, label: "Octubre" },
  { value: 11, label: "Noviembre" },
  { value: 12, label: "Diciembre" },
]

export function GerenciaClientesPanel() {
  const now = new Date()
  const [mes, setMes] = useState(now.getMonth() + 1)
  const [anio, setAnio] = useState(now.getFullYear())
  const [zona, setZona] = useState("")
  const [vendedorId, setVendedorId] = useState("")
  const [categoria, setCategoria] = useState("")
  const [data, setData] = useState<GerenciaClientesPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")

  const loadPanel = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const qs = new URLSearchParams({
        mes: String(mes),
        anio: String(anio),
      })
      if (zona) qs.set("zona", zona)
      if (vendedorId) qs.set("vendedor_id", vendedorId)
      if (categoria) qs.set("categoria", categoria)
      const res = await api<GerenciaClientesPayload>(`/api/gerencia/clientes/?${qs}`)
      setData(res)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el panel de clientes.")
    } finally {
      setLoading(false)
    }
  }, [mes, anio, zona, vendedorId, categoria])

  useEffect(() => {
    loadPanel()
  }, [loadPanel])

  const kpis = data?.kpis
  const aniosDisponibles = [now.getFullYear() - 1, now.getFullYear(), now.getFullYear() + 1]

  return (
    <section className="panel stack" style={{ gap: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <h2 style={{ margin: 0 }}>Panel de Clientes (Mensual)</h2>
          <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.85rem" }}>
            Actividad mensual, monto comprado, frecuencia, descuentos otorgados y categoría actual
          </p>
        </div>
        <button type="button" className="secondary" onClick={loadPanel} disabled={loading}>
          {loading ? "Actualizando…" : "Actualizar"}
        </button>
      </div>

      <div className="filters">
        <label>
          Mes
          <select value={mes} onChange={(e) => setMes(Number(e.target.value))}>
            {MESES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Año
          <select value={anio} onChange={(e) => setAnio(Number(e.target.value))}>
            {aniosDisponibles.map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
        </label>
        <label>
          Zona
          <select value={zona} onChange={(e) => setZona(e.target.value)}>
            <option value="">Todas</option>
            {(data?.opciones.zonas ?? []).map((z) => (
              <option key={z.code} value={z.code}>
                {z.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Vendedor
          <select value={vendedorId} onChange={(e) => setVendedorId(e.target.value)}>
            <option value="">Todos</option>
            <option value="sin_vendedor">Sin vendedor</option>
            {(data?.opciones.vendedores ?? []).map((v) => (
              <option key={v.id} value={String(v.id)}>
                {v.full_name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Categoría
          <select value={categoria} onChange={(e) => setCategoria(e.target.value)}>
            <option value="">Todas</option>
            {(data?.opciones.categorias ?? []).map((c) => (
              <option key={c.value} value={String(c.value)}>
                {c.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <p className="error">{error}</p>}

      {kpis && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
            gap: "0.85rem",
          }}
        >
          <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>Clientes Activos (Mes)</div>
            <div style={{ fontSize: "1.55rem", fontWeight: 700, color: "var(--alert-success-amount)", marginTop: "0.25rem" }}>
              {kpis.clientes_activos_mes}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>de {kpis.total_clientes} cliente(s)</div>
          </div>
          <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>Clientes Inactivos (Mes)</div>
            <div style={{ fontSize: "1.55rem", fontWeight: 700, color: "var(--alert-danger-text)", marginTop: "0.25rem" }}>
              {kpis.clientes_inactivos_mes}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>sin compras en el mes</div>
          </div>
          <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>Monto Comprado</div>
            <div style={{ fontSize: "1.55rem", fontWeight: 700, color: "var(--text-primary)", marginTop: "0.25rem" }}>
              {formatLempiras(kpis.monto_total_mes)}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>{kpis.total_compras_mes} compra(s)</div>
          </div>
          <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>Frecuencia Promedio</div>
            <div style={{ fontSize: "1.55rem", fontWeight: 700, color: "var(--text-accent-blue)", marginTop: "0.25rem" }}>
              {kpis.frecuencia_promedio}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>compras / cliente activo</div>
          </div>
          <div style={{ padding: "0.85rem 1rem", borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--bg-card-subtle)" }}>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>Descuentos Otorgados</div>
            <div style={{ fontSize: "1.55rem", fontWeight: 700, color: "var(--text-accent-purple)", marginTop: "0.25rem" }}>
              {formatLempiras(kpis.descuentos_otorgados_mes)}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>en el mes seleccionado</div>
          </div>
        </div>
      )}

      {(data?.inactividad_reciente ?? []).length > 0 && (
        <div
          style={{
            padding: "0.8rem 1rem",
            borderRadius: 10,
            border: "1px solid var(--alert-warning-border)",
            background: "var(--alert-warning-bg)",
          }}
        >
          <strong style={{ color: "var(--alert-warning-text)", display: "block", marginBottom: "0.35rem" }}>
            Avisos de inactividad (&gt; 1 mes sin compras — regreso automático a Cat 1)
          </strong>
          <ul style={{ margin: 0, paddingLeft: "1.2rem", fontSize: "0.85rem", color: "var(--alert-warning-body)" }}>
            {data!.inactividad_reciente.slice(0, 5).map((item) => (
              <li key={item.id}>
                <strong>{item.cliente_codigo} {item.cliente_nombre}</strong>: {item.detalle}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Cliente</th>
              <th>Zona</th>
              <th>Vendedor</th>
              <th>Categoría</th>
              <th>Estado Mes</th>
              <th>Monto Comprado</th>
              <th>Frecuencia</th>
              <th>Descuentos</th>
              <th>Última Compra</th>
            </tr>
          </thead>
          <tbody>
            {(data?.clientes ?? []).length === 0 ? (
              <tr>
                <td colSpan={9} className="muted" style={{ textAlign: "center", padding: "1.5rem" }}>
                  No hay clientes para los filtros seleccionados.
                </td>
              </tr>
            ) : (
              (data?.clientes ?? []).map((c) => (
                <tr key={c.id}>
                  <td>
                    <strong>{c.nombre}</strong>
                    <div className="muted" style={{ fontSize: "0.78rem" }}>{c.codigo}</div>
                  </td>
                  <td>{c.zona_label || "—"}</td>
                  <td>{c.vendedor_nombre || "Sin vendedor"}</td>
                  <td>
                    <span className="pill">{c.categoria_label}</span>
                  </td>
                  <td>
                    <span
                      className="pill"
                      style={{
                        background: c.activo_en_mes ? "var(--badge-success-bg)" : "var(--badge-danger-pill-bg)",
                        color: c.activo_en_mes ? "var(--badge-success-text)" : "var(--badge-danger-text)",
                      }}
                    >
                      {c.activo_en_mes ? "Activo" : "Inactivo"}
                    </span>
                  </td>
                  <td>{formatLempiras(c.monto_comprado)}</td>
                  <td>{c.frecuencia_compra}</td>
                  <td>{formatLempiras(c.descuentos_otorgados)}</td>
                  <td>{c.ultima_compra || "Sin compras"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
