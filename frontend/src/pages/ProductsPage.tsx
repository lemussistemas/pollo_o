import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"
import type { Categoria, Paginated, Producto } from "../types.ts"

type NivelPrecio = {
  id: number
  nivel: number
  nombre: string
  descuento_porcentaje: string
  notas: string
}

type Opciones = {
  unidades: { code: string; sigla: string; name: string }[]
  categorias: Categoria[]
  niveles_precio: NivelPrecio[]
  resumen: {
    total: number
    confirmados: number
    pendientes_categoria: number
    en_revision: number
    sin_codigo: number
  }
  clientes?: { id: number; nombre: string; codigo: string }[]
}

type ImportPreviewRow = {
  fila: number
  codigo: string
  descripcion: string
  minima: string
  venta: string
  venta_raw: string
  existencia_actual: string
  unidad_sugerida: string
  categoria_sugerida: string
  categoria_razon: string
  accion: "crear" | "actualizar" | "duplicado" | "invalido"
  requiere_revision: boolean
  motivo_revision: string
  advertencias: string[]
  errores: string[]
}

type ImportPreview = {
  resumen: {
    total_filas: number
    a_crear: number
    a_actualizar: number
    duplicados: number
    invalidos: number
    existencias_negativas: number
    sospechosos: number
  }
  filas: ImportPreviewRow[]
  resultado?: {
    creados: number
    actualizados: number
    omitidos: number
    categorias_creadas: number
    para_revision: { codigo: string; descripcion: string; motivo: string }[]
  }
}

const EMPTY_FORM = {
  codigo: "",
  codigo_barra: "",
  nombre: "",
  categoria_id: "",
  unidad: "unidad",
  tipo_impuesto: "isv_15",
  precio_base: "0.00",
  precio_minimo: "",
  minima: "0.00",
  departamento: "",
  marca: "",
  controla_lote: false,
  usa_decimales: true,
  es_servicio: false,
  es_especial: false,
  requiere_revision: false,
  motivo_revision: "",
  activo: true,
  notas: "",
}

