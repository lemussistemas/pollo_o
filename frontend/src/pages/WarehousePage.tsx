import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import type { Existencia, MovimientoBodega, Paginated } from "../types.ts"

type OpcionProducto = {
  id: number
  nombre: string
  codigo: string
  codigo_barra?: string
  unidad: string
  unidad_label: string
  controla_lote: boolean
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtDateTime(val: string) {
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

export function WarehousePage() {
  const { can } = useAuth()
  const allowed = can("inventario.ingreso")
  const canOperate = can("inventario.ingreso", "operate")
  const canDamage = can("inventario.mal_estado", "operate")

  const [productos, setProductos] = useState<OpcionProducto[]>([])
  const [existencias, setExistencias] = useState<Existencia[]>([])
  const [movimientos, setMovimientos] = useState<MovimientoBodega[]>([])
  const [search, setSearch] = useState("")

  // New movement form
  const [tipo, setTipo] = useState<"ingreso" | "salida_danado">("ingreso")
  const [productoId, setProductoId] = useState("")
  const [cantidad, setCantidad] = useState("")
  const [lote, setLote] = useState("")
  const [vence, setVence] = useState("")
  const [codigoBarra, setCodigoBarra] = useState("")
  const [nota, setNota] = useState("")
  const [showAddModal, setShowAddModal] = useState(false)
  const [tab, setTab] = useState<"existencias" | "movimientos">("existencias")

  // Edit existing stock record
  const [editing, setEditing] = useState<Existencia | null>(null)
  const [editQty, setEditQty] = useState("")
  const [editLote, setEditLote] = useState("")
  const [editVence, setEditVence] = useState("")
  const [editBarcode, setEditBarcode] = useState("")
  const [editNota, setEditNota] = useState("")

  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  const loadAll = useCallback(async () => {
    const [opc, ex, mov] = await Promise.all([
      api<{ productos: OpcionProducto[] }>("/api/bodega/opciones/"),
      api<Existencia[]>("/api/bodega/existencias/"),
      api<Paginated<MovimientoBodega>>("/api/bodega/movimientos/"),
    ])
    setProductos(opc.productos)
    setExistencias(ex)
    setMovimientos(mov.results)
  }, [])

  useEffect(() => {
    if (!allowed) return
    void loadAll().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar la bodega."),
    )
  }, [allowed, loadAll])

  if (!allowed) return <Navigate to="/" replace />

  const selectedProd = productos.find((p) => String(p.id) === productoId) || null

  function onSelectProduct(nextId: string) {
    setProductoId(nextId)
    const found = productos.find((p) => String(p.id) === nextId)
    if (found?.codigo_barra) {
      setCodigoBarra(found.codigo_barra)
    } else {
      setCodigoBarra("")
    }
  }

  async function onSubmitMovement(event: FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api<MovimientoBodega>("/api/bodega/movimientos/", {
        method: "POST",
        body: JSON.stringify({
          tipo,
          producto_id: Number(productoId),
          cantidad,
          lote: lote.trim(),
          fecha_vencimiento: vence || null,
          codigo_barra: codigoBarra.trim(),
          nota: nota.trim(),
        }),
      })
      setSuccess(tipo === "ingreso" ? "Ingreso registrado en bodega correctamente." : "Salida por producto dañado registrada.")
      setCantidad("")
      setLote("")
      setVence("")
      setCodigoBarra("")
      setNota("")
      setShowAddModal(false)
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el movimiento.")
    } finally {
      setSaving(false)
    }
  }

  function openEdit(item: Existencia) {
    setEditing(item)
    setEditQty(String(Number(item.cantidad)))
    setEditLote(item.lote || "")
    setEditVence(item.fecha_vencimiento || "")
    setEditBarcode(item.codigo_barra || "")
    setEditNota("")
    setError("")
    setSuccess("")
  }

  async function onSaveEdit(event: FormEvent) {
    event.preventDefault()
    if (!editing) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api<Existencia>(`/api/bodega/existencias/${editing.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          cantidad: editQty,
          lote: editLote.trim(),
          fecha_vencimiento: editVence || null,
          codigo_barra: editBarcode.trim(),
          nota: editNota.trim(),
        }),
      })
      setSuccess(`Registro de ${editing.producto_nombre} actualizado correctamente.`)
      setEditing(null)
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar la corrección.")
    } finally {
      setSaving(false)
    }
  }

  const filteredStock = existencias.filter((ex) => {
    const term = search.trim().toLowerCase()
    if (!term) return true
    return (
      ex.producto_nombre.toLowerCase().includes(term) ||
      (ex.producto_codigo || "").toLowerCase().includes(term) ||
      (ex.codigo_barra || "").toLowerCase().includes(term) ||
      (ex.lote || "").toLowerCase().includes(term)
    )
  })

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Bodega principal · Depósito Olanchito</p>
          <h1>Inventario y entradas de bodega</h1>
          <p className="lede">
            Consulta existencias actuales, registra nuevos ingresos con lote y vencimiento, o corrige cualquier registro.
          </p>
        </div>
        {canOperate ? (
          <button
            type="button"
            className="button"
            onClick={() => {
              setError("")
              setSuccess("")
              setShowAddModal(true)
            }}
          >
            + Agregar producto
          </button>
        ) : null}
      </header>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <div className="tabs-bar" style={{ marginBottom: "1rem" }}>
        <button
          type="button"
          className={tab === "existencias" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("existencias")}
        >
          Existencias en bodega ({filteredStock.length})
        </button>
        <button
          type="button"
          className={tab === "movimientos" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("movimientos")}
        >
          Últimos movimientos ({movimientos.length})
        </button>
      </div>

      {showAddModal && canOperate ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 720 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Bodega · Nuevo movimiento</p>
                <h2>Agregar producto a bodega</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowAddModal(false)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onSubmitMovement}>
                <div className="filter-grid">
                  <label>
                    Tipo de movimiento
                    <select
                      value={tipo}
                      onChange={(e) => setTipo(e.target.value as "ingreso" | "salida_danado")}
                    >
                      <option value="ingreso">Ingreso de mercadería</option>
                      {canDamage ? <option value="salida_danado">Salida por producto dañado</option> : null}
                    </select>
                  </label>
                  <label>
                    Producto *
                    <select value={productoId} onChange={(e) => onSelectProduct(e.target.value)} required>
                      <option value="">Selecciona un producto…</option>
                      {productos.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.codigo ? `[${p.codigo}] ` : ""}
                          {p.nombre} ({p.unidad === "libra" ? "LB" : "UN"})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Cantidad {selectedProd ? `(${selectedProd.unidad === "libra" ? "Libras" : "Unidades"})` : ""} *
                    <input
                      type="number"
                      step="0.001"
                      min="0.001"
                      value={cantidad}
                      onChange={(e) => setCantidad(e.target.value)}
                      placeholder="Ej. 25"
                      required
                    />
                  </label>
                  <label>
                    Lote {selectedProd?.controla_lote ? "*" : "(opcional)"}
                    <input
                      value={lote}
                      onChange={(e) => setLote(e.target.value)}
                      placeholder="Ej. L-2026-01"
                      required={Boolean(selectedProd?.controla_lote)}
                    />
                  </label>
                  <label>
                    Vence {selectedProd?.controla_lote ? "*" : "(opcional)"}
                    <input
                      type="date"
                      value={vence}
                      onChange={(e) => setVence(e.target.value)}
                      required={Boolean(selectedProd?.controla_lote)}
                    />
                  </label>
                  <label>
                    Código de barra
                    <input
                      value={codigoBarra}
                      onChange={(e) => setCodigoBarra(e.target.value)}
                      placeholder="Escanea o escribe el código"
                    />
                  </label>
                </div>
                <label>
                  Nota / Referencia
                  <input
                    value={nota}
                    onChange={(e) => setNota(e.target.value)}
                    placeholder="Proveedor, factura de compra u observación"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowAddModal(false)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : tipo === "ingreso" ? "Registrar ingreso" : "Registrar salida por dañado"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {editing && canOperate ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Edición de existencia</p>
                <h2>Corregir: {editing.producto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setEditing(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onSaveEdit}>
                <div className="filter-grid">
                  <label>
                    Cantidad corregida ({editing.unidad === "libra" ? "LB" : "UN"}) *
                    <input
                      type="number"
                      step="0.001"
                      min="0"
                      value={editQty}
                      onChange={(e) => setEditQty(e.target.value)}
                      required
                    />
                  </label>
                  <label>
                    Lote
                    <input value={editLote} onChange={(e) => setEditLote(e.target.value)} placeholder="Sin lote" />
                  </label>
                  <label>
                    Fecha de vencimiento
                    <input type="date" value={editVence} onChange={(e) => setEditVence(e.target.value)} />
                  </label>
                  <label>
                    Código de barra
                    <input value={editBarcode} onChange={(e) => setEditBarcode(e.target.value)} placeholder="Código de barra" />
                  </label>
                </div>
                <label>
                  Motivo de la corrección
                  <input
                    value={editNota}
                    onChange={(e) => setEditNota(e.target.value)}
                    placeholder="Ej. Error de digitación en ingreso"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setEditing(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Guardar corrección"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {tab === "existencias" ? (
      <section className="panel">
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <div>
            <h2>Existencias actuales en bodega ({filteredStock.length})</h2>
            <p className="perm-help">Si ingresaste un producto con error, haz clic en "Editar" para corregirlo.</p>
          </div>
          <label style={{ minWidth: "240px" }}>
            Buscar en bodega
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Producto, código, lote o barra…"
            />
          </label>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Código</th>
                <th>Producto</th>
                <th>Código de barra</th>
                <th>Lote</th>
                <th>Vence</th>
                <th className="num">Disponible</th>
                {canOperate ? <th>Acción</th> : null}
              </tr>
            </thead>
            <tbody>
              {filteredStock.length === 0 ? (
                <tr>
                  <td colSpan={canOperate ? 8 : 7}>No hay existencias registradas en bodega.</td>
                </tr>
              ) : (
                filteredStock.map((ex, idx) => (
                  <tr key={ex.id}>
                    <td className="muted">{idx + 1}</td>
                    <td className="code-mono">{ex.producto_codigo || "—"}</td>
                    <td>
                      <strong>{ex.producto_nombre}</strong>
                    </td>
                    <td className="code-mono">{ex.codigo_barra || "—"}</td>
                    <td>{ex.lote || "—"}</td>
                    <td>{fmtDate(ex.fecha_vencimiento)}</td>
                    <td className="num">
                      <strong>
                        {Number(ex.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                        {ex.unidad === "libra" ? "LB" : "UN"}
                      </strong>
                    </td>
                    {canOperate ? (
                      <td>
                        <button type="button" className="button button-quiet" onClick={() => openEdit(ex)}>
                          Editar
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
      ) : null}

      {tab === "movimientos" ? (
      <section className="panel">
        <h2>Últimos movimientos de bodega ({movimientos.length})</h2>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Fecha</th>
                <th>Tipo</th>
                <th>Producto</th>
                <th>Lote / Barra</th>
                <th className="num">Cantidad</th>
                <th>Usuario</th>
                <th>Nota</th>
              </tr>
            </thead>
            <tbody>
              {movimientos.length === 0 ? (
                <tr>
                  <td colSpan={8}>Sin movimientos recientes.</td>
                </tr>
              ) : (
                movimientos.map((m, idx) => (
                  <tr key={m.id}>
                    <td className="muted">{idx + 1}</td>
                    <td>{fmtDateTime(m.creado_en)}</td>
                    <td>
                      <span
                        className={
                          m.tipo === "ingreso" || m.tipo === "retorno"
                            ? "badge-pill badge-ok"
                            : m.tipo === "ajuste"
                              ? "badge-pill badge-warn"
                              : "badge-pill badge-info"
                        }
                      >
                        {m.tipo_label}
                      </span>
                    </td>
                    <td>
                      <strong>{m.producto_nombre}</strong>
                    </td>
                    <td>
                      {m.lote ? <span>Lote {m.lote}</span> : "—"}
                      {m.codigo_barra ? <div className="code-mono">{m.codigo_barra}</div> : null}
                    </td>
                    <td className="num">
                      {Number(m.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })} {m.unidad_label}
                    </td>
                    <td>{m.creado_por_nombre || "—"}</td>
                    <td>{m.nota || "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
      ) : null}
    </div>
  )
}
