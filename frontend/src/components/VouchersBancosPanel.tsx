import { useCallback, useEffect, useState } from "react"
import { api } from "../api.ts"
import { BANCOS_HONDURAS, nombreBanco, nombreTipoPago } from "../constants/bancos.ts"

type VoucherItem = {
  id: number
  fecha: string
  factura_id?: number
  factura_codigo?: string
  cliente_nombre?: string
  compra_id?: number
  compra_codigo?: string
  proveedor_nombre?: string
  tipo: string
  banco: string
  cuenta_bancaria_nombre?: string
  numero_recibo?: string
  numero_cheque?: string
  banco_emisor_cheque?: string
  referencia: string
  monto: string
  estado_conciliacion: "pendiente" | "conciliado" | "observado"
  comprobante_url: string | null
}

type Props = {
  mode: "clientes" | "proveedores"
  title: string
}

export function VouchersBancosPanel({ mode, title }: Props) {
  const [items, setItems] = useState<VoucherItem[]>([])
  const [loading, setLoading] = useState(false)
  const [fechaDesde, setFechaDesde] = useState("")
  const [fechaHasta, setFechaHasta] = useState("")
  const [banco, setBanco] = useState("")
  const [error, setError] = useState("")

  const endpoint = mode === "clientes" ? "/api/caja/vouchers-clientes/" : "/api/caja/vouchers-proveedores/"

  const load = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const params = new URLSearchParams()
      if (fechaDesde) params.set("fecha_desde", fechaDesde)
      if (fechaHasta) params.set("fecha_hasta", fechaHasta)
      if (banco) params.set("banco", banco)
      const qs = params.toString()
      const res = await api<{ items: VoucherItem[] }>(`${endpoint}${qs ? `?${qs}` : ""}`)
      setItems(res.items || [])
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudieron cargar los comprobantes.")
    } finally {
      setLoading(false)
    }
  }, [endpoint, fechaDesde, fechaHasta, banco])

  useEffect(() => {
    void load()
  }, [load])

  async function updateEstado(id: number, estado_conciliacion: string) {
    setError("")
    try {
      await api(`${endpoint}${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ estado_conciliacion }),
      })
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo actualizar el estado.")
    }
  }

  async function uploadComprobante(id: number, file: File) {
    setError("")
    try {
      const form = new FormData()
      form.append("comprobante", file)
      await api(`${endpoint}${id}/`, {
        method: "PATCH",
        body: form,
      })
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al subir comprobante.")
    }
  }

  return (
    <section className="panel" style={{ marginTop: "1rem" }}>
      <div className="page-head" style={{ marginBottom: "0.75rem" }}>
        <h3 style={{ margin: 0 }}>{title}</h3>
        <button type="button" className="button button-quiet" onClick={() => void load()} disabled={loading}>
          {loading ? "Cargando..." : "Actualizar"}
        </button>
      </div>

      <div className="filter-grid" style={{ marginBottom: "0.75rem" }}>
        <label>
          Desde
          <input type="date" value={fechaDesde} onChange={(e) => setFechaDesde(e.target.value)} />
        </label>
        <label>
          Hasta
          <input type="date" value={fechaHasta} onChange={(e) => setFechaHasta(e.target.value)} />
        </label>
        <label>
          Banco
          <select value={banco} onChange={(e) => setBanco(e.target.value)}>
            <option value="">Todos los bancos</option>
            {BANCOS_HONDURAS.map((b) => (
              <option key={b.code} value={b.code}>
                {b.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Fecha</th>
              <th>{mode === "clientes" ? "Factura / Cliente" : "Compra / Proveedor"}</th>
              <th>Tipo</th>
              <th>Banco</th>
              <th>Referencia</th>
              <th>Monto</th>
              <th>Conciliación</th>
              <th>Comprobante</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={8} className="muted">
                  Sin registros para los filtros seleccionados.
                </td>
              </tr>
            ) : (
              items.map((item) => (
                <tr key={item.id}>
                  <td>{item.fecha}</td>
                  <td>
                    <strong>{mode === "clientes" ? item.factura_codigo : item.compra_codigo}</strong>
                    <div className="muted" style={{ fontSize: "0.82rem" }}>
                      {mode === "clientes" ? item.cliente_nombre : item.proveedor_nombre}
                    </div>
                  </td>
                  <td>
                    <div>{nombreTipoPago(item.tipo)}</div>
                    {item.numero_recibo ? (
                      <div className="code-mono" style={{ fontSize: "0.78rem" }}>
                        {item.numero_recibo}
                      </div>
                    ) : null}
                  </td>
                  <td>
                    <div>{item.cuenta_bancaria_nombre || nombreBanco(item.banco)}</div>
                    {item.numero_cheque ? (
                      <div className="muted" style={{ fontSize: "0.78rem" }}>
                        Chq #{item.numero_cheque}
                        {item.banco_emisor_cheque ? ` (${item.banco_emisor_cheque})` : ""}
                      </div>
                    ) : null}
                  </td>
                  <td>{item.referencia || "—"}</td>
                  <td>L {Number(item.monto).toFixed(2)}</td>
                  <td>
                    <select
                      value={item.estado_conciliacion}
                      onChange={(e) => void updateEstado(item.id, e.target.value)}
                    >
                      <option value="pendiente">Pendiente</option>
                      <option value="conciliado">Conciliado</option>
                      <option value="observado">Observado</option>
                    </select>
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: "0.4rem", alignItems: "center", flexWrap: "wrap" }}>
                      {item.comprobante_url ? (
                        <a href={item.comprobante_url} target="_blank" rel="noreferrer" className="button button-quiet">
                          Ver foto
                        </a>
                      ) : null}
                      <label className="button button-quiet" style={{ cursor: "pointer", margin: 0 }}>
                        {item.comprobante_url ? "Cambiar" : "Adjuntar"}
                        <input
                          type="file"
                          accept="image/*,application/pdf"
                          style={{ display: "none" }}
                          onChange={(e) => {
                            const f = e.target.files?.[0]
                            if (f) void uploadComprobante(item.id, f)
                          }}
                        />
                      </label>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