function money(val: string | number) {
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return n.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

export function ProductsPage() {
  const { user, can } = useAuth()
  const allowed = can("productos.ver")
  const canManage = can("productos.gestionar", "operate")
  const canPrice = can("productos.precios", "operate")
  const isGerencia = user?.role?.code === "admin" || user?.role?.code === "gerencia"

  const [tab, setTab] = useState<"catalogo" | "categorias" | "escala" | "importar">("catalogo")
  const [tierDrafts, setTierDrafts] = useState<Record<number, { nombre: string; descuento_porcentaje: string; notas: string }>>({})
  const [opciones, setOpciones] = useState<Opciones | null>(null)
  const [pageData, setPageData] = useState<Paginated<Producto> | null>(null)
  const [page, setPage] = useState(1)

  // Filters
  const [q, setQ] = useState("")
  const [catFilter, setCatFilter] = useState("")
  const [unitFilter, setUnitFilter] = useState("")
  const [confFilter, setConfFilter] = useState("")
  const [revOnly, setRevOnly] = useState(false)
  const [noCodeOnly, setNoCodeOnly] = useState(false)

  // Product editor
  const [editing, setEditing] = useState<Producto | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)

  // Customer prices panel
  const [pricingProduct, setPricingProduct] = useState<Producto | null>(null)
  const [priceClientId, setPriceClientId] = useState("")
  const [priceValue, setPriceValue] = useState("")

  // Category editor
  const [catEditId, setCatEditId] = useState<number | null>(null)
  const [catNombre, setCatNombre] = useState("")
  const [catNotas, setCatNotas] = useState("")
  const [catActiva, setCatActiva] = useState(true)
  const [catPendiente, setCatPendiente] = useState(false)

  // Excel import
  const [importFile, setImportFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [importing, setImporting] = useState(false)

  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  const loadOpciones = useCallback(async () => {
    const data = await api<Opciones>("/api/productos/opciones/")
    setOpciones(data)
    const drafts: Record<number, { nombre: string; descuento_porcentaje: string; notas: string }> = {}
    for (const n of data.niveles_precio || []) {
      drafts[n.id] = { nombre: n.nombre, descuento_porcentaje: n.descuento_porcentaje, notas: n.notas }
    }
    setTierDrafts(drafts)
  }, [])

  async function onSaveTier(tierId: number) {
    const draft = tierDrafts[tierId]
    if (!draft) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/productos/niveles-precio/${tierId}/`, {
        method: "PATCH",
        body: JSON.stringify(draft),
      })
      setSuccess("Categoría de precio actualizada correctamente.")
      await loadOpciones()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar la categoría de precio.")
    } finally {
      setSaving(false)
    }
  }

  const loadProducts = useCallback(async () => {
    const params = new URLSearchParams({ page: String(page) })
    if (q.trim()) params.set("q", q.trim())
    if (catFilter) params.set("categoria", catFilter)
    if (unitFilter) params.set("unidad", unitFilter)
    if (confFilter) params.set("confirmada", confFilter)
    if (revOnly) params.set("revision", "1")
    if (noCodeOnly) params.set("sin_codigo", "1")
    const data = await api<Paginated<Producto>>(`/api/productos/?${params.toString()}`)
    setPageData(data)
  }, [page, q, catFilter, unitFilter, confFilter, revOnly, noCodeOnly])

  useEffect(() => {
    if (!allowed) return
    void loadOpciones().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudieron cargar las opciones."),
    )
  }, [allowed, loadOpciones])

  useEffect(() => {
    if (!allowed) return
    void loadProducts().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el catálogo."),
    )
  }, [allowed, loadProducts])

  if (!allowed) return <Navigate to="/" replace />

  function openNewProduct() {
    setEditing(null)
    setForm(EMPTY_FORM)
    setShowForm(true)
    setError("")
    setSuccess("")
  }

  function openEditProduct(prod: Producto) {
    setEditing(prod)
    setForm({
      codigo: prod.codigo || "",
      codigo_barra: (prod as { codigo_barra?: string }).codigo_barra || "",
      nombre: prod.nombre,
      categoria_id: prod.categoria_id ? String(prod.categoria_id) : "",
      unidad: prod.unidad,
      tipo_impuesto: prod.tipo_impuesto || "isv_15",
      precio_base: prod.precio_base,
      precio_minimo: prod.precio_minimo ?? "",
      minima: prod.minima || "0.00",
      departamento: prod.departamento || "",
      marca: prod.marca || "",
      controla_lote: prod.controla_lote,
      usa_decimales: prod.usa_decimales,
      es_servicio: prod.es_servicio,
      es_especial: prod.es_especial,
      requiere_revision: prod.requiere_revision,
      motivo_revision: prod.motivo_revision || "",
      activo: prod.activo,
      notas: prod.notas || "",
    })
    setShowForm(true)
    setError("")
    setSuccess("")
  }

  async function onSaveProduct(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const payload = {
        ...form,
        categoria_id: form.categoria_id ? Number(form.categoria_id) : null,
        precio_minimo: form.precio_minimo.trim() === "" ? null : form.precio_minimo.trim(),
      }
      if (editing) {
        await api<Producto>(`/api/productos/${editing.id}/`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        })
        setSuccess("Producto actualizado correctamente.")
      } else {
        await api<Producto>("/api/productos/", {
          method: "POST",
          body: JSON.stringify(payload),
        })
        setSuccess("Producto registrado correctamente.")
      }
      setShowForm(false)
      setEditing(null)
      await Promise.all([loadProducts(), loadOpciones()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar el producto.")
    } finally {
      setSaving(false)
    }
  }

  async function onConfirmCategory(prod: Producto, categoriaId?: number) {
    setError("")
    setSuccess("")
    try {
      await api<Producto>(`/api/productos/${prod.id}/confirmar-categoria/`, {
        method: "POST",
        body: JSON.stringify(categoriaId ? { categoria_id: categoriaId } : {}),
      })
      setSuccess(`Categoría confirmada para ${prod.nombre}.`)
      await Promise.all([loadProducts(), loadOpciones()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo confirmar la categoría.")
    }
  }

  async function onSaveCustomerPrice(event: FormEvent) {
    event.preventDefault()
    if (!pricingProduct) return
    setSaving(true)
    setError("")
    try {
      const updated = await api<Producto>(`/api/productos/${pricingProduct.id}/precios/`, {
        method: "POST",
        body: JSON.stringify({ cliente_id: Number(priceClientId), precio: priceValue }),
      })
      setPricingProduct(updated)
      setPriceClientId("")
      setPriceValue("")
      await loadProducts()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar el precio.")
    } finally {
      setSaving(false)
    }
  }

  async function onDeleteCustomerPrice(prodId: number, priceId: number) {
    setError("")
    try {
      const updated = await api<Producto>(`/api/productos/${prodId}/precios/${priceId}/`, {
        method: "DELETE",
      })
      setPricingProduct(updated)
      await loadProducts()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo quitar el precio.")
    }
  }

  async function onSaveCategory(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const payload = {
        nombre: catNombre,
        notas: catNotas,
        activa: catActiva,
        pendiente_revision: catPendiente,
      }
      if (catEditId) {
        await api<Categoria>(`/api/productos/categorias/${catEditId}/`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        })
        setSuccess("Categoría actualizada.")
      } else {
        await api<Categoria>("/api/productos/categorias/", {
          method: "POST",
          body: JSON.stringify(payload),
        })
        setSuccess("Categoría creada.")
      }
      setCatEditId(null)
      setCatNombre("")
      setCatNotas("")
      setCatActiva(true)
      setCatPendiente(false)
      await Promise.all([loadOpciones(), loadProducts()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar la categoría.")
    } finally {
      setSaving(false)
    }
  }

  async function onToggleCategoryActive(cat: Categoria) {
    setError("")
    try {
      await api<Categoria>(`/api/productos/categorias/${cat.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ activa: !cat.activa }),
      })
      await loadOpciones()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar la categoría.")
    }
  }

  async function onPreviewImport() {
    if (!importFile) return
    setImporting(true)
    setError("")
    setSuccess("")
    try {
      const fd = new FormData()
      fd.append("archivo", importFile)
      const data = await api<ImportPreview>("/api/productos/importar/vista-previa/", {
        method: "POST",
        body: fd,
      })
      setPreview(data)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo analizar el archivo.")
    } finally {
      setImporting(false)
    }
  }

  async function onConfirmImport() {
    if (!importFile) return
    setImporting(true)
    setError("")
    setSuccess("")
    try {
      const fd = new FormData()
      fd.append("archivo", importFile)
      const data = await api<ImportPreview>("/api/productos/importar/confirmar/", {
        method: "POST",
        body: fd,
      })
      setPreview(data)
      if (data.resultado) {
        setSuccess(
          `Importación completada: ${data.resultado.creados} creados, ${data.resultado.actualizados} actualizados, ${data.resultado.omitidos} omitidos.`,
        )
      }
      await Promise.all([loadOpciones(), loadProducts()])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo completar la importación.")
    } finally {
      setImporting(false)
    }
  }

  const resumen = opciones?.resumen

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Catálogo comercial · Depósito Olanchito</p>
          <h1>Productos y categorías</h1>
          <p className="lede">
            Códigos exactos de artículo (con ceros iniciales), unidades (UN) y libras (LB), categorías confirmadas e importación segura desde Excel.
          </p>
        </div>
        {canManage && tab === "catalogo" ? (
          <button type="button" className="button" onClick={openNewProduct}>
            + Nuevo artículo
          </button>
        ) : null}
      </header>

      {resumen ? (
        <section className="kpi-strip">
          <div className="kpi-box">
            <p className="kpi-label">Total artículos</p>
            <p className="kpi-value">{resumen.total}</p>
          </div>
          <div className="kpi-box">
            <p className="kpi-label">Categoría confirmada</p>
            <p className="kpi-value">{resumen.confirmados}</p>
          </div>
          <div className="kpi-box kpi-gold">
            <p className="kpi-label">Pendientes de categoría</p>
            <p className="kpi-value">{resumen.pendientes_categoria}</p>
          </div>
          <div className="kpi-box kpi-red">
            <p className="kpi-label">En revisión</p>
            <p className="kpi-value">{resumen.en_revision}</p>
          </div>
          <div className="kpi-box">
            <p className="kpi-label">Sin código asignado</p>
            <p className="kpi-value">{resumen.sin_codigo}</p>
          </div>
        </section>
      ) : null}

      <nav className="account-tabs" aria-label="Secciones de productos">
        <button type="button" className={tab === "catalogo" ? "active" : ""} onClick={() => setTab("catalogo")}>
          Catálogo ({resumen?.total ?? 0})
        </button>
        <button type="button" className={tab === "categorias" ? "active" : ""} onClick={() => setTab("categorias")}>
          Categorías ({opciones?.categorias.length ?? 0})
        </button>
        {isGerencia ? (
          <button type="button" className={tab === "escala" ? "active" : ""} onClick={() => setTab("escala")}>
            Escala de precios (1–5)
          </button>
        ) : null}
        {canManage ? (
          <button type="button" className={tab === "importar" ? "active" : ""} onClick={() => setTab("importar")}>
            Importar Excel
          </button>
        ) : null}
      </nav>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {tab === "catalogo" ? (
        <div className="stack">
          <Modal
            open={showForm && canManage}
            onClose={() => setShowForm(false)}
            title={editing ? `Editar artículo: ${editing.nombre}` : "Ingreso de artículo nuevo"}
            maxWidthClass="max-w-3xl"
          >
            <form className="stack" onSubmit={onSaveProduct}>
                <div className="filter-grid">
                  <label>
                    Código exacto (dejar en blanco si aún no tiene)
                    <input
                      value={form.codigo}
                      onChange={(e) => setForm({ ...form, codigo: e.target.value })}
                      placeholder="Ej. 0112, 1001, 30000446"
                    />
                  </label>
                  <label>
                    Código de barras
                    <input
                      value={form.codigo_barra}
                      onChange={(e) => setForm({ ...form, codigo_barra: e.target.value })}
                      placeholder="Escanea o escribe..."
                    />
                  </label>
                  <label>
                    Descripción / Nombre *
                    <input
                      value={form.nombre}
                      onChange={(e) => setForm({ ...form, nombre: e.target.value })}
                      required
                    />
                  </label>
                  <label>
                    Categoría
                    <select
                      value={form.categoria_id}
                      onChange={(e) => setForm({ ...form, categoria_id: e.target.value })}
                    >
                      <option value="">Sin categoría confirmada</option>
                      {opciones?.categorias.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.nombre}
                          {c.pendiente_revision ? " (pendiente)" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Unidad de medida
                    <select value={form.unidad} onChange={(e) => setForm({ ...form, unidad: e.target.value })}>
                      <option value="unidad">UN — Unidad</option>
                      <option value="libra">LB — Libra</option>
                    </select>
                  </label>
                  <label>
                    Impuesto (ISV) *
                    <select
                      value={form.tipo_impuesto}
                      onChange={(e) => setForm({ ...form, tipo_impuesto: e.target.value })}
                      required
                    >
                      <option value="isv_15">Gravado 15% (Predeterminado HN)</option>
                      <option value="exento">Exento (0% - Canasta básica / fresco)</option>
                      <option value="isv_18">Gravado 18%</option>
                    </select>
                  </label>
                  <label>
                    Precio de venta (L)
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={form.precio_base}
                      onChange={(e) => setForm({ ...form, precio_base: e.target.value })}
                      required
                    />
                  </label>
                  <label>
                    Precio mínimo vendedores (L)
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={form.precio_minimo}
                      onChange={(e) => setForm({ ...form, precio_minimo: e.target.value })}
                      placeholder="Vacío = precio de venta"
                    />
                    {(() => {
                      const base = Number(form.precio_base) || 0
                      const min = Number(form.precio_minimo) || 0
                      if (base > 0 && min > 0 && min < base) {
                        const pct = (((base - min) / base) * 100).toFixed(2)
                        return <span className="perm-help">Descuento máx. permitido: {pct}%</span>
                      }
                      if (base > 0 && min > base) {
                        return <span className="perm-help" style={{ color: "#b91c1c" }}>No puede ser mayor al precio de venta.</span>
                      }
                      return <span className="perm-help">Si se deja vacío o en 0, el piso es el precio de venta.</span>
                    })()}
                  </label>
                  <label>
                    Cantidad mínima
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={form.minima}
                      onChange={(e) => setForm({ ...form, minima: e.target.value })}
                    />
                  </label>
                  <label>
                    Departamento
                    <input
                      value={form.departamento}
                      onChange={(e) => setForm({ ...form, departamento: e.target.value })}
                      placeholder="Opcional"
                    />
                  </label>
                  <label>
                    Marca
                    <input
                      value={form.marca}
                      onChange={(e) => setForm({ ...form, marca: e.target.value })}
                      placeholder="Ej. Pollo Rey, Toledo, Gaby"
                    />
                  </label>
                </div>

                <div className="actions">
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.activo}
                      onChange={(e) => setForm({ ...form, activo: e.target.checked })}
                    />
                    Activo
                  </label>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.usa_decimales}
                      onChange={(e) => setForm({ ...form, usa_decimales: e.target.checked })}
                    />
                    Usa decimales
                  </label>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.controla_lote}
                      onChange={(e) => setForm({ ...form, controla_lote: e.target.checked })}
                    />
                    Controla lote/vencimiento
                  </label>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.es_servicio}
                      onChange={(e) => setForm({ ...form, es_servicio: e.target.checked })}
                    />
                    Servicio
                  </label>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.es_especial}
                      onChange={(e) => setForm({ ...form, es_especial: e.target.checked })}
                    />
                    Especial
                  </label>
                  <label className="checkbox-inline">
                    <input
                      type="checkbox"
                      checked={form.requiere_revision}
                      onChange={(e) => setForm({ ...form, requiere_revision: e.target.checked })}
                    />
                    Requiere revisión
                  </label>
                </div>

                {form.requiere_revision ? (
                  <label>
                    Motivo de revisión
                    <input
                      value={form.motivo_revision}
                      onChange={(e) => setForm({ ...form, motivo_revision: e.target.value })}
                    />
                  </label>
                ) : null}

                <div className="actions">
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : editing ? "Guardar cambios" : "Registrar artículo"}
                  </button>
                  <button type="button" className="button button-quiet" onClick={() => setShowForm(false)}>
                    Cancelar
                  </button>
                </div>
              </form>
          </Modal>

          {pricingProduct ? (
            <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Edición de precios">
              <div className="modal-window">
                <div className="modal-titlebar">
                  <div className="modal-titlebar-left">
                    <span className="modal-editing-badge">Editando precios</span>
                    <h2>
                      {pricingProduct.codigo || "Sin código"} — {pricingProduct.nombre}
                    </h2>
                  </div>
                  <button type="button" className="modal-close-btn" onClick={() => setPricingProduct(null)}>
                    ✕ Cerrar
                  </button>
                </div>
                <div className="modal-body">
                  <div>
                    <p className="perm-help" style={{ marginBottom: "0.45rem" }}>
                      <strong>Escala de 5 categorías de precio</strong> (haz clic en una categoría para aplicar su precio calculado):
                    </p>
                    <div className="tier-grid">
                      {(opciones?.niveles_precio || []).map((n) => {
                        const base = Number(pricingProduct.precio_base) || 0
                        const pct = Number(n.descuento_porcentaje) || 0
                        const calc = (base * (1 - pct / 100)).toFixed(2)
                        return (
                          <button
                            key={n.id}
                            type="button"
                            className="tier-chip"
                            onClick={() => setPriceValue(calc)}
                          >
                            <span className="perm-help">
                              Cat. {n.nivel} ({pct === 0 ? "Base" : `-${pct}%`})
                            </span>
                            <strong>{money(calc)}</strong>
                          </button>
                        )
                      })}
                    </div>
                  </div>
              {canPrice ? (
                <form className="filter-grid" onSubmit={onSaveCustomerPrice}>
                  <label>
                    Cliente
                    <select value={priceClientId} onChange={(e) => setPriceClientId(e.target.value)} required>
                      <option value="">Selecciona un cliente…</option>
                      {opciones?.clientes?.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.codigo} · {c.nombre}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Precio especial (L)
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      value={priceValue}
                      onChange={(e) => setPriceValue(e.target.value)}
                      required
                    />
                  </label>
                  <button type="submit" className="button" disabled={saving}>
                    Guardar precio
                  </button>
                </form>
              ) : null}
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Cliente</th>
                      <th className="num">Precio</th>
                      {canPrice ? <th>Acción</th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {pricingProduct.precios.length === 0 ? (
                      <tr>
                        <td colSpan={canPrice ? 3 : 2}>Sin precios especiales; usa precio de lista ({money(pricingProduct.precio_base)}).</td>
                      </tr>
                    ) : (
                      pricingProduct.precios.map((pr) => (
                        <tr key={pr.id}>
                          <td>
                            {pr.cliente_codigo} · {pr.cliente_nombre}
                          </td>
                          <td className="num">{money(pr.precio)}</td>
                          {canPrice ? (
                            <td>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => onDeleteCustomerPrice(pricingProduct.id, pr.id)}
                              >
                                Quitar
                              </button>
                            </td>
                          ) : null}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
                </div>
              </div>
            </div>
          ) : null}

          <section className="panel">
            <div className="filter-grid">
              <label>
                Buscar (código, descripción o categoría)
                <input
                  value={q}
                  onChange={(e) => {
                    setQ(e.target.value)
                    setPage(1)
                  }}
                  placeholder="Ej. 0112, POLLO REY, CHULETA…"
                />
              </label>
              <label>
                Categoría
                <select
                  value={catFilter}
                  onChange={(e) => {
                    setCatFilter(e.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">Todas</option>
                  {opciones?.categorias.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.nombre}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Unidad
                <select
                  value={unitFilter}
                  onChange={(e) => {
                    setUnitFilter(e.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">Todas</option>
                  <option value="unidad">UN — Unidad</option>
                  <option value="libra">LB — Libra</option>
                </select>
              </label>
              <label>
                Estado categoría
                <select
                  value={confFilter}
                  onChange={(e) => {
                    setConfFilter(e.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">Todas</option>
                  <option value="1">Confirmadas</option>
                  <option value="0">Pendientes de revisión</option>
                </select>
              </label>
            </div>
            <div className="actions" style={{ marginTop: "0.75rem" }}>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={revOnly}
                  onChange={(e) => {
                    setRevOnly(e.target.checked)
                    setPage(1)
                  }}
                />
                Solo marcados para revisión
              </label>
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={noCodeOnly}
                  onChange={(e) => {
                    setNoCodeOnly(e.target.checked)
                    setPage(1)
                  }}
                />
                Solo sin código
              </label>
            </div>
          </section>

          <section className="panel">
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Código</th>
                    <th>Descripción</th>
                    <th>Categoría</th>
                    <th>UM</th>
                    <th className="num">Precio venta</th>
                    <th className="num">Precio mínimo</th>
                    <th className="num">Mínima</th>
                    <th>Estado</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {pageData?.results.map((prod, idx) => (
                    <tr key={prod.id}>
                      <td className="muted">{(page - 1) * 50 + idx + 1}</td>
                      <td className="code-mono">
                        {prod.codigo ? prod.codigo : <span className="badge-pill badge-muted">Sin código</span>}
                      </td>
                      <td>
                        <strong>{prod.nombre}</strong>
                        {prod.requiere_revision ? (
                          <div>
                            <span className="badge-pill badge-danger">Revisar</span>{" "}
                            <span className="perm-help">{prod.motivo_revision}</span>
                          </div>
                        ) : null}
                      </td>
                      <td>
                        {prod.categoria_confirmada && prod.categoria_nombre ? (
                          <span className="badge-pill badge-ok">{prod.categoria_nombre}</span>
                        ) : prod.categoria_sugerida_nombre ? (
                          <div className="actions">
                            <span className="badge-pill badge-warn">
                              Sugerida: {prod.categoria_sugerida_nombre}
                            </span>
                            {canManage ? (
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => onConfirmCategory(prod)}
                              >
                                Confirmar
                              </button>
                            ) : null}
                          </div>
                        ) : (
                          <span className="badge-pill badge-muted">Sin categoría</span>
                        )}
                      </td>
                      <td>
                        <span className="badge-pill badge-info">{prod.unidad_codigo}</span>
                      </td>
                      <td className="num">{money(prod.precio_base)}</td>
                      <td className="num">
                        {prod.precio_minimo && Number(prod.precio_minimo) > 0 ? (
                          <div>
                            <strong>{money(prod.precio_minimo)}</strong>
                            {Number(prod.descuento_maximo_porcentaje || 0) > 0 ? (
                              <div className="perm-help">-{prod.descuento_maximo_porcentaje}% máx.</div>
                            ) : null}
                          </div>
                        ) : (
                          <span className="muted" title="Usa precio de venta como piso">
                            {money(prod.precio_base)}
                          </span>
                        )}
                      </td>
                      <td className="num">{Number(prod.minima || 0).toLocaleString("es-HN")}</td>
                      <td>
                        <span className={prod.activo ? "badge-pill badge-ok" : "badge-pill badge-muted"}>
                          {prod.activo ? "Activo" : "Inactivo"}
                        </span>
                      </td>
                      <td>
                        <div className="actions">
                          {canManage ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => openEditProduct(prod)}
                            >
                              Editar
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() => setPricingProduct(prod)}
                          >
                            Precios ({prod.precios.length})
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {pageData && pageData.count > 25 ? (
              <div className="actions" style={{ marginTop: "1rem", justifyContent: "space-between" }}>
                <button
                  type="button"
                  className="button button-quiet"
                  disabled={!pageData.previous}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Anterior
                </button>
                <span className="perm-help">
                  Página {page} · {pageData.count} artículos
                </span>
                <button
                  type="button"
                  className="button button-quiet"
                  disabled={!pageData.next}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Siguiente
                </button>
              </div>
            ) : null}
          </section>
        </div>
      ) : null}

      {tab === "categorias" ? (
        <div className="stack">
          {canManage ? (
            <section className="panel">
              <h2>{catEditId ? "Editar categoría" : "Nueva categoría"}</h2>
              <form className="filter-grid" onSubmit={onSaveCategory}>
                <label>
                  Nombre de la categoría *
                  <input
                    value={catNombre}
                    onChange={(e) => setCatNombre(e.target.value)}
                    placeholder="Ej. AVICOLA, EMBUTIDOS…"
                    required
                  />
                </label>
                <label>
                  Notas
                  <input value={catNotas} onChange={(e) => setCatNotas(e.target.value)} placeholder="Descripción opcional" />
                </label>
                <label className="checkbox-inline">
                  <input type="checkbox" checked={catActiva} onChange={(e) => setCatActiva(e.target.checked)} />
                  Activa
                </label>
                <label className="checkbox-inline">
                  <input type="checkbox" checked={catPendiente} onChange={(e) => setCatPendiente(e.target.checked)} />
                  Pendiente de confirmación
                </label>
                <div className="actions">
                  <button type="submit" className="button" disabled={saving}>
                    {catEditId ? "Guardar" : "Crear categoría"}
                  </button>
                  {catEditId ? (
                    <button
                      type="button"
                      className="button button-quiet"
                      onClick={() => {
                        setCatEditId(null)
                        setCatNombre("")
                        setCatNotas("")
                      }}
                    >
                      Cancelar
                    </button>
                  ) : null}
                </div>
              </form>
            </section>
          ) : null}

          <section className="panel">
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Nota: PROG CARNE y PROGCARNE se mantienen separadas hasta confirmación de gerencia. Los valores "9" y "unico" permanecen marcados como pendientes de revisión.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Categoría</th>
                    <th>Estado</th>
                    <th className="num">Confirmados</th>
                    <th className="num">Sugeridos</th>
                    <th>Notas</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {opciones?.categorias.map((cat) => (
                    <tr key={cat.id}>
                      <td>
                        <strong>{cat.nombre}</strong>
                      </td>
                      <td>
                        {cat.pendiente_revision ? (
                          <span className="badge-pill badge-warn">Pendiente revisión</span>
                        ) : cat.activa ? (
                          <span className="badge-pill badge-ok">Activa</span>
                        ) : (
                          <span className="badge-pill badge-muted">Inactiva</span>
                        )}
                      </td>
                      <td className="num">{cat.productos_confirmados}</td>
                      <td className="num">{cat.productos_sugeridos}</td>
                      <td>{cat.notas}</td>
                      <td>
                        <div className="actions">
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() => {
                              setCatFilter(String(cat.id))
                              setTab("catalogo")
                              setPage(1)
                            }}
                          >
                            Ver artículos
                          </button>
                          {canManage ? (
                            <>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => {
                                  setCatEditId(cat.id)
                                  setCatNombre(cat.nombre)
                                  setCatNotas(cat.notas)
                                  setCatActiva(cat.activa)
                                  setCatPendiente(cat.pendiente_revision)
                                }}
                              >
                                Editar
                              </button>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => onToggleCategoryActive(cat)}
                              >
                                {cat.activa ? "Desactivar" : "Activar"}
                              </button>
                            </>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : null}

      {tab === "escala" && isGerencia ? (
        <section className="panel">
          <h2>Escala de precios (Categorías 1 a 5 — Solo Gerencia)</h2>
          <p className="perm-help" style={{ marginBottom: "0.85rem" }}>
            Porcentajes provisionales configurables por Gerencia. Al modificar un porcentaje se recalcula inmediatamente la escala sugerida para todos los productos.
          </p>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Nivel</th>
                  <th>Nombre de la categoría</th>
                  <th className="num">Descuento (%)</th>
                  <th className="num">Ejemplo (Base L 100.00)</th>
                  <th>Notas</th>
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {(opciones?.niveles_precio || []).map((n) => {
                  const draft = tierDrafts[n.id] || {
                    nombre: n.nombre,
                    descuento_porcentaje: n.descuento_porcentaje,
                    notas: n.notas,
                  }
                  const ejemplo = 100 * (1 - (Number(draft.descuento_porcentaje) || 0) / 100)
                  return (
                    <tr key={n.id}>
                      <td>
                        <span className="badge-pill badge-info">Categoría {n.nivel}</span>
                      </td>
                      <td>
                        <input
                          value={draft.nombre}
                          onChange={(e) =>
                            setTierDrafts({ ...tierDrafts, [n.id]: { ...draft, nombre: e.target.value } })
                          }
                        />
                      </td>
                      <td className="num">
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          max="90"
                          style={{ width: "95px", textAlign: "right" }}
                          value={draft.descuento_porcentaje}
                          onChange={(e) =>
                            setTierDrafts({
                              ...tierDrafts,
                              [n.id]: { ...draft, descuento_porcentaje: e.target.value },
                            })
                          }
                        />
                      </td>
                      <td className="num">
                        <strong>{money(ejemplo)}</strong>
                      </td>
                      <td>
                        <input
                          value={draft.notas}
                          onChange={(e) =>
                            setTierDrafts({ ...tierDrafts, [n.id]: { ...draft, notas: e.target.value } })
                          }
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          className="button"
                          disabled={saving}
                          onClick={() => void onSaveTier(n.id)}
                        >
                          Guardar
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "importar" && canManage ? (
        <div className="stack">
          <section className="panel">
            <h2>Importar catálogo desde Excel (.xlsx o .csv)</h2>
            <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
              Conserva los códigos exactos (incluidos ceros iniciales), detecta duplicados, precios inválidos, existencias negativas y registros sospechosos (como el código 1551). No modifica el inventario actual de bodega ni vehículos.
            </p>
            <div className="actions">
              <input
                type="file"
                accept=".xlsx,.xlsm,.csv"
                onChange={(e) => {
                  setImportFile(e.target.files?.[0] ?? null)
                  setPreview(null)
                }}
              />
              <button
                type="button"
                className="button button-quiet"
                disabled={!importFile || importing}
                onClick={onPreviewImport}
              >
                {importing ? "Analizando…" : "Vista previa"}
              </button>
              <button
                type="button"
                className="button"
                disabled={!importFile || importing}
                onClick={onConfirmImport}
              >
                {importing ? "Importando…" : "Confirmar importación"}
              </button>
            </div>
          </section>

          {preview ? (
            <>
              <section className="kpi-strip">
                <div className="kpi-box">
                  <p className="kpi-label">Filas detectadas</p>
                  <p className="kpi-value">{preview.resumen.total_filas}</p>
                </div>
                <div className="kpi-box">
                  <p className="kpi-label">Por crear</p>
                  <p className="kpi-value">{preview.resumen.a_crear}</p>
                </div>
                <div className="kpi-box">
                  <p className="kpi-label">Por actualizar</p>
                  <p className="kpi-value">{preview.resumen.a_actualizar}</p>
                </div>
                <div className="kpi-box kpi-gold">
                  <p className="kpi-label">Existencias negativas</p>
                  <p className="kpi-value">{preview.resumen.existencias_negativas}</p>
                </div>
                <div className="kpi-box kpi-red">
                  <p className="kpi-label">Sospechosos / Revisión</p>
                  <p className="kpi-value">{preview.resumen.sospechosos}</p>
                </div>
                <div className="kpi-box kpi-red">
                  <p className="kpi-label">Duplicados / Inválidos</p>
                  <p className="kpi-value">{preview.resumen.duplicados + preview.resumen.invalidos}</p>
                </div>
              </section>

              <section className="panel">
                <h2>Detalle de vista previa ({preview.filas.length} filas)</h2>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Fila</th>
                        <th>Código</th>
                        <th>Descripción</th>
                        <th>Categoría sugerida</th>
                        <th>UM</th>
                        <th className="num">Venta</th>
                        <th>Acción</th>
                        <th>Observaciones</th>
                      </tr>
                    </thead>
                    <tbody>
                      {preview.filas.map((row) => (
                        <tr key={`${row.fila}-${row.codigo}`}>
                          <td>{row.fila}</td>
                          <td className="code-mono">{row.codigo}</td>
                          <td>{row.descripcion}</td>
                          <td>{row.categoria_sugerida || "—"}</td>
                          <td>{row.unidad_sugerida === "libra" ? "LB" : "UN"}</td>
                          <td className="num">{row.venta ? money(row.venta) : row.venta_raw}</td>
                          <td>
                            <span
                              className={
                                row.accion === "crear"
                                  ? "badge-pill badge-ok"
                                  : row.accion === "actualizar"
                                    ? "badge-pill badge-info"
                                    : "badge-pill badge-danger"
                              }
                            >
                              {row.accion}
                            </span>
                          </td>
                          <td>
                            {row.errores.map((e, i) => (
                              <div key={i}>
                                <span className="badge-pill badge-danger">{e}</span>
                              </div>
                            ))}
                            {row.advertencias.map((w, i) => (
                              <div key={i}>
                                <span className="badge-pill badge-warn">{w}</span>
                              </div>
                            ))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
