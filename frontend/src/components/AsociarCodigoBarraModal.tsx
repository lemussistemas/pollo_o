import { useEffect, useState, type FormEvent } from "react"

import {
  api,
  crearCodigoBarraProducto,
  resolveError,
  resolverCodigoBarra,
  type ResolucionCodigoBarra,
} from "../api.ts"
import { TIPO_EMPAQUE_OPTIONS, type Paginated, type Producto, type TipoEmpaque } from "../types.ts"
import { ErrorAlert, type ErrorAlertValue } from "./ErrorAlert.tsx"
import { Modal } from "./Modal.tsx"
import { ProductCombobox, type ProductComboboxItem } from "./ProductCombobox.tsx"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

export type ResolucionCodigoEncontrado = Extract<ResolucionCodigoBarra, { encontrado: true }>

export interface AsociarCodigoBarraModalProps {
  open: boolean
  codigo: string
  productos?: ProductComboboxItem[]
  onClose: () => void
  onAsociado: (resultado: ResolucionCodigoEncontrado) => void | Promise<void>
}

export function AsociarCodigoBarraModal({
  open,
  codigo,
  productos,
  onClose,
  onAsociado,
}: AsociarCodigoBarraModalProps) {
  const [codigoInput, setCodigoInput] = useState(codigo)
  const [productoId, setProductoId] = useState("")
  const [tipoEmpaque, setTipoEmpaque] = useState<TipoEmpaque>("unidad")
  const [factorConversion, setFactorConversion] = useState("1")
  const [esPrincipal, setEsPrincipal] = useState(false)
  const [catalogoFallback, setCatalogoFallback] = useState<Producto[]>([])
  const [loadingCatalogo, setLoadingCatalogo] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<ErrorAlertValue>(null)

  useEffect(() => {
    if (!open) return
    setCodigoInput(codigo.trim())
    setProductoId("")
    setTipoEmpaque("unidad")
    setFactorConversion("1")
    setEsPrincipal(false)
    setError(null)
  }, [open, codigo])

  useEffect(() => {
    if (!open || (productos && productos.length > 0) || catalogoFallback.length > 0) return
    let active = true
    setLoadingCatalogo(true)

    async function loadCatalogo() {
      try {
        const all: Producto[] = []
        let page = 1
        while (page <= 20) {
          const data = await api<Paginated<Producto>>(`/api/productos/?activos=1&page=${page}`)
          all.push(...(data.results ?? []))
          if (!data.next) break
          page += 1
        }
        if (active) setCatalogoFallback(all)
      } catch (cause: unknown) {
        if (active) setError(resolveError(cause, "No se pudo cargar el catálogo de productos."))
      } finally {
        if (active) setLoadingCatalogo(false)
      }
    }

    void loadCatalogo()
    return () => {
      active = false
    }
  }, [open, productos, catalogoFallback.length])

  const listaProductos: ProductComboboxItem[] =
    productos && productos.length > 0 ? productos : catalogoFallback

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    event.stopPropagation()
    setError(null)

    const cleanCode = codigoInput.trim()
    if (!cleanCode) {
      setError("Ingresa el código de barras a asociar.")
      return
    }
    if (!productoId) {
      setError("Selecciona el producto al que pertenece este código.")
      return
    }
    const factorNum = Number(factorConversion)
    if (!factorConversion.trim() || !Number.isFinite(factorNum) || factorNum <= 0) {
      setError("El factor de conversión debe ser mayor que cero.")
      return
    }

    setSaving(true)
    try {
      const created = await crearCodigoBarraProducto(Number(productoId), {
        codigo: cleanCode,
        tipo_empaque: tipoEmpaque,
        factor_conversion: factorNum.toFixed(3),
        es_principal: esPrincipal,
        activo: true,
      })

      let resolved: ResolucionCodigoBarra | null = null
      try {
        resolved = await resolverCodigoBarra(created.codigo)
      } catch {
        resolved = null
      }

      if (resolved && resolved.encontrado) {
        onClose()
        await onAsociado(resolved)
        return
      }

      const fullProd = await api<Producto>(`/api/productos/${productoId}/`)
      onClose()
      await onAsociado({
        encontrado: true,
        tipo_match: "exacto",
        codigo: created.codigo,
        producto: fullProd,
        tipo_empaque: created.tipo_empaque,
        factor_conversion: created.factor_conversion,
        peso_detectado: null,
      })
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo asociar el código de barras al producto."))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Asociar código de barras desconocido"
      maxWidthClass="max-w-lg"
    >
      <form className="stack" onSubmit={handleSubmit} noValidate style={{ gap: "0.85rem" }}>
        <ErrorAlert error={error} onDismiss={() => setError(null)} />

        <div
          style={{
            padding: "0.6rem 0.75rem",
            borderRadius: 8,
            background: "#f8fafc",
            border: "1px solid var(--line)",
            fontSize: "0.88rem",
          }}
        >
          Asocia este código a un producto del catálogo para aplicarlo de inmediato sin perder tu formulario actual.
        </div>

        <label>
          Código de barras *
          <input
            value={codigoInput}
            onChange={(e) => setCodigoInput(e.target.value)}
            placeholder="Código escaneado"
            autoComplete="off"
            required
          />
        </label>

        <div style={{ display: "grid", gap: "0.3rem" }}>
          <label htmlFor="asociar-codigo-producto">Producto *</label>
          <ProductCombobox
            id="asociar-codigo-producto"
            productos={listaProductos}
            value={productoId}
            onChange={(nextId) => setProductoId(nextId)}
            placeholder={
              loadingCatalogo
                ? "Cargando catálogo de productos…"
                : "Buscar por código, nombre o código de barras…"
            }
            disabled={loadingCatalogo}
            required
          />
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
            gap: "0.75rem",
          }}
        >
          <label>
            Tipo de empaque *
            <select
              value={tipoEmpaque}
              onChange={(e) => setTipoEmpaque(e.target.value as TipoEmpaque)}
            >
              {TIPO_EMPAQUE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label>
            Factor de conversión *
            <SmartNumberInput
              decimals={3}
              min={0.001}
              value={factorConversion}
              onChange={setFactorConversion}
              placeholder="1"
              required
            />
            <span className="perm-help">Ej. 1 unidad, 12 unidades por caja.</span>
          </label>
        </div>

        <label className="checkbox-inline" style={{ margin: 0 }}>
          <input
            type="checkbox"
            checked={esPrincipal}
            onChange={(e) => setEsPrincipal(e.target.checked)}
          />
          Marcar como código principal del producto
        </label>

        <div className="actions" style={{ justifyContent: "flex-end", marginTop: "0.25rem" }}>
          <button type="button" className="button button-quiet" onClick={onClose} disabled={saving}>
            Cancelar
          </button>
          <button type="submit" className="button" disabled={saving || loadingCatalogo}>
            {saving ? "Guardando…" : "Asociar y aplicar"}
          </button>
        </div>
      </form>
    </Modal>
  )
}
