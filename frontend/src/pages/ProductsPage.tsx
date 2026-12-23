import { useCallback, useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import {
  actualizarCodigoBarraProducto,
  api,
  crearCodigoBarraProducto,
  crearReglaPesoProducto,
  eliminarCodigoBarraProducto,
  eliminarReglaPesoProducto,
  resolveError,
} from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"
import { Modal } from "../components/Modal.tsx"
import { SearchableSelect } from "../components/SearchableSelect.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"
import { TIPO_EMPAQUE_OPTIONS, type Categoria, type Paginated, type Producto, type TipoEmpaque } from "../types.ts"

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
  bodegas?: { id: number; codigo: string; nombre: string; tipo: string }[]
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
  costo_ultimo: "0.00",
  precio_base: "0.00",
  margen_minimo_porcentaje: "5.00",
  precio_minimo: "",
  precio_minimo_ganancia: "",
  bodega_asignada_id: "",
  minima: "0.00",
  stock_minimo: "0.00",
  stock_maximo: "",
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

  // Múltiples códigos de barra y peso variable
  const newBarcodeInputRef = useRef<HTMLInputElement>(null)
  const [newBarcodeCode, setNewBarcodeCode] = useState("")
  const [newBarcodeEmpaque, setNewBarcodeEmpaque] = useState<TipoEmpaque>("unidad")
  const [newBarcodeFactor, setNewBarcodeFactor] = useState("1")
  const [newBarcodePrincipal, setNewBarcodePrincipal] = useState(false)
  const [barcodeBusy, setBarcodeBusy] = useState(false)
  const [barcodeError, setBarcodeError] = useState<ErrorAlertValue>(null)
  const [barcodeSuccess, setBarcodeSuccess] = useState("")

  const [reglaNombre, setReglaNombre] = useState("")
  const [reglaPrefijo, setReglaPrefijo] = useState("")
  const [reglaLongitudTotal, setReglaLongitudTotal] = useState("")
  const [reglaPesoInicio, setReglaPesoInicio] = useState("")
  const [reglaPesoLongitud, setReglaPesoLongitud] = useState("")
  const [reglaPesoDecimales, setReglaPesoDecimales] = useState("2")
  const [reglaBusy, setReglaBusy] = useState(false)
  const [reglaError, setReglaError] = useState<ErrorAlertValue>(null)
  const [reglaSuccess, setReglaSuccess] = useState("")

  // Customer prices panel
  const [pricingProduct, setPricingProduct] = useState<Producto | null>(null)
  const [priceClientId, setPriceClientId] = useState("")
  const [priceValue, setPriceValue] = useState("")

  // Category editor
  const [showCatModal, setShowCatModal] = useState(false)
  const [catEditId, setCatEditId] = useState<number | null>(null)
  const [catNombre, setCatNombre] = useState("")
  const [catNotas, setCatNotas] = useState("")
  const [catActiva, setCatActiva] = useState(true)
  const [catPendiente, setCatPendiente] = useState(false)

  // Excel import
  const [importFile, setImportFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [importing, setImporting] = useState(false)

  const [error, setError] = useState<ErrorAlertValue>(null)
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
    setError(null)
    setSuccess("")
    try {
      await api(`/api/productos/niveles-precio/${tierId}/`, {
        method: "PATCH",
        body: JSON.stringify(draft),
      })
      setSuccess("Categoría de precio actualizada correctamente.")
      await loadOpciones()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo actualizar la categoría de precio."))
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
      setError(resolveError(e, "No se pudieron cargar las opciones.")),
    )
  }, [allowed, loadOpciones])

  useEffect(() => {
    if (!allowed) return
    void loadProducts().catch((e: unknown) =>
      setError(resolveError(e, "No se pudo cargar el catálogo.")),
    )
  }, [allowed, loadProducts])

  const {
    sortedItems: sortedProducts,
    sortConfig: prodSort,
    requestSort: sortProducts,
  } = useSortableData(pageData?.results ?? [], {
    categoria: (p) => p.categoria_nombre || p.categoria_sugerida_nombre || "",
    estado: (p) => (p.activo ? "Activo" : "Inactivo"),
  })

  const {
    sortedItems: sortedCategorias,
    sortConfig: catSort,
    requestSort: sortCategorias,
  } = useSortableData(opciones?.categorias ?? [], {
    estado: (c) => (c.pendiente_revision ? "Pendiente" : c.activa ? "Activa" : "Inactiva"),
  })

  const {
    sortedItems: sortedNiveles,
    sortConfig: tierSort,
    requestSort: sortNiveles,
  } = useSortableData(opciones?.niveles_precio ?? [])

  const {
    sortedItems: sortedPricing,
    sortConfig: pricingSort,
    requestSort: sortPricing,
  } = useSortableData(pricingProduct?.precios ?? [])

  if (!allowed) return <Navigate to="/" replace />

  function resetBarcodeAndRuleForms() {
    setNewBarcodeCode("")
    setNewBarcodeEmpaque("unidad")
    setNewBarcodeFactor("1")
    setNewBarcodePrincipal(false)
    setBarcodeError(null)
    setBarcodeSuccess("")
    setReglaNombre("")
    setReglaPrefijo("")
    setReglaLongitudTotal("")
    setReglaPesoInicio("")
    setReglaPesoLongitud("")
    setReglaPesoDecimales("2")
    setReglaError(null)
    setReglaSuccess("")
  }

  function openNewProduct() {
    setEditing(null)
    setForm(EMPTY_FORM)
    resetBarcodeAndRuleForms()
    setShowForm(true)
    setError(null)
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
      costo_ultimo: Number(prod.costo_referencia || prod.costo_ultimo || 0).toFixed(2),
      precio_base: prod.precio_base,
      margen_minimo_porcentaje: prod.margen_minimo_porcentaje || "5.00",
      precio_minimo: prod.precio_minimo ?? "",
      precio_minimo_ganancia: prod.precio_minimo_ganancia ?? "",
      bodega_asignada_id: prod.bodega_asignada_id ? String(prod.bodega_asignada_id) : "",
      minima: prod.minima || "0.00",
      stock_minimo: prod.stock_minimo ?? prod.minima ?? "0.00",
      stock_maximo: prod.stock_maximo ?? "",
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
    resetBarcodeAndRuleForms()
    setShowForm(true)
    setError(null)
    setSuccess("")
  }

  async function refreshEditingProduct(productoId: number) {
    const fresh = await api<Producto>(`/api/productos/${productoId}/`)
    setEditing(fresh)
    setForm((prev) => ({
      ...prev,
      codigo_barra: fresh.codigo_barra || "",
    }))
    await loadProducts()
  }

  async function onAddCodigoBarra() {
    if (!editing || barcodeBusy) return
    setBarcodeError(null)
    setBarcodeSuccess("")
    const codigo = newBarcodeCode.trim()
    if (!codigo) {
      setBarcodeError("Escanea o escribe el código de barras.")
      newBarcodeInputRef.current?.focus()
      return
    }
    const factorNum = Number(newBarcodeFactor)
    if (!newBarcodeFactor.trim() || !Number.isFinite(factorNum) || factorNum <= 0) {
      setBarcodeError("El factor de conversión debe ser mayor que cero.")
      return
    }
    setBarcodeBusy(true)
    try {
      await crearCodigoBarraProducto(editing.id, {
        codigo,
        tipo_empaque: newBarcodeEmpaque,
        factor_conversion: factorNum.toFixed(3),
        es_principal: newBarcodePrincipal,
        activo: true,
      })
      setNewBarcodeCode("")
      setNewBarcodeEmpaque("unidad")
      setNewBarcodeFactor("1")
      setNewBarcodePrincipal(false)
      setBarcodeSuccess(`Código "${codigo}" agregado correctamente.`)
      await refreshEditingProduct(editing.id)
      window.setTimeout(() => {
        newBarcodeInputRef.current?.focus()
      }, 0)
    } catch (cause: unknown) {
      setBarcodeError(resolveError(cause, "No se pudo agregar el código de barras."))
    } finally {
      setBarcodeBusy(false)
    }
  }

  async function onSetPrincipalCodigoBarra(codigoId: number) {
    if (!editing || barcodeBusy) return
    setBarcodeError(null)
    setBarcodeSuccess("")
    setBarcodeBusy(true)
    try {
      await actualizarCodigoBarraProducto(editing.id, codigoId, { es_principal: true, activo: true })
      setBarcodeSuccess("Código principal actualizado.")
      await refreshEditingProduct(editing.id)
    } catch (cause: unknown) {
      setBarcodeError(resolveError(cause, "No se pudo marcar como principal."))
    } finally {
      setBarcodeBusy(false)
    }
  }

  async function onDeleteCodigoBarra(codigoId: number, codigoTxt: string) {
    if (!editing || barcodeBusy) return
    if (!window.confirm(`¿Eliminar el código de barras "${codigoTxt}"?`)) return
    setBarcodeError(null)
    setBarcodeSuccess("")
    setBarcodeBusy(true)
    try {
      await eliminarCodigoBarraProducto(editing.id, codigoId)
      setBarcodeSuccess(`Código "${codigoTxt}" eliminado.`)
      await refreshEditingProduct(editing.id)
    } catch (cause: unknown) {
      setBarcodeError(resolveError(cause, "No se pudo eliminar el código de barras."))
    } finally {
      setBarcodeBusy(false)
    }
  }

  async function onAddReglaPeso(event?: FormEvent) {
    event?.preventDefault()
    if (!editing || reglaBusy) return
    setReglaError(null)
    setReglaSuccess("")
    const prefijo = reglaPrefijo.trim()
    if (!prefijo) {
      setReglaError("Ingresa el prefijo del código de peso variable.")
      return
    }
    const inicioNum = Number(reglaPesoInicio)
    if (reglaPesoInicio.trim() === "" || !Number.isInteger(inicioNum) || inicioNum < 0) {
      setReglaError("Indica el índice inicial del peso (0 o mayor).")
      return
    }
    const longNum = Number(reglaPesoLongitud)
    if (reglaPesoLongitud.trim() === "" || !Number.isInteger(longNum) || longNum < 1) {
      setReglaError("La longitud del peso debe ser al menos 1 dígito.")
      return
    }
    const decNum = Number(reglaPesoDecimales)
    if (reglaPesoDecimales.trim() === "" || !Number.isInteger(decNum) || decNum < 0 || decNum > 6) {
      setReglaError("Los decimales deben estar entre 0 y 6.")
      return
    }
    const totalNum = reglaLongitudTotal.trim() === "" ? null : Number(reglaLongitudTotal)
    if (totalNum !== null && (!Number.isInteger(totalNum) || totalNum < prefijo.length)) {
      setReglaError("La longitud total debe ser un entero mayor o igual a la longitud del prefijo.")
      return
    }
    setReglaBusy(true)
    try {
      await crearReglaPesoProducto(editing.id, {
        nombre: reglaNombre.trim(),
        prefijo,
        longitud_total: totalNum,
        peso_inicio: inicioNum,
        peso_longitud: longNum,
        peso_decimales: decNum,
        activo: true,
      })
      setReglaNombre("")
      setReglaPrefijo("")
      setReglaLongitudTotal("")
      setReglaPesoInicio("")
      setReglaPesoLongitud("")
      setReglaPesoDecimales("2")
      setReglaSuccess("Regla de peso variable agregada.")
      await refreshEditingProduct(editing.id)
    } catch (cause: unknown) {
      setReglaError(resolveError(cause, "No se pudo agregar la regla de peso variable."))
    } finally {
      setReglaBusy(false)
    }
  }

  async function onDeleteReglaPeso(reglaId: number) {
    if (!editing || reglaBusy) return
    if (!window.confirm("¿Eliminar esta regla de peso variable?")) return
    setReglaError(null)
    setReglaSuccess("")
    setReglaBusy(true)
    try {
      await eliminarReglaPesoProducto(editing.id, reglaId)
      setReglaSuccess("Regla de peso variable eliminada.")
      await refreshEditingProduct(editing.id)
    } catch (cause: unknown) {
      setReglaError(resolveError(cause, "No se pudo eliminar la regla de peso variable."))
    } finally {
      setReglaBusy(false)
    }
  }

  async function onSaveProduct(event: FormEvent) {
    event.preventDefault()
    if (!form.nombre.trim()) {
      setError("Ingresa la descripción o nombre del producto.")
      return
    }
    if (!form.precio_base.trim() || !Number.isFinite(Number(form.precio_base)) || Number(form.precio_base) < 0) {
      setError("Ingresa un precio de venta válido.")
      return
    }
    const stockMinVal = form.stock_minimo.trim() === "" ? "0.00" : form.stock_minimo.trim()
    const stockMaxVal = form.stock_maximo.trim()
    if (stockMaxVal !== "" && Number(stockMaxVal) < Number(stockMinVal)) {
      setError("El stock máximo debe ser mayor o igual al stock mínimo.")
      return
    }
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      const payload = {
        ...form,
        categoria_id: form.categoria_id ? Number(form.categoria_id) : null,
        bodega_asignada_id: form.bodega_asignada_id ? Number(form.bodega_asignada_id) : null,
        minima: stockMinVal,
        stock_minimo: stockMinVal,
        stock_maximo: stockMaxVal === "" ? null : stockMaxVal,
        costo_ultimo: form.costo_ultimo.trim() === "" ? "0.00" : form.costo_ultimo.trim(),
        margen_minimo_porcentaje:
          form.margen_minimo_porcentaje.trim() === "" ? "5.00" : form.margen_minimo_porcentaje.trim(),
        precio_minimo: form.precio_minimo.trim() === "" ? null : form.precio_minimo.trim(),
        precio_minimo_ganancia:
          form.precio_minimo_ganancia.trim() === "" ? null : form.precio_minimo_ganancia.trim(),
      }
      type ProductSaveResp = Producto & {
        alerta_precio_bajo_minimo?: { mensaje: string }
      }
      let savedResp: ProductSaveResp
      if (editing) {
        savedResp = await api<ProductSaveResp>(`/api/productos/${editing.id}/`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        })
        setSuccess(
          savedResp.alerta_precio_bajo_minimo
            ? `Producto actualizado. ALERTA GERENCIA: ${savedResp.alerta_precio_bajo_minimo.mensaje}`
            : "Producto actualizado correctamente.",
        )
      } else {
        savedResp = await api<ProductSaveResp>("/api/productos/", {
          method: "POST",
          body: JSON.stringify(payload),
        })
        setSuccess(
          savedResp.alerta_precio_bajo_minimo
            ? `Producto registrado. ALERTA GERENCIA: ${savedResp.alerta_precio_bajo_minimo.mensaje}`
            : "Producto registrado correctamente.",
        )
      }
      setShowForm(false)
      setEditing(null)
      window.dispatchEvent(new Event("pollo:alertas-changed"))
      await Promise.all([loadProducts(), loadOpciones()])
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo guardar el producto."))
    } finally {
      setSaving(false)
    }
  }

  async function onConfirmCategory(prod: Producto, categoriaId?: number) {
    setError(null)
    setSuccess("")
    try {
      await api<Producto>(`/api/productos/${prod.id}/confirmar-categoria/`, {
        method: "POST",
        body: JSON.stringify(categoriaId ? { categoria_id: categoriaId } : {}),
      })
      setSuccess(`Categoría confirmada para ${prod.nombre}.`)
      await Promise.all([loadProducts(), loadOpciones()])
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo confirmar la categoría."))
    }
  }

  async function onSaveCustomerPrice(event: FormEvent) {
    event.preventDefault()
    if (!pricingProduct) return
    if (!priceClientId) {
      setError("Selecciona un cliente.")
      return
    }
    if (!priceValue.trim() || !Number.isFinite(Number(priceValue)) || Number(priceValue) <= 0) {
      setError("Ingresa un precio especial mayor a cero.")
      return
    }
    setSaving(true)
    setError(null)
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
      setError(resolveError(cause, "No se pudo guardar el precio."))
    } finally {
      setSaving(false)
    }
  }

  async function onDeleteCustomerPrice(prodId: number, priceId: number) {
    setError(null)
    try {
      const updated = await api<Producto>(`/api/productos/${prodId}/precios/${priceId}/`, {
        method: "DELETE",
      })
      setPricingProduct(updated)
      await loadProducts()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo quitar el precio."))
    }
  }

  async function onSaveCategory(event: FormEvent) {
    event.preventDefault()
    if (!catNombre.trim()) {
      setError("Ingresa el nombre de la categoría.")
      return
    }
    setSaving(true)
    setError(null)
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
      setShowCatModal(false)
      setCatEditId(null)
      setCatNombre("")
      setCatNotas("")
      setCatActiva(true)
      setCatPendiente(false)
      await Promise.all([loadOpciones(), loadProducts()])
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo guardar la categoría."))
    } finally {
      setSaving(false)
    }
  }

  async function onToggleCategoryActive(cat: Categoria) {
    setError(null)
    try {
      await api<Categoria>(`/api/productos/categorias/${cat.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ activa: !cat.activa }),
      })
      await loadOpciones()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo actualizar la categoría."))
    }
  }

  async function onPreviewImport() {
    if (!importFile) return
    setImporting(true)
    setError(null)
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
      setError(resolveError(cause, "No se pudo analizar el archivo."))
    } finally {
      setImporting(false)
    }
  }

  async function onConfirmImport() {
    if (!importFile) return
    setImporting(true)
    setError(null)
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
      setError(resolveError(cause, "No se pudo completar la importación."))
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

      <ErrorAlert error={error} onDismiss={() => setError(null)} />
      {success ? <p className="success-banner">{success}</p> : null}

      {tab === "catalogo" ? (
        <div className="stack">
          <Modal
            open={showForm && canManage}
            onClose={() => setShowForm(false)}
            title={editing ? `Editar artículo: ${editing.nombre}` : "Ingreso de artículo nuevo"}
            maxWidthClass="max-w-3xl"
          >
            <form className="stack" onSubmit={onSaveProduct} noValidate style={{ gap: "1rem" }}>
              {/* Sección 1: Identificación */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
                  gap: "0.75rem",
                }}
              >
                <label>
                  Código exacto
                  <input
                    value={form.codigo}
                    onChange={(e) => setForm({ ...form, codigo: e.target.value })}
                    placeholder="Vacío si no tiene"
                  />
                </label>
                <label>
                  Código de barras
                  <input
                    value={form.codigo_barra}
                    onChange={(e) => setForm({ ...form, codigo_barra: e.target.value })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault()
                        e.stopPropagation()
                      }
                    }}
                    placeholder="Escanea o escribe…"
                  />
                </label>
                <label style={{ gridColumn: "span 2" }}>
                  Descripción / Nombre *
                  <input
                    value={form.nombre}
                    onChange={(e) => setForm({ ...form, nombre: e.target.value })}
                    required
                  />
                </label>
              </div>

              {/* Sección 2: Clasificación, Bodega y Fiscal */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
                  gap: "0.75rem",
                }}
              >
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
                  Bodega asignada
                  <select
                    value={form.bodega_asignada_id}
                    onChange={(e) => setForm({ ...form, bodega_asignada_id: e.target.value })}
                  >
                    <option value="">Sin asignar (general)</option>
                    {(opciones?.bodegas ?? []).map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.nombre}{b.tipo === "bodega_seca" ? " (Solo Pollolandia)" : ""}
                      </option>
                    ))}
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
              </div>

              {/* Sección 3: Costo y Precio Base */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                  gap: "0.75rem",
                  padding: "0.75rem",
                  background: "#f8fafc",
                  border: "1px solid var(--line)",
                  borderRadius: 8,
                }}
              >
                <label>
                  Precio de costo (L)
                  <SmartNumberInput
                    decimals={2}
                    min={0}
                    value={form.costo_ultimo}
                    onChange={(val) => setForm({ ...form, costo_ultimo: val })}
                    placeholder="0.00"
                  />
                  <span className="perm-help">Se actualiza con compras.</span>
                </label>
                <label>
                  Precio de venta (L) *
                  <SmartNumberInput
                    decimals={2}
                    min={0}
                    value={form.precio_base}
                    onChange={(val) => setForm({ ...form, precio_base: val })}
                    placeholder="0.00"
                    required
                  />
                  <span className="perm-help">Precio normal de lista.</span>
                </label>
              </div>

              {/* Opciones avanzadas y pisos de precio */}
              <details
                key={editing ? `prod-adv-${editing.id}` : "prod-adv-new"}
                style={{
                  border: "1px solid var(--line)",
                  borderRadius: 8,
                  padding: "0.75rem",
                  background: "#f8fafc",
                }}
              >
                <summary style={{ cursor: "pointer", fontWeight: 600 }}>
                  Opciones avanzadas y pisos de precio
                </summary>
                <div className="stack" style={{ marginTop: "0.75rem", gap: "0.75rem" }}>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
                      gap: "0.75rem",
                    }}
                  >
                    <label>
                      Margen mín. ganancia (%)
                      <SmartNumberInput
                        decimals={2}
                        min={0}
                        max={500}
                        value={form.margen_minimo_porcentaje}
                        onChange={(val) => setForm({ ...form, margen_minimo_porcentaje: val })}
                        placeholder="0.00"
                      />
                      <span className="perm-help">Piso protegido sobre costo.</span>
                    </label>
                    <label>
                      Precio mínimo manual (L)
                      <SmartNumberInput
                        decimals={2}
                        min={0}
                        value={form.precio_minimo}
                        onChange={(val) => setForm({ ...form, precio_minimo: val })}
                        placeholder="Automático"
                      />
                      <span className="perm-help">Vacío = cálculo automático.</span>
                    </label>
                    <label>
                      Precio mínimo de ganancia (L)
                      <SmartNumberInput
                        decimals={2}
                        min={0}
                        value={form.precio_minimo_ganancia}
                        onChange={(val) => setForm({ ...form, precio_minimo_ganancia: val })}
                        placeholder="Costo + margen mín."
                      />
                      <span className="perm-help">Dispara alerta a Gerencia si se vende por debajo.</span>
                    </label>
                  </div>

                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
                      gap: "0.75rem",
                    }}
                  >
                    <label>
                      Stock mínimo
                      <SmartNumberInput
                        decimals={2}
                        min={0}
                        value={form.stock_minimo}
                        onChange={(val) => setForm({ ...form, stock_minimo: val, minima: val })}
                        placeholder="0.00"
                      />
                    </label>
                    <label>
                      Stock máximo (opcional)
                      <SmartNumberInput
                        decimals={2}
                        min={0}
                        value={form.stock_maximo}
                        onChange={(val) => setForm({ ...form, stock_maximo: val })}
                        placeholder="Opcional"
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
                        placeholder="Ej. Pollo Rey, Toledo"
                      />
                    </label>
                  </div>

                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(165px, 1fr))",
                      gap: "0.5rem 0.75rem",
                      padding: "0.5rem 0.75rem",
                      background: "#fff",
                      borderRadius: 8,
                      border: "1px solid var(--line)",
                    }}
                  >
                    <label className="checkbox-inline" style={{ margin: 0 }}>
                      <input
                        type="checkbox"
                        checked={form.activo}
                        onChange={(e) => setForm({ ...form, activo: e.target.checked })}
                      />
                      Activo
                    </label>
                    <label className="checkbox-inline" style={{ margin: 0 }}>
                      <input
                        type="checkbox"
                        checked={form.usa_decimales}
                        onChange={(e) => setForm({ ...form, usa_decimales: e.target.checked })}
                      />
                      Usa decimales
                    </label>
                    <label className="checkbox-inline" style={{ margin: 0 }}>
                      <input
                        type="checkbox"
                        checked={form.controla_lote}
                        onChange={(e) => setForm({ ...form, controla_lote: e.target.checked })}
                      />
                      Controla lote/vence
                    </label>
                    <label className="checkbox-inline" style={{ margin: 0 }}>
                      <input
                        type="checkbox"
                        checked={form.es_servicio}
                        onChange={(e) => setForm({ ...form, es_servicio: e.target.checked })}
                      />
                      Servicio
                    </label>
                    <label className="checkbox-inline" style={{ margin: 0 }}>
                      <input
                        type="checkbox"
                        checked={form.es_especial}
                        onChange={(e) => setForm({ ...form, es_especial: e.target.checked })}
                      />
                      Especial
                    </label>
                    <label className="checkbox-inline" style={{ margin: 0 }}>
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
                </div>
              </details>

              {(() => {
                const costoNum = Number(form.costo_ultimo) || 0
                const margenNum = Math.max(0, Number(form.margen_minimo_porcentaje) || 0)
                const minGanManual = Number(form.precio_minimo_ganancia) || 0
                const pisoGan = minGanManual > 0 ? minGanManual : costoNum > 0 ? costoNum * (1 + margenNum / 100) : 0
                const baseNum = Number(form.precio_base) || 0
                const minNum = Number(form.precio_minimo) || 0
                const bajoBase = pisoGan > 0 && baseNum > 0 && baseNum < pisoGan
                const bajoMin = pisoGan > 0 && minNum > 0 && minNum < pisoGan
                if (!bajoBase && !bajoMin) return null
                return (
                  <div
                    role="alert"
                    style={{
                      padding: "0.65rem 0.85rem",
                      borderRadius: 8,
                      background: "rgba(217, 119, 6, 0.12)",
                      border: "1px solid #d97706",
                      color: "#92400e",
                      fontSize: "0.86rem",
                    }}
                  >
                    <strong>Alerta de Rentabilidad:</strong>{" "}
                    {bajoBase
                      ? `El precio de venta (L ${baseNum.toFixed(2)}) está por debajo del mínimo de ganancia (L ${pisoGan.toFixed(2)}). `
                      : ""}
                    {bajoMin
                      ? `El precio mínimo manual (L ${minNum.toFixed(2)}) está por debajo del mínimo de ganancia (L ${pisoGan.toFixed(2)}). `
                      : ""}
                    Al guardar se registrará una notificación de auditoría para Gerencia.
                  </div>
                )
              })()}

                {(() => {
                  const base = Number(form.precio_base) || 0
                  const costo = Number(form.costo_ultimo) || 0
                  const margenMin = Math.max(0, Number(form.margen_minimo_porcentaje) || 0)
                  const manualMin = Number(form.precio_minimo) || 0
                  const niveles = opciones?.niveles_precio || []
                  const maxCatPct = niveles.reduce((m, n) => Math.max(m, Number(n.descuento_porcentaje) || 0), 18)

                  let pisoCosto = 0
                  if (costo > 0) {
                    pisoCosto = Math.round(costo * (1 + margenMin / 100) * 100) / 100
                    if (margenMin > 0 && pisoCosto <= costo) pisoCosto = Math.round((costo + 0.01) * 100) / 100
                    if (base > costo) pisoCosto = Math.min(base, pisoCosto)
                    else pisoCosto = base
                  }
                  const cat5Teorico = Math.round(base * (1 - maxCatPct / 100) * 100) / 100
                  let pisoEfectivo = base
                  if (manualMin > 0) {
                    pisoEfectivo = pisoCosto > 0 ? Math.min(base, Math.max(manualMin, pisoCosto)) : Math.min(base, manualMin)
                  } else if (costo > 0 && base > costo) {
                    pisoEfectivo = Math.min(base, Math.max(cat5Teorico, pisoCosto))
                  }
                  const gananciaNormal = costo > 0 ? base - costo : null
                  const gananciaMinima = costo > 0 ? pisoEfectivo - costo : null
                  const descMaxPct = base > 0 && pisoEfectivo < base ? (((base - pisoEfectivo) / base) * 100).toFixed(2) : "0.00"
                  const enPerdida = costo > 0 && base <= costo
                  const comprimir = base > 0 && pisoEfectivo > cat5Teorico && (costo > 0 || manualMin > 0)
                  const bandaSegura = Math.max(0, base - pisoEfectivo)

                  return (
                    <div
                      style={{
                        padding: "0.75rem",
                        borderRadius: 8,
                        background: enPerdida ? "#fef2f2" : costo > 0 ? "#f0fdf4" : "#f8fafc",
                        border: `1px solid ${enPerdida ? "#ef4444" : costo > 0 ? "#86efac" : "var(--line)"}`,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.45rem" }}>
                        <strong style={{ fontSize: "0.9rem" }}>
                          Estrategia de rentabilidad y negociación (protección Cat. 1–5)
                        </strong>
                        {costo <= 0 ? (
                          <span className="badge-pill badge-warn">Sin costo registrado</span>
                        ) : enPerdida ? (
                          <span className="badge-pill badge-danger">Precio de venta ≤ costo (en pérdida)</span>
                        ) : (
                          <span className="badge-pill badge-ok">
                            Ganancia mínima garantizada: {money(gananciaMinima || 0)} (+{(((gananciaMinima || 0) / costo) * 100).toFixed(1)}%)
                          </span>
                        )}
                      </div>
                      {costo > 0 ? (
                        <div className="perm-help" style={{ display: "flex", flexWrap: "wrap", gap: "0.9rem", marginBottom: "0.5rem" }}>
                          <span>
                            Ganancia normal: <strong>{money(gananciaNormal || 0)}</strong> (+{(((gananciaNormal || 0) / costo) * 100).toFixed(1)}%)
                          </span>
                          <span>
                            Piso protegido (+{margenMin}%): <strong>{money(pisoCosto)}</strong>
                          </span>
                          <span>
                            Mínimo vendedores: <strong>{money(pisoEfectivo)}</strong> (-{descMaxPct}% máx.)
                          </span>
                        </div>
                      ) : (
                        <p className="perm-help" style={{ margin: "0 0 0.5rem" }}>
                          Registra el <strong>Precio de costo</strong> para calcular la ganancia estimada y habilitar descuentos automáticos seguros en la app móvil (sin riesgo de vender en pérdida).
                        </p>
                      )}
                      {base > 0 && niveles.length > 0 ? (
                        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(110px, 1fr))", gap: "0.4rem" }}>
                          {niveles.map((n) => {
                            const pctT = Number(n.descuento_porcentaje) || 0
                            const precioN =
                              comprimir && maxCatPct > 0
                                ? Math.max(pisoEfectivo, Math.round((base - bandaSegura * (pctT / maxCatPct)) * 100) / 100)
                                : Math.round(base * (1 - pctT / 100) * 100) / 100
                            const pctReal = base > 0 ? (((base - precioN) / base) * 100).toFixed(1) : "0.0"
                            const ganN = costo > 0 ? precioN - costo : null
                            return (
                              <div
                                key={n.id}
                                style={{
                                  background: "#fff",
                                  border: "1px solid var(--line)",
                                  borderRadius: 6,
                                  padding: "0.35rem 0.5rem",
                                  fontSize: "0.78rem",
                                }}
                              >
                                <div className="muted">
                                  Cat. {n.nivel} ({Number(pctReal) === 0 ? "Base" : `-${pctReal}%`})
                                </div>
                                <div>
                                  <strong>{money(precioN)}</strong>
                                </div>
                                {ganN !== null ? (
                                  <div style={{ color: ganN > 0 ? "#15803d" : "#b91c1c", fontSize: "0.73rem" }}>
                                    Gana {money(ganN)}
                                  </div>
                                ) : null}
                              </div>
                            )
                          })}
                        </div>
                      ) : null}
                    </div>
                  )
                })()}

                <div className="actions">
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : editing ? "Guardar cambios" : "Registrar artículo"}
                  </button>
                  <button type="button" className="button button-quiet" onClick={() => setShowForm(false)}>
                    Cancelar
                  </button>
                </div>
              </form>

              {editing ? (
                <details
                  key={`prod-barcodes-${editing.id}`}
                  open
                  style={{
                    marginTop: "1rem",
                    border: "1px solid var(--line)",
                    borderRadius: 8,
                    padding: "0.85rem",
                    background: "#f8fafc",
                  }}
                >
                  <summary style={{ cursor: "pointer", fontWeight: 700 }}>
                    Códigos de barras y peso variable (
                    {(editing.codigos_barra ?? []).length} código
                    {(editing.codigos_barra ?? []).length === 1 ? "" : "s"} ·{" "}
                    {(editing.reglas_peso_variable ?? []).length} regla
                    {(editing.reglas_peso_variable ?? []).length === 1 ? "" : "s"})
                  </summary>

                  <div className="stack" style={{ marginTop: "0.85rem", gap: "1rem" }}>
                    {/* Sub-sección 1: Múltiples códigos de barras */}
                    <div
                      className="stack"
                      style={{
                        gap: "0.6rem",
                        padding: "0.75rem",
                        background: "#fff",
                        borderRadius: 8,
                        border: "1px solid var(--line)",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
                        <strong>Códigos de barras asociados</strong>
                        <span className="perm-help">Escanea con pistola + Enter para agregar sin cerrar.</span>
                      </div>

                      <ErrorAlert error={barcodeError} onDismiss={() => setBarcodeError(null)} />
                      {barcodeSuccess ? (
                        <p style={{ margin: 0, fontSize: "0.84rem", color: "#15803d", fontWeight: 600 }}>
                          ✓ {barcodeSuccess}
                        </p>
                      ) : null}

                      <div
                        style={{
                          display: "grid",
                          gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
                          gap: "0.6rem",
                          alignItems: "end",
                        }}
                      >
                        <label style={{ margin: 0 }}>
                          Código (Enter) *
                          <input
                            ref={newBarcodeInputRef}
                            value={newBarcodeCode}
                            onChange={(e) => setNewBarcodeCode(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key !== "Enter") return
                              e.preventDefault()
                              e.stopPropagation()
                              void onAddCodigoBarra()
                            }}
                            placeholder="Escanea o escribe…"
                            autoComplete="off"
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Empaque
                          <select
                            value={newBarcodeEmpaque}
                            onChange={(e) => setNewBarcodeEmpaque(e.target.value as TipoEmpaque)}
                          >
                            {TIPO_EMPAQUE_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label style={{ margin: 0 }}>
                          Factor conv.
                          <SmartNumberInput
                            decimals={3}
                            min={0.001}
                            value={newBarcodeFactor}
                            onChange={setNewBarcodeFactor}
                            onEnter={() => void onAddCodigoBarra()}
                            placeholder="1"
                          />
                        </label>
                        <label className="checkbox-inline" style={{ margin: 0, paddingBottom: "0.35rem" }}>
                          <input
                            type="checkbox"
                            checked={newBarcodePrincipal}
                            onChange={(e) => setNewBarcodePrincipal(e.target.checked)}
                          />
                          Principal
                        </label>
                        <div>
                          <button
                            type="button"
                            className="button button-sm"
                            disabled={barcodeBusy}
                            onClick={() => void onAddCodigoBarra()}
                          >
                            {barcodeBusy ? "Agregando…" : "+ Agregar código"}
                          </button>
                        </div>
                      </div>

                      <div className="table-scroll">
                        <table className="table-compact">
                          <thead>
                            <tr>
                              <th>Código</th>
                              <th>Empaque</th>
                              <th className="num">Factor</th>
                              <th>Estado</th>
                              <th>Acciones</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(editing.codigos_barra ?? []).length === 0 ? (
                              <tr>
                                <td colSpan={5} className="muted">
                                  No hay códigos de barras adicionales registrados.
                                </td>
                              </tr>
                            ) : (
                              (editing.codigos_barra ?? []).map((cb) => (
                                <tr key={cb.id}>
                                  <td className="code-mono">
                                    <strong>{cb.codigo}</strong>
                                  </td>
                                  <td>{cb.tipo_empaque_label || cb.tipo_empaque}</td>
                                  <td className="num">{Number(cb.factor_conversion)}</td>
                                  <td>
                                    {cb.es_principal ? (
                                      <span className="badge-pill badge-ok">Principal</span>
                                    ) : (
                                      <span className="badge-pill badge-muted">Alterno</span>
                                    )}
                                  </td>
                                  <td>
                                    <div className="table-actions">
                                      {!cb.es_principal ? (
                                        <button
                                          type="button"
                                          className="button button-quiet button-sm"
                                          disabled={barcodeBusy}
                                          onClick={() => void onSetPrincipalCodigoBarra(cb.id)}
                                        >
                                          Principal
                                        </button>
                                      ) : null}
                                      <button
                                        type="button"
                                        className="button button-danger button-sm"
                                        disabled={barcodeBusy}
                                        onClick={() => void onDeleteCodigoBarra(cb.id, cb.codigo)}
                                      >
                                        Eliminar
                                      </button>
                                    </div>
                                  </td>
                                </tr>
                              ))
                            )}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {/* Sub-sección 2: Reglas de peso variable */}
                    <div
                      className="stack"
                      style={{
                        gap: "0.6rem",
                        padding: "0.75rem",
                        background: "#fff",
                        borderRadius: 8,
                        border: "1px solid var(--line)",
                      }}
                    >
                      <div>
                        <strong>Reglas de código con peso variable (báscula / etiquetas)</strong>
                        <p className="perm-help" style={{ margin: "0.15rem 0 0" }}>
                          Extrae automáticamente el peso de códigos de barras por prefijo y posición (índice base 0).
                        </p>
                      </div>

                      <ErrorAlert error={reglaError} onDismiss={() => setReglaError(null)} />
                      {reglaSuccess ? (
                        <p style={{ margin: 0, fontSize: "0.84rem", color: "#15803d", fontWeight: 600 }}>
                          ✓ {reglaSuccess}
                        </p>
                      ) : null}

                      <form
                        onSubmit={onAddReglaPeso}
                        noValidate
                        style={{
                          display: "grid",
                          gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
                          gap: "0.6rem",
                          alignItems: "end",
                        }}
                      >
                        <label style={{ margin: 0 }}>
                          Nombre
                          <input
                            value={reglaNombre}
                            onChange={(e) => setReglaNombre(e.target.value)}
                            placeholder="Ej. Báscula EAN13"
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Prefijo *
                          <input
                            value={reglaPrefijo}
                            onChange={(e) => setReglaPrefijo(e.target.value)}
                            placeholder="Ej. 20"
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Long. total
                          <SmartNumberInput
                            decimals={0}
                            min={1}
                            value={reglaLongitudTotal}
                            onChange={setReglaLongitudTotal}
                            placeholder="Opcional"
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Peso inicio *
                          <SmartNumberInput
                            decimals={0}
                            min={0}
                            value={reglaPesoInicio}
                            onChange={setReglaPesoInicio}
                            placeholder="Ej. 7"
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Peso long. *
                          <SmartNumberInput
                            decimals={0}
                            min={1}
                            value={reglaPesoLongitud}
                            onChange={setReglaPesoLongitud}
                            placeholder="Ej. 5"
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Decimales *
                          <SmartNumberInput
                            decimals={0}
                            min={0}
                            max={6}
                            value={reglaPesoDecimales}
                            onChange={setReglaPesoDecimales}
                            placeholder="2"
                          />
                        </label>
                        <div>
                          <button type="submit" className="button button-sm" disabled={reglaBusy}>
                            {reglaBusy ? "Guardando…" : "+ Agregar regla"}
                          </button>
                        </div>
                      </form>

                      <div className="table-scroll">
                        <table className="table-compact">
                          <thead>
                            <tr>
                              <th>Nombre</th>
                              <th>Prefijo</th>
                              <th className="num">Long. total</th>
                              <th className="num">Inicio</th>
                              <th className="num">Long. peso</th>
                              <th className="num">Decimales</th>
                              <th>Acciones</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(editing.reglas_peso_variable ?? []).length === 0 ? (
                              <tr>
                                <td colSpan={7} className="muted">
                                  No hay reglas de peso variable configuradas.
                                </td>
                              </tr>
                            ) : (
                              (editing.reglas_peso_variable ?? []).map((r) => (
                                <tr key={r.id}>
                                  <td>{r.nombre || "—"}</td>
                                  <td className="code-mono">
                                    <strong>{r.prefijo}</strong>
                                  </td>
                                  <td className="num">{r.longitud_total ?? "Libre"}</td>
                                  <td className="num">{r.peso_inicio}</td>
                                  <td className="num">{r.peso_longitud}</td>
                                  <td className="num">{r.peso_decimales}</td>
                                  <td>
                                    <button
                                      type="button"
                                      className="button button-danger button-sm"
                                      disabled={reglaBusy}
                                      onClick={() => void onDeleteReglaPeso(r.id)}
                                    >
                                      Eliminar
                                    </button>
                                  </td>
                                </tr>
                              ))
                            )}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                </details>
              ) : (
                <p className="perm-help" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                  Guarda el artículo primero para asociar múltiples códigos de barra y reglas de peso variable.
                </p>
              )}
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
                  <div
                    style={{
                      display: "flex",
                      flexWrap: "wrap",
                      gap: "0.85rem",
                      padding: "0.6rem 0.75rem",
                      borderRadius: 8,
                      background: "#f8fafc",
                      border: "1px solid var(--line)",
                      marginBottom: "0.75rem",
                      fontSize: "0.85rem",
                    }}
                  >
                    <span>
                      Costo ref.:{" "}
                      <strong>
                        {Number(pricingProduct.costo_referencia || 0) > 0
                          ? money(pricingProduct.costo_referencia || "0")
                          : "Sin costo"}
                      </strong>
                    </span>
                    <span>
                      Precio lista: <strong>{money(pricingProduct.precio_base)}</strong>
                    </span>
                    <span>
                      Mínimo seguro vendedores:{" "}
                      <strong>{money(pricingProduct.precio_piso || pricingProduct.precio_base)}</strong>
                      {Number(pricingProduct.descuento_maximo_porcentaje || 0) > 0
                        ? ` (-${pricingProduct.descuento_maximo_porcentaje}%)`
                        : ""}
                    </span>
                    {pricingProduct.ganancia_base !== null && pricingProduct.ganancia_base !== undefined ? (
                      <span style={{ color: Number(pricingProduct.ganancia_base) > 0 ? "#15803d" : "#b91c1c" }}>
                        Ganancia base: <strong>{money(pricingProduct.ganancia_base)}</strong> (+
                        {pricingProduct.margen_base_porcentaje}%)
                      </span>
                    ) : null}
                  </div>

                  <div>
                    <p className="perm-help" style={{ marginBottom: "0.45rem" }}>
                      <strong>Escala protegida de 5 categorías de precio</strong> (nunca por debajo del costo +{" "}
                      {pricingProduct.margen_minimo_porcentaje || "5.00"}% margen mínimo; haz clic para aplicar):
                    </p>
                    <div className="tier-grid">
                      {(pricingProduct.precios_niveles && pricingProduct.precios_niveles.length > 0
                        ? pricingProduct.precios_niveles
                        : (opciones?.niveles_precio || []).map((n) => {
                            const base = Number(pricingProduct.precio_base) || 0
                            const pct = Number(n.descuento_porcentaje) || 0
                            return {
                              nivel: n.nivel,
                              nombre: n.nombre,
                              descuento_teorico_porcentaje: String(pct),
                              descuento_porcentaje: String(pct),
                              precio: (base * (1 - pct / 100)).toFixed(2),
                              ganancia_unitaria: null,
                              margen_sobre_costo_pct: null,
                              protegido_por_costo: false,
                            }
                          })
                      ).map((n) => {
                        const pctReal = Number(n.descuento_porcentaje) || 0
                        return (
                          <button
                            key={n.nivel}
                            type="button"
                            className="tier-chip"
                            onClick={() => setPriceValue(n.precio)}
                          >
                            <span className="perm-help">
                              Cat. {n.nivel} ({pctReal === 0 ? "Base" : `-${pctReal}%`})
                            </span>
                            <strong>{money(n.precio)}</strong>
                            {n.ganancia_unitaria !== null ? (
                              <span
                                style={{
                                  fontSize: "0.72rem",
                                  color: Number(n.ganancia_unitaria) > 0 ? "#15803d" : "#b91c1c",
                                }}
                              >
                                Gana {money(n.ganancia_unitaria)} (+{n.margen_sobre_costo_pct}%)
                              </span>
                            ) : null}
                            {n.protegido_por_costo ? (
                              <span className="badge-pill badge-ok" style={{ fontSize: "0.65rem", marginTop: 2 }}>
                                Protegido
                              </span>
                            ) : null}
                          </button>
                        )
                      })}
                    </div>
                  </div>
              {canPrice ? (
                <form
                  onSubmit={onSaveCustomerPrice}
                  noValidate
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))",
                    gap: "0.75rem",
                    alignItems: "end",
                    padding: "0.75rem",
                    background: "#f8fafc",
                    borderRadius: 8,
                    border: "1px solid var(--line)",
                    margin: "0.75rem 0",
                  }}
                >
                  <label style={{ margin: 0 }}>
                    Cliente
                    <SearchableSelect
                      value={priceClientId}
                      onChange={setPriceClientId}
                      placeholder="Selecciona un cliente…"
                      searchPlaceholder="Buscar por código o nombre…"
                      options={(opciones?.clientes ?? []).map((c) => ({
                        value: String(c.id),
                        label: `${c.codigo ? `${c.codigo} · ` : ""}${c.nombre}`,
                        keywords: c.codigo ?? "",
                      }))}
                    />
                  </label>
                  <label style={{ margin: 0 }}>
                    Precio especial (L)
                    <SmartNumberInput
                      decimals={2}
                      min={0.01}
                      value={priceValue}
                      onChange={setPriceValue}
                      placeholder="0.00"
                      required
                    />
                  </label>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Guardar precio"}
                  </button>
                </form>
              ) : null}
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <SortableTh label="Cliente" sortKey="cliente_nombre" sortConfig={pricingSort} onSort={sortPricing} />
                      <SortableTh label="Precio" sortKey="precio" sortConfig={pricingSort} onSort={sortPricing} align="right" />
                      {canPrice ? <th>Acción</th> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {sortedPricing.length === 0 ? (
                      <tr>
                        <td colSpan={canPrice ? 3 : 2}>Sin precios especiales; usa precio de lista ({money(pricingProduct.precio_base)}).</td>
                      </tr>
                    ) : (
                      sortedPricing.map((pr) => (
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

          <TableFullscreenContainer title="Productos">
            <div className="stack">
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
              <table className="table-compact">
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Código" sortKey="codigo" sortConfig={prodSort} onSort={sortProducts} />
                    <SortableTh label="Descripción" sortKey="nombre" sortConfig={prodSort} onSort={sortProducts} />
                    <SortableTh label="Categoría" sortKey="categoria" sortConfig={prodSort} onSort={sortProducts} />
                    <SortableTh label="UM" sortKey="unidad_codigo" sortConfig={prodSort} onSort={sortProducts} />
                    <SortableTh label="Costo" sortKey="costo_referencia" sortConfig={prodSort} onSort={sortProducts} align="right" />
                    <SortableTh label="Precio venta" sortKey="precio_base" sortConfig={prodSort} onSort={sortProducts} align="right" />
                    <SortableTh label="Mín. vendedores" sortKey="precio_minimo_vendedor" sortConfig={prodSort} onSort={sortProducts} align="right" />
                    <SortableTh label="Mínima" sortKey="existencia_minima" sortConfig={prodSort} onSort={sortProducts} align="right" />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={prodSort} onSort={sortProducts} />
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedProducts.map((prod, idx) => (
                    <tr key={prod.id}>
                      <td className="muted">{(page - 1) * 25 + idx + 1}</td>
                      <td className="code-mono">
                        {prod.codigo ? prod.codigo : <span className="badge-pill badge-muted">Sin código</span>}
                      </td>
                      <td>
                        <strong>{prod.nombre}</strong>
                        {(prod.codigos_barra?.length ?? 0) > 0 || (prod.reglas_peso_variable?.length ?? 0) > 0 ? (
                          <div className="perm-help" style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", marginTop: "0.15rem" }}>
                            {(prod.codigos_barra?.length ?? 0) > 0 ? (
                              <span className="badge-pill badge-muted" style={{ fontSize: "0.7rem" }}>
                                {prod.codigos_barra!.length} cód. barra
                              </span>
                            ) : null}
                            {(prod.reglas_peso_variable?.length ?? 0) > 0 ? (
                              <span className="badge-pill badge-info" style={{ fontSize: "0.7rem" }}>
                                {prod.reglas_peso_variable!.length} peso var.
                              </span>
                            ) : null}
                          </div>
                        ) : null}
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
                      <td className="num">
                        {Number(prod.costo_referencia || 0) > 0 ? (
                          <div>
                            <span>{money(prod.costo_referencia || "0")}</span>
                            {prod.ganancia_base !== null && prod.ganancia_base !== undefined ? (
                              <div
                                className="perm-help"
                                style={{ color: Number(prod.ganancia_base) > 0 ? "#15803d" : "#b91c1c" }}
                              >
                                +{prod.margen_base_porcentaje}%
                              </div>
                            ) : null}
                          </div>
                        ) : (
                          <span className="badge-pill badge-muted">Sin costo</span>
                        )}
                      </td>
                      <td className="num">{money(prod.precio_base)}</td>
                      <td className="num">
                        {Number(prod.descuento_maximo_porcentaje || 0) > 0 ? (
                          <div>
                            <strong>{money(prod.precio_piso || prod.precio_base)}</strong>
                            <div className="perm-help">-{prod.descuento_maximo_porcentaje}% máx.</div>
                          </div>
                        ) : (
                          <span className="muted" title="Usa precio de venta como piso">
                            {money(prod.precio_piso || prod.precio_base)}
                          </span>
                        )}
                      </td>
                      <td className="num">
                        <div>{Number(prod.stock_minimo ?? prod.minima ?? 0).toLocaleString("es-HN")}</div>
                        {prod.stock_maximo !== null && prod.stock_maximo !== undefined && prod.stock_maximo !== "" ? (
                          <div className="perm-help">máx. {Number(prod.stock_maximo).toLocaleString("es-HN")}</div>
                        ) : null}
                      </td>
                      <td>
                        <span className={prod.activo ? "badge-pill badge-ok" : "badge-pill badge-muted"}>
                          {prod.activo ? "Activo" : "Inactivo"}
                        </span>
                      </td>
                      <td>
                        <div className="table-actions">
                          {canManage ? (
                            <button
                              type="button"
                              className="button button-quiet button-sm"
                              onClick={() => openEditProduct(prod)}
                            >
                              Editar
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="button button-quiet button-sm"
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
          </TableFullscreenContainer>
        </div>
      ) : null}

      {tab === "categorias" ? (
        <div className="stack">
          <Modal
            open={showCatModal && canManage}
            onClose={() => {
              setShowCatModal(false)
              setCatEditId(null)
            }}
            title={catEditId ? `Editar categoría: ${catNombre}` : "Nueva categoría"}
            maxWidthClass="max-w-lg"
          >
            <form className="stack" onSubmit={onSaveCategory} noValidate>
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
                <input
                  value={catNotas}
                  onChange={(e) => setCatNotas(e.target.value)}
                  placeholder="Descripción opcional"
                />
              </label>
              <div
                style={{
                  display: "flex",
                  gap: "1rem",
                  flexWrap: "wrap",
                  padding: "0.5rem 0.75rem",
                  background: "#f8fafc",
                  borderRadius: 8,
                  border: "1px solid var(--line)",
                }}
              >
                <label className="checkbox-inline" style={{ margin: 0 }}>
                  <input type="checkbox" checked={catActiva} onChange={(e) => setCatActiva(e.target.checked)} />
                  Activa
                </label>
                <label className="checkbox-inline" style={{ margin: 0 }}>
                  <input type="checkbox" checked={catPendiente} onChange={(e) => setCatPendiente(e.target.checked)} />
                  Pendiente de confirmación
                </label>
              </div>
              <div className="actions">
                <button type="submit" className="button" disabled={saving}>
                  {saving ? "Guardando…" : catEditId ? "Guardar cambios" : "Crear categoría"}
                </button>
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={() => {
                    setShowCatModal(false)
                    setCatEditId(null)
                    setCatNombre("")
                    setCatNotas("")
                  }}
                >
                  Cancelar
                </button>
              </div>
            </form>
          </Modal>

          <section className="panel">
            <div className="actions" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem", flexWrap: "wrap", gap: "0.5rem" }}>
              <p className="perm-help" style={{ margin: 0, maxWidth: "72ch" }}>
                Nota: PROG CARNE y PROGCARNE se mantienen separadas hasta confirmación de gerencia. Los valores "9" y "unico" permanecen marcados como pendientes de revisión.
              </p>
              {canManage ? (
                <button
                  type="button"
                  className="button"
                  onClick={() => {
                    setCatEditId(null)
                    setCatNombre("")
                    setCatNotas("")
                    setCatActiva(true)
                    setCatPendiente(false)
                    setShowCatModal(true)
                  }}
                >
                  + Nueva categoría
                </button>
              ) : null}
            </div>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Categoría" sortKey="nombre" sortConfig={catSort} onSort={sortCategorias} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={catSort} onSort={sortCategorias} />
                    <SortableTh label="Confirmados" sortKey="productos_confirmados" sortConfig={catSort} onSort={sortCategorias} align="right" />
                    <SortableTh label="Sugeridos" sortKey="productos_sugeridos" sortConfig={catSort} onSort={sortCategorias} align="right" />
                    <SortableTh label="Notas" sortKey="notas" sortConfig={catSort} onSort={sortCategorias} />
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedCategorias.map((cat) => (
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
                                  setShowCatModal(true)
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
                  <SortableTh label="Nivel" sortKey="nivel" sortConfig={tierSort} onSort={sortNiveles} />
                  <SortableTh label="Nombre de la categoría" sortKey="nombre" sortConfig={tierSort} onSort={sortNiveles} />
                  <SortableTh label="Descuento (%)" sortKey="descuento_porcentaje" sortConfig={tierSort} onSort={sortNiveles} align="right" />
                  <th className="num">Ejemplo (Base L 100.00)</th>
                  <SortableTh label="Notas" sortKey="notas" sortConfig={tierSort} onSort={sortNiveles} />
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {sortedNiveles.map((n) => {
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
                        <SmartNumberInput
                          decimals={2}
                          min={0}
                          max={90}
                          style={{ width: "95px", textAlign: "right" }}
                          value={draft.descuento_porcentaje}
                          onChange={(val) =>
                            setTierDrafts({
                              ...tierDrafts,
                              [n.id]: { ...draft, descuento_porcentaje: val },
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
