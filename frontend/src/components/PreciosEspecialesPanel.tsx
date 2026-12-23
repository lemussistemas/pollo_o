import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react"
import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { SearchableSelect } from "./SearchableSelect.tsx"
import { SmartNumberInput } from "./SmartNumberInput.tsx"
import type { Cliente, Paginated, PrecioEspecialCliente, Producto } from "../types.ts"

function money(val: string | number | null | undefined) {
  const n = Number(val ?? 0)
  if (Number.isNaN(n)) return String(val ?? "")
  return n.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function shortDate(val: string | null | undefined) {
  if (!val) return ""
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

type SpecialListResponse = {
  count: number
  results: PrecioEspecialCliente[]
}

export function PreciosEspecialesPanel() {
  const { user } = useAuth()
  const isGerencia = Boolean(
    user?.is_admin || user?.role?.code === "admin" || user?.role?.code === "gerencia",
  )

  const [items, setItems] = useState<PrecioEspecialCliente[]>([])
  const [clientes, setClientes] = useState<Cliente[]>([])
  const [productos, setProductos] = useState<Producto[]>([])
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  // Filters
  const [q, setQ] = useState("")
  const [soloActivos, setSoloActivos] = useState<"todos" | "1" | "0">("1")

  // Form
  const [clienteId, setClienteId] = useState("")
  const [productoId, setProductoId] = useState("")
  const [precioEspecial, setPrecioEspecial] = useState("")
  const [autorizarBajoMinimo, setAutorizarBajoMinimo] = useState(false)
  const [motivoAutorizacion, setMotivoAutorizacion] = useState("")

  const loadList = useCallback(async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams()
      if (q.trim()) params.set("q", q.trim())
      if (soloActivos !== "todos") params.set("activos", soloActivos)
      const data = await api<SpecialListResponse>(
        `/api/productos/precios-especiales/${params.toString() ? `?${params.toString()}` : ""}`,
      )
      setItems(data.results || [])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron cargar los precios especiales.")
    } finally {
      setLoading(false)
    }
  }, [q, soloActivos])

  const loadCatalogs = useCallback(async () => {
    try {
      const [cliRes, prodRes] = await Promise.all([
        api<Paginated<Cliente>>("/api/clientes/?page_size=200"),
        api<Paginated<Producto>>("/api/productos/?activos=1&page_size=200"),
      ])
      setClientes(cliRes.results || [])
      setProductos(prodRes.results || [])
    } catch {
      // Non-blocking
    }
  }, [])

  useEffect(() => {
    void loadList()
  }, [loadList])

  useEffect(() => {
    if (isGerencia) {
      void loadCatalogs()
    }
  }, [isGerencia, loadCatalogs])

  const selectedProduct = useMemo(
    () => productos.find((p) => String(p.id) === productoId) || null,
    [productos, productoId],
  )

  const selectedPiso = useMemo(() => {
    if (!selectedProduct) return 0
    return Number(
      selectedProduct.precio_minimo_ganancia_efectivo ||
        selectedProduct.precio_piso ||
        selectedProduct.precio_minimo ||
        selectedProduct.precio_base ||
        0,
    )
  }, [selectedProduct])

  const isBelowMin = useMemo(() => {
    const val = Number(precioEspecial)
    return Boolean(selectedProduct && val > 0 && selectedPiso > 0 && val < selectedPiso)
  }, [selectedProduct, precioEspecial, selectedPiso])

  const clienteOptions = useMemo(
    () =>
      clientes.map((c) => ({
        value: String(c.id),
        label: `${c.codigo ? `${c.codigo} · ` : ""}${c.nombre}`,
      })),
    [clientes],
  )

  const productoOptions = useMemo(
    () =>
      productos.map((p) => {
        const piso = p.precio_piso || p.precio_base
        return {
          value: String(p.id),
          label: `${p.codigo ? `${p.codigo} · ` : ""}${p.nombre} (Base: ${money(p.precio_base)} · Mín: ${money(piso)})`,
        }
      }),
    [productos],
  )

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    if (!clienteId) {
      setError("Selecciona un cliente.")
      return
    }
    if (!productoId) {
      setError("Selecciona un producto.")
      return
    }
    if (!precioEspecial.trim() || Number(precioEspecial) <= 0) {
      setError("Ingresa un precio especial mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const resp = await api<PrecioEspecialCliente & { alerta_precio_bajo_minimo?: { mensaje: string } }>(
        "/api/productos/precios-especiales/",
        {
          method: "POST",
          body: JSON.stringify({
            cliente_id: Number(clienteId),
            producto_id: Number(productoId),
            precio_especial: precioEspecial,
            activo: true,
            autorizar_bajo_minimo: isBelowMin ? autorizarBajoMinimo : false,
            motivo_autorizacion: isBelowMin ? motivoAutorizacion.trim() : "",
          }),
        },
      )
      setSuccess(
        resp.alerta_precio_bajo_minimo
          ? `Precio especial guardado. ALERTA GERENCIA: ${resp.alerta_precio_bajo_minimo.mensaje}`
          : "Precio especial guardado y sincronizado para vendedores.",
      )
      setPrecioEspecial("")
      setAutorizarBajoMinimo(false)
      setMotivoAutorizacion("")
      await loadList()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar el precio especial.")
    } finally {
      setSaving(false)
    }
  }

  async function onToggleActive(item: PrecioEspecialCliente) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api<PrecioEspecialCliente>(`/api/productos/precios-especiales/${item.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ activo: !item.activo }),
      })
      setSuccess(
        item.activo
          ? `Precio especial de ${item.producto_nombre} para ${item.cliente_nombre} desactivado.`
          : `Precio especial de ${item.producto_nombre} para ${item.cliente_nombre} reactivado.`,
      )
      await loadList()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar el estado.")
    } finally {
      setSaving(false)
    }
  }

  async function onDelete(item: PrecioEspecialCliente) {
    if (!window.confirm(`¿Eliminar el precio especial de ${item.producto_nombre} para ${item.cliente_nombre}?`)) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/productos/precios-especiales/${item.id}/`, { method: "DELETE" })
      setSuccess("Precio especial eliminado.")
      await loadList()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo eliminar el precio especial.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="stack">
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {isGerencia ? (
        <section className="panel stack">
          <div>
            <h2 style={{ margin: 0 }}>Asignar precio especial por cliente (Vendedores)</h2>
            <p className="perm-help" style={{ marginTop: "0.25rem" }}>
              Solo Gerencia y Administración pueden crear, editar o desactivar precios especiales. Estos precios se sincronizan automáticamente con la app móvil de vendedores.
            </p>
          </div>

          <form className="stack" onSubmit={onSubmit} noValidate>
            <div className="filter-grid">
              <label>
                Cliente *
                <SearchableSelect
                  options={clienteOptions}
                  value={clienteId}
                  onChange={setClienteId}
                  placeholder="Seleccionar cliente…"
                  searchPlaceholder="Buscar por código o nombre…"
                />
              </label>
              <label>
                Producto *
                <SearchableSelect
                  options={productoOptions}
                  value={productoId}
                  onChange={(val) => {
                    setProductoId(val)
                    setAutorizarBajoMinimo(false)
                    setMotivoAutorizacion("")
                  }}
                  placeholder="Seleccionar producto…"
                  searchPlaceholder="Buscar por código o nombre…"
                />
              </label>
              <label>
                Precio especial (L) *
                <SmartNumberInput
                  decimals={2}
                  min={0.01}
                  value={precioEspecial}
                  onChange={setPrecioEspecial}
                  placeholder="0.00"
                  required
                />
                {selectedProduct ? (
                  <span className="perm-help">
                    Lista: {money(selectedProduct.precio_base)} · Mínimo: {money(selectedPiso)}
                  </span>
                ) : null}
              </label>
            </div>

            {isBelowMin ? (
              <div
                style={{
                  padding: "0.75rem",
                  borderRadius: 8,
                  background: "#fef3c7",
                  border: "1px solid #f59e0b",
                }}
              >
                <p style={{ margin: "0 0 0.5rem", fontWeight: 600, color: "#92400e" }}>
                  Atención: El precio ingresado ({money(precioEspecial)}) está por debajo del precio mínimo del producto ({money(selectedPiso)}).
                </p>
                <div className="filter-grid">
                  <label style={{ display: "flex", flexDirection: "row", alignItems: "center", gap: "0.5rem" }}>
                    <input
                      type="checkbox"
                      checked={autorizarBajoMinimo}
                      onChange={(e) => setAutorizarBajoMinimo(e.target.checked)}
                    />
                    <span>Autorizar explícitamente bajo mínimo (Gerencia)</span>
                  </label>
                  {autorizarBajoMinimo ? (
                    <label>
                      Motivo de autorización
                      <input
                        value={motivoAutorizacion}
                        onChange={(e) => setMotivoAutorizacion(e.target.value)}
                        placeholder="Ej. Acuerdo por volumen mensual"
                      />
                    </label>
                  ) : null}
                </div>
              </div>
            ) : null}

            <div className="actions">
              <button
                type="submit"
                className="button"
                disabled={saving || !clienteId || !productoId || !precioEspecial || (isBelowMin && !autorizarBajoMinimo)}
              >
                {saving ? "Guardando…" : "Guardar precio especial"}
              </button>
            </div>
          </form>
        </section>
      ) : (
        <section className="panel">
          <p className="perm-help" style={{ margin: 0 }}>
            Vista de solo lectura. Solo Gerencia o Administración pueden crear, editar o desactivar precios especiales por cliente.
          </p>
        </section>
      )}

      <section className="panel stack">
        <div className="actions" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
          <h2 style={{ margin: 0 }}>Listado de precios especiales ({items.length})</h2>
          <div className="actions" style={{ gap: "0.5rem" }}>
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Buscar cliente o producto…"
              style={{ minWidth: 220 }}
            />
            <select
              value={soloActivos}
              onChange={(e) => setSoloActivos(e.target.value as "todos" | "1" | "0")}
            >
              <option value="1">Solo activos</option>
              <option value="0">Solo inactivos</option>
              <option value="todos">Todos</option>
            </select>
          </div>
        </div>

        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Cliente</th>
                <th>Producto</th>
                <th className="num">Precio Lista</th>
                <th className="num">Precio Mínimo</th>
                <th className="num">Precio Especial</th>
                <th className="num">Desc.</th>
                <th>Estado</th>
                <th>Actualizado por</th>
                {isGerencia ? <th>Acciones</th> : null}
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={isGerencia ? 9 : 8} className="muted">
                    Cargando precios especiales…
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={isGerencia ? 9 : 8} className="muted">
                    No hay precios especiales registrados con los filtros actuales.
                  </td>
                </tr>
              ) : (
                items.map((item) => {
                  const base = Number(item.precio_base) || 0
                  const esp = Number(item.precio_especial) || 0
                  const descPct = base > 0 && esp < base ? (((base - esp) / base) * 100).toFixed(1) : "0.0"
                  return (
                    <tr key={item.id}>
                      <td>
                        <strong>{item.cliente_nombre}</strong>
                        {item.cliente_codigo ? <div className="perm-help code-mono">{item.cliente_codigo}</div> : null}
                      </td>
                      <td>
                        <strong>{item.producto_nombre}</strong>
                        {item.producto_codigo ? <div className="perm-help code-mono">{item.producto_codigo}</div> : null}
                      </td>
                      <td className="num muted">{money(item.precio_base)}</td>
                      <td className="num muted">{money(item.precio_minimo)}</td>
                      <td className="num">
                        <strong>{money(item.precio_especial)}</strong>
                        {item.autorizado_bajo_minimo ? (
                          <div>
                            <span
                              className="badge-pill badge-warn"
                              title={item.motivo_autorizacion || "Autorizado por Gerencia bajo mínimo"}
                            >
                              Bajo mínimo (Gerencia)
                            </span>
                          </div>
                        ) : null}
                      </td>
                      <td className="num">{descPct}%</td>
                      <td>
                        <span className={item.activo ? "badge-pill badge-ok" : "badge-pill badge-muted"}>
                          {item.activo ? "Activo" : "Inactivo"}
                        </span>
                      </td>
                      <td>
                        <div>{item.actualizado_por_nombre || "—"}</div>
                        <div className="perm-help">{shortDate(item.actualizado_en)}</div>
                      </td>
                      {isGerencia ? (
                        <td>
                          <div className="actions">
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onToggleActive(item)}
                            >
                              {item.activo ? "Desactivar" : "Activar"}
                            </button>
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onDelete(item)}
                            >
                              Eliminar
                            </button>
                          </div>
                        </td>
                      ) : null}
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
