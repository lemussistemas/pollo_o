import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api, resolveError } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"
import { Modal } from "../components/Modal.tsx"
import { EstadoCuentaClienteModal } from "../components/EstadoCuentaClienteModal.tsx"
import { ClientesMap } from "../components/ClientesMap.tsx"
import { PreciosEspecialesPanel } from "../components/PreciosEspecialesPanel.tsx"
import { SearchableSelect } from "../components/SearchableSelect.tsx"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"
import type { Cliente, ClienteOpciones, Paginated, SolicitudCredito } from "../types.ts"

type NivelPrecio = {
  id: number
  nivel: number
  nombre: string
  descuento_porcentaje: string
  notas: string
}

type ClientePrecioItem = {
  id: number
  producto_id: number
  producto_codigo: string
  producto_nombre: string
  precio_base: string
  precio: string
}

type ProductoCatalogoItem = {
  id: number
  codigo: string
  nombre: string
  precio_base: string
  existencia_bodega?: number
}

type ClientePreciosPayload = {
  cliente_id: number
  niveles_precio: NivelPrecio[]
  precios: ClientePrecioItem[]
  productos: ProductoCatalogoItem[]
}

function detectDiscountCategory(precioBaseStr: string, precioEspecialStr: string, niveles: NivelPrecio[]): string {
  const base = Number(precioBaseStr)
  const special = Number(precioEspecialStr)
  if (!Number.isFinite(base) || base <= 0 || !Number.isFinite(special)) return "Personalizado"
  for (const n of niveles) {
    const pct = Number(n.descuento_porcentaje) || 0
    const expected = Number((base * (1 - pct / 100)).toFixed(2))
    if (Math.abs(special - expected) <= 0.015) {
      return pct === 0 ? `Cat. ${n.nivel} (Base)` : `Cat. ${n.nivel} (-${Number(pct)}%)`
    }
  }
  return "Personalizado"
}

function money(val: string | number | null) {
  if (val === null || val === undefined || val === "") return "—"
  const n = Number(val)
  if (Number.isNaN(n)) return String(val)
  return n.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function shortDate(val: string | null | undefined) {
  if (!val) return ""
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

export function ClientsPage() {
  const { user, can } = useAuth()
  const allowed = can("clientes.ver")
  const canManage = can("clientes.gestionar", "own")
  const canCredit = can("clientes.credito", "operate")
  const canPrice = can("productos.precios", "operate")
  const isSellerOnly = user?.role?.code === "vendedor"

  const [tab, setTab] = useState<"clientes" | "creditos" | "precios_especiales" | "mapa">("clientes")
  const [opciones, setOpciones] = useState<ClienteOpciones | null>(null)
  const [pageData, setPageData] = useState<Paginated<Cliente> | null>(null)
  const [solicitudes, setSolicitudes] = useState<SolicitudCredito[]>([])
  const [allCreditClients, setAllCreditClients] = useState<Cliente[]>([])
  const [page, setPage] = useState(1)

  // Filters
  const [q, setQ] = useState("")
  const [puntoFilter, setPuntoFilter] = useState("")
  const [zonaFilter, setZonaFilter] = useState("")
  const [rutaFilter, setRutaFilter] = useState("")
  const [creditoFilter, setCreditoFilter] = useState("")

  // New/edit client form
  const [showForm, setShowForm] = useState(false)
  const [editing, setEditing] = useState<Cliente | null>(null)
  const [nombre, setNombre] = useState("")
  const [telefono, setTelefono] = useState("")
  const [phoneWarning, setPhoneWarning] = useState("")
  const [zona, setZona] = useState("24_de_mayo")
  const [ruta, setRuta] = useState("olanchito")
  const [puntoId, setPuntoId] = useState("")
  const [vendedorId, setVendedorId] = useState("")
  const [direccion, setDireccion] = useState("")
  const [rtn, setRtn] = useState("")
  const [diaRuta, setDiaRuta] = useState("")
  const [notas, setNotas] = useState("")
  const [creditoHab, setCreditoHab] = useState(false)
  const [limiteCredito, setLimiteCredito] = useState("")
  const [diasCredito, setDiasCredito] = useState("15")
  const [latitud, setLatitud] = useState("")
  const [longitud, setLongitud] = useState("")
  const [categoriaPrecio, setCategoriaPrecio] = useState("1")
  const [gpsLoading, setGpsLoading] = useState(false)
  const [gpsError, setGpsError] = useState("")

  // Optional assigned equipment
  const [tieneEquipo, setTieneEquipo] = useState(false)
  const [equipoModo, setEquipoModo] = useState<"nuevo" | "existente">("nuevo")
  const [equipoAsignacionId, setEquipoAsignacionId] = useState("")
  const [equipoTipo, setEquipoTipo] = useState("congelador")
  const [equipoDescripcion, setEquipoDescripcion] = useState("")
  const [equipoSerie, setEquipoSerie] = useState("")
  const [equipoSku, setEquipoSku] = useState("")
  const [equipoToma, setEquipoToma] = useState("pendiente")
  const [equipoLatitud, setEquipoLatitud] = useState("")
  const [equipoLongitud, setEquipoLongitud] = useState("")

  // Credit request form
  const [reqClienteId, setReqClienteId] = useState("")
  const [reqMonto, setReqMonto] = useState("")
  const [reqMotivo, setReqMotivo] = useState("")
  const [resolveComment, setResolveComment] = useState<Record<number, string>>({})
  const [resolveAmount, setResolveAmount] = useState<Record<number, string>>({})

  // Client special prices (inside Edit Client modal)
  const [clientPricesData, setClientPricesData] = useState<ClientePreciosPayload | null>(null)
  const [loadingPrices, setLoadingPrices] = useState(false)
  const [priceProdId, setPriceProdId] = useState("")
  const [priceTier, setPriceTier] = useState("manual")
  const [priceManual, setPriceManual] = useState("")
  const [priceSaving, setPriceSaving] = useState(false)
  const [priceError, setPriceError] = useState("")

  const [error, setError] = useState<ErrorAlertValue>(null)
  const [warning, setWarning] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)
  const [estadoCuentaCliente, setEstadoCuentaCliente] = useState<{ id: number; nombre: string } | null>(null)

  const loadOpciones = useCallback(async () => {
    const data = await api<ClienteOpciones>("/api/clientes/opciones/")
    setOpciones(data)
    if (!puntoId && data.puntos.length > 0) {
      setPuntoId(String(data.puntos[0].id))
    }
  }, [puntoId])

  const loadClients = useCallback(async () => {
    const params = new URLSearchParams({ page: String(page) })
    if (q.trim()) params.set("q", q.trim())
    if (puntoFilter) params.set("punto", puntoFilter)
    if (zonaFilter) params.set("zona", zonaFilter)
    if (rutaFilter) params.set("ruta", rutaFilter)
    if (creditoFilter) params.set("credito", creditoFilter)
    const data = await api<Paginated<Cliente>>(`/api/clientes/?${params.toString()}`)
    setPageData(data)
  }, [page, q, puntoFilter, zonaFilter, rutaFilter, creditoFilter])

  const loadSolicitudes = useCallback(async () => {
    const data = await api<SolicitudCredito[]>("/api/clientes/creditos/solicitudes/")
    setSolicitudes(data)
  }, [])

  const loadAllCreditClients = useCallback(async () => {
    const first = await api<Paginated<Cliente>>("/api/clientes/?page=1")
    const collected = [...(first.results ?? [])]
    const total = first.count ?? collected.length
    const pageSize = collected.length || 25
    const pages = Math.ceil(total / pageSize)
    if (pages > 1) {
      const rest = await Promise.all(
        Array.from({ length: pages - 1 }, (_, idx) =>
          api<Paginated<Cliente>>(`/api/clientes/?page=${idx + 2}`),
        ),
      )
      for (const r of rest) {
        collected.push(...(r.results ?? []))
      }
    }
    setAllCreditClients(collected)
  }, [])

  useEffect(() => {
    if (!allowed) return
    void loadOpciones().catch((e: unknown) =>
      setError(resolveError(e, "No se pudieron cargar las opciones.")),
    )
  }, [allowed, loadOpciones])

  useEffect(() => {
    if (!allowed) return
    void loadClients().catch((e: unknown) =>
      setError(resolveError(e, "No se pudieron cargar los clientes.")),
    )
  }, [allowed, loadClients])

  useEffect(() => {
    if (!allowed) return
    void loadSolicitudes().catch(() => {})
  }, [allowed, loadSolicitudes])

  useEffect(() => {
    if (!allowed || !canManage) return
    void loadAllCreditClients().catch(() => {})
  }, [allowed, canManage, loadAllCreditClients])

  const { sortedItems: sortedClientes, sortConfig: cliSort, requestSort: sortCli } = useSortableData(
    pageData?.results ?? [],
    {
      zona: (c) => c.zona_label || c.ruta_label || "",
      punto: (c) => c.punto?.name || "",
      credito: (c) => (c.credito_habilitado ? Number(c.limite_credito || 0) : -1),
    },
  )

  const { sortedItems: sortedSolicitudes, sortConfig: solSort, requestSort: sortSol } = useSortableData(
    solicitudes,
    {
      solicitante: (s) => s.solicitado_por?.full_name || "",
      estado: (s) => s.estado_label || s.estado || "",
    },
  )

  if (!allowed) return <Navigate to="/" replace />

  async function checkDuplicatePhone(value: string) {
    const cleaned = value.trim()
    if (!cleaned) {
      setPhoneWarning("")
      return
    }
    try {
      const exclude = editing ? `&excluir=${editing.id}` : ""
      const res = await api<{ duplicado: boolean; coincidencias: { nombre: string; codigo: string }[] }>(
        `/api/clientes/verificar-telefono/?telefono=${encodeURIComponent(cleaned)}${exclude}`,
      )
      if (res.duplicado) {
        const names = res.coincidencias.map((c) => `${c.nombre} (${c.codigo})`).join(", ")
        setPhoneWarning(`Ya existe un cliente registrado con este teléfono: ${names}.`)
      } else {
        setPhoneWarning("")
      }
    } catch {
      setPhoneWarning("")
    }
  }

  const loadClientPrices = useCallback(async (clienteId: number) => {
    setLoadingPrices(true)
    setPriceError("")
    try {
      const data = await api<ClientePreciosPayload>(`/api/clientes/${clienteId}/precios/`)
      setClientPricesData(data)
    } catch (cause: unknown) {
      setPriceError(cause instanceof ApiError ? cause.message : "No se pudieron cargar los precios especiales.")
    } finally {
      setLoadingPrices(false)
    }
  }, [])

  function openNewClient() {
    setEditing(null)
    setClientPricesData(null)
    setPriceProdId("")
    setPriceTier("manual")
    setPriceManual("")
    setPriceError("")
    setNombre("")
    setTelefono("")
    setPhoneWarning("")
    setZona("24_de_mayo")
    setRuta("olanchito")
    setPuntoId(opciones?.puntos[0] ? String(opciones.puntos[0].id) : "")
    setVendedorId("")
    setDireccion("")
    setRtn("")
    setDiaRuta("")
    setNotas("")
    setCreditoHab(false)
    setLimiteCredito("")
    setDiasCredito("15")
    setLatitud("")
    setLongitud("")
    setCategoriaPrecio("1")
    setGpsError("")
    setTieneEquipo(false)
    setEquipoModo("nuevo")
    setEquipoAsignacionId("")
    setEquipoTipo("congelador")
    setEquipoDescripcion("")
    setEquipoSerie("")
    setEquipoSku("")
    setEquipoToma("pendiente")
    setEquipoLatitud("")
    setEquipoLongitud("")
    setShowForm(true)
    setError(null)
    setWarning("")
    setSuccess("")
  }

  function openEditClient(c: Cliente) {
    setEditing(c)
    setNombre(c.nombre)
    setTelefono(c.telefono || "")
    setPhoneWarning("")
    setZona(c.zona || "24_de_mayo")
    setRuta(c.ruta || "olanchito")
    setPuntoId(String(c.punto.id))
    setVendedorId(c.vendedor ? String(c.vendedor.id) : "")
    setDireccion(c.direccion || "")
    setRtn(c.rtn || "")
    setDiaRuta(c.dia_ruta || "")
    setNotas(c.notas || "")
    setCreditoHab(c.credito_habilitado)
    setLimiteCredito(c.limite_credito || "")
    setDiasCredito(String(c.dias_credito ?? 15))
    setLatitud(c.latitud || "")
    setLongitud(c.longitud || "")
    setCategoriaPrecio(String(c.categoria_precio || 1))
    setGpsError("")
    setTieneEquipo(false)
    setEquipoModo("nuevo")
    setEquipoAsignacionId("")
    setEquipoTipo("congelador")
    setEquipoDescripcion("")
    setEquipoSerie("")
    setEquipoSku("")
    setEquipoToma("pendiente")
    setEquipoLatitud("")
    setEquipoLongitud("")
    setShowForm(true)
    setError(null)
    setWarning("")
    setSuccess("")
    setPriceProdId("")
    setPriceTier("manual")
    setPriceManual("")
    setPriceError("")
    void loadClientPrices(c.id)
  }

  const productSelectOptions = useMemo(() => {
    return (clientPricesData?.productos || []).map((p) => {
      const stock = p.existencia_bodega ?? 0
      return {
        value: String(p.id),
        label: p.codigo ? `${p.codigo} · ${p.nombre}` : p.nombre,
        sublabel: stock > 0 ? `★ En bodega: ${stock} · Base: ${money(p.precio_base)}` : `Base: ${money(p.precio_base)}`,
        keywords: `${p.codigo} ${p.nombre}`,
      }
    })
  }, [clientPricesData])

  function handlePriceProductChange(nextProdId: string) {
    setPriceProdId(nextProdId)
    setPriceError("")
    const prod = clientPricesData?.productos.find((p) => String(p.id) === nextProdId)
    if (!prod) {
      setPriceManual("")
      return
    }
    if (priceTier !== "manual" && clientPricesData) {
      const tierObj = clientPricesData.niveles_precio.find((n) => String(n.nivel) === priceTier)
      if (tierObj) {
        const pct = Number(tierObj.descuento_porcentaje) || 0
        const calc = (Number(prod.precio_base) * (1 - pct / 100)).toFixed(2)
        setPriceManual(calc)
        return
      }
    }
    setPriceManual(prod.precio_base)
  }

  function handlePriceTierChange(nextTier: string) {
    setPriceTier(nextTier)
    setPriceError("")
    if (nextTier === "manual" || !priceProdId || !clientPricesData) return
    const prod = clientPricesData.productos.find((p) => String(p.id) === priceProdId)
    const tierObj = clientPricesData.niveles_precio.find((n) => String(n.nivel) === nextTier)
    if (prod && tierObj) {
      const pct = Number(tierObj.descuento_porcentaje) || 0
      setPriceManual((Number(prod.precio_base) * (1 - pct / 100)).toFixed(2))
    }
  }

  async function onAssignClientPrice(e: FormEvent) {
    e.preventDefault()
    if (!editing) return
    if (!priceProdId) {
      setPriceError("Selecciona un producto.")
      return
    }
    if (!priceManual.trim() || !Number.isFinite(Number(priceManual)) || Number(priceManual) <= 0) {
      setPriceError("Ingresa un precio especial mayor a cero.")
      return
    }
    setPriceSaving(true)
    setPriceError("")
    try {
      await api(`/api/productos/${priceProdId}/precios/`, {
        method: "POST",
        body: JSON.stringify({
          cliente_id: editing.id,
          precio: priceManual,
        }),
      })
      setPriceProdId("")
      setPriceTier("manual")
      setPriceManual("")
      await loadClientPrices(editing.id)
    } catch (cause: unknown) {
      setPriceError(cause instanceof ApiError ? cause.message : "No se pudo asignar el precio especial.")
    } finally {
      setPriceSaving(false)
    }
  }

  async function onRemoveClientPrice(item: ClientePrecioItem) {
    if (!editing) return
    setPriceSaving(true)
    setPriceError("")
    try {
      await api(`/api/productos/${item.producto_id}/precios/${item.id}/`, {
        method: "DELETE",
      })
      await loadClientPrices(editing.id)
    } catch (cause: unknown) {
      setPriceError(cause instanceof ApiError ? cause.message : "No se pudo quitar el descuento.")
    } finally {
      setPriceSaving(false)
    }
  }

  function usarMiUbicacion() {
    setGpsError("")
    if (!navigator.geolocation) {
      setGpsError("Tu navegador no soporta geolocalización.")
      return
    }
    setGpsLoading(true)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLatitud(pos.coords.latitude.toFixed(6))
        setLongitud(pos.coords.longitude.toFixed(6))
        setGpsLoading(false)
      },
      (err) => {
        setGpsError(err.message || "No se pudo obtener tu ubicación GPS.")
        setGpsLoading(false)
      },
      { enableHighAccuracy: true, timeout: 10000 }
    )
  }

  async function onSaveClient(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setWarning("")
    setSuccess("")
    const selectedFormPunto = opciones?.puntos.find((p) => String(p.id) === puntoId)
    const isSalaVentasForm = selectedFormPunto?.code === "sala_de_ventas"
    if (!nombre.trim()) {
      setError("Ingresa el nombre del cliente.")
      return
    }
    if (!editing && !telefono.trim()) {
      setError("Ingresa el teléfono del cliente (obligatorio para clientes nuevos).")
      return
    }
    if (!isSalaVentasForm && !zona) {
      setError("Selecciona la zona del cliente.")
      return
    }
    if (!isSalaVentasForm && !ruta) {
      setError("Selecciona la ruta del cliente.")
      return
    }
    if (!puntoId) {
      setError("Selecciona el punto de venta del cliente.")
      return
    }
    if (canCredit && creditoHab) {
      if (!limiteCredito.trim() || !Number.isFinite(Number(limiteCredito)) || Number(limiteCredito) <= 0) {
        setError("Ingresa un límite de crédito mayor a cero.")
        return
      }
      if (!diasCredito.trim() || !Number.isFinite(Number(diasCredito)) || Number(diasCredito) < 1) {
        setError("Ingresa los días de crédito (mínimo 1 día).")
        return
      }
    }
    setSaving(true)
    try {
      const payload: Record<string, unknown> = {
        nombre: nombre.trim(),
        telefono: telefono.trim(),
        zona: isSalaVentasForm ? "" : zona,
        ruta: isSalaVentasForm ? "" : ruta,
        punto_id: Number(puntoId),
        direccion: direccion.trim(),
        rtn: rtn.trim(),
        dia_ruta: diaRuta,
        notas: notas.trim(),
        categoria_precio: Number(categoriaPrecio) || 1,
        latitud: latitud.trim() ? latitud.trim() : null,
        longitud: longitud.trim() ? longitud.trim() : null,
      }
      if (!isSellerOnly && vendedorId) {
        payload.vendedor_id = Number(vendedorId)
      }
      if (canCredit) {
        payload.credito_habilitado = creditoHab
        payload.limite_credito = creditoHab && limiteCredito ? limiteCredito : null
        payload.dias_credito = Number(diasCredito) > 0 ? Number(diasCredito) : 15
      }
      if (tieneEquipo) {
        if (equipoModo === "existente") {
          if (!equipoAsignacionId) {
            setError("Selecciona un equipo disponible para asignar o desactiva la opción de equipo.")
            setSaving(false)
            return
          }
          payload.equipo_asignado = {
            asignacion_id: Number(equipoAsignacionId),
            toma: equipoToma || undefined,
            latitud: equipoLatitud.trim() || null,
            longitud: equipoLongitud.trim() || null,
          }
        } else {
          if (!equipoDescripcion.trim()) {
            setError("Indica la descripción o nombre del equipo asignado.")
            setSaving(false)
            return
          }
          payload.equipo_asignado = {
            tipo: equipoTipo || "congelador",
            descripcion: equipoDescripcion.trim(),
            nombre: equipoDescripcion.trim(),
            serie: equipoSerie.trim(),
            sku: equipoSku.trim(),
            toma: equipoToma || "pendiente",
            latitud: equipoLatitud.trim() || null,
            longitud: equipoLongitud.trim() || null,
          }
        }
      }

      if (editing) {
        await api<Cliente>(`/api/clientes/${editing.id}/`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        })
        setSuccess("Cliente actualizado correctamente.")
      } else {
        const created = await api<Cliente>("/api/clientes/", {
          method: "POST",
          body: JSON.stringify(payload),
        })
        if (created.advertencias && created.advertencias.length > 0) {
          setWarning(created.advertencias.join(" "))
        }
        setSuccess(`Cliente ${created.nombre} registrado (${created.codigo}).`)
      }
      setShowForm(false)
      setEditing(null)
      await Promise.all([loadClients(), loadOpciones(), loadAllCreditClients()])
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo guardar el cliente."))
    } finally {
      setSaving(false)
    }
  }

  async function onCreateCreditRequest(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setSuccess("")
    if (!reqClienteId) {
      setError("Selecciona un cliente para solicitar crédito.")
      return
    }
    if (!reqMonto.trim() || !Number.isFinite(Number(reqMonto)) || Number(reqMonto) <= 0) {
      setError("Ingresa un monto solicitado mayor a cero.")
      return
    }
    setSaving(true)
    try {
      await api<SolicitudCredito>("/api/clientes/creditos/solicitudes/", {
        method: "POST",
        body: JSON.stringify({
          cliente_id: Number(reqClienteId),
          monto_solicitado: reqMonto,
          motivo: reqMotivo.trim(),
        }),
      })
      setSuccess("Solicitud de crédito enviada a Gerencia para revisión.")
      setReqClienteId("")
      setReqMonto("")
      setReqMotivo("")
      await Promise.all([loadSolicitudes(), loadOpciones()])
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo registrar la solicitud."))
    } finally {
      setSaving(false)
    }
  }

  async function onResolveCredit(sol: SolicitudCredito, decision: "aprobada" | "rechazada") {
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api<SolicitudCredito>(`/api/clientes/creditos/solicitudes/${sol.id}/resolver/`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          monto_aprobado: resolveAmount[sol.id] || sol.monto_solicitado,
          comentario_gerencia: resolveComment[sol.id] || "",
        }),
      })
      setSuccess(
        decision === "aprobada"
          ? `Crédito aprobado para ${sol.cliente_nombre}.`
          : `Solicitud rechazada para ${sol.cliente_nombre}.`,
      )
      await Promise.all([loadSolicitudes(), loadClients(), loadOpciones()])
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo resolver la solicitud."))
    } finally {
      setSaving(false)
    }
  }

  const pendientesCount = solicitudes.filter((s) => s.estado === "pendiente").length
  const totalClients = pageData?.count ?? 0
  const totalPages = Math.max(1, Math.ceil(totalClients / 25))
  const startRow = totalClients === 0 ? 0 : (page - 1) * 25 + 1
  const endRow = Math.min(totalClients, page * 25)

  const selectedPuntoObj = opciones?.puntos.find((p) => String(p.id) === puntoFilter) || null
  const isForaneaFilter = selectedPuntoObj?.code === "ruta_foranea"
  const isSalaVentasFilter = selectedPuntoObj?.code === "sala_de_ventas"
  const hasAnyFilter = Boolean(q.trim() || puntoFilter || zonaFilter || rutaFilter || creditoFilter)

  function onChangePuntoFilter(nextVal: string) {
    setPuntoFilter(nextVal)
    setPage(1)
    const nextPunto = opciones?.puntos.find((p) => String(p.id) === nextVal)
    if (nextPunto?.code === "ruta_foranea" && creditoFilter === "si") {
      setCreditoFilter("")
    }
    if (nextPunto?.code === "sala_de_ventas") {
      setZonaFilter("")
      setRutaFilter("")
    }
  }

  function clearFilters() {
    setQ("")
    setPuntoFilter("")
    setZonaFilter("")
    setRutaFilter("")
    setCreditoFilter("")
    setPage(1)
  }

  function visiblePageNumbers(): (number | "...")[] {
    if (totalPages <= 7) return Array.from({ length: totalPages }, (_, i) => i + 1)
    const pages: (number | "...")[] = [1]
    if (page > 3) pages.push("...")
    for (let p = Math.max(2, page - 1); p <= Math.min(totalPages - 1, page + 1); p++) {
      pages.push(p)
    }
    if (page < totalPages - 2) pages.push("...")
    pages.push(totalPages)
    return pages
  }

  const paginationBar =
    totalClients > 25 ? (
      <div className="pagination-bar" aria-label="Paginación de clientes">
        <span className="perm-help">
          Mostrando <strong>{startRow}–{endRow}</strong> de <strong>{totalClients.toLocaleString("es-HN")}</strong> clientes · Página{" "}
          <strong>{page}</strong> de <strong>{totalPages}</strong>
        </span>
        <div className="pagination-controls">
          <button
            type="button"
            className="page-btn"
            disabled={page <= 1}
            onClick={() => setPage(1)}
            title="Primera página"
          >
            «
          </button>
          <button
            type="button"
            className="page-btn"
            disabled={!pageData?.previous || page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            ‹ Anterior
          </button>
          {visiblePageNumbers().map((num, idx) =>
            num === "..." ? (
              <span key={`dots-${idx}`} style={{ padding: "0 0.25rem", color: "var(--muted)" }}>
                …
              </span>
            ) : (
              <button
                key={num}
                type="button"
                className={num === page ? "page-btn active" : "page-btn"}
                onClick={() => setPage(num)}
              >
                {num}
              </button>
            ),
          )}
          <button
            type="button"
            className="page-btn"
            disabled={!pageData?.next || page >= totalPages}
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
          >
            Siguiente ›
          </button>
          <button
            type="button"
            className="page-btn"
            disabled={page >= totalPages}
            onClick={() => setPage(totalPages)}
            title="Última página"
          >
            »
          </button>
        </div>
      </div>
    ) : null

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Clientes y créditos · Depósito Olanchito</p>
          <h1>Clientes y autorizaciones de crédito</h1>
          <p className="lede">
            Registro de clientes nuevos desde puntos de venta y vendedores con teléfono obligatorio, zona, ruta y aprobación de crédito por gerencia.
          </p>
        </div>
        {canManage && tab === "clientes" ? (
          <button type="button" className="button" onClick={openNewClient}>
            + Nuevo cliente
          </button>
        ) : null}
      </header>

      <nav className="account-tabs" aria-label="Secciones de clientes">
        <button type="button" className={tab === "clientes" ? "active" : ""} onClick={() => setTab("clientes")}>
          Clientes ({pageData?.count ?? 0})
        </button>
        <button type="button" className={tab === "creditos" ? "active" : ""} onClick={() => setTab("creditos")}>
          Solicitudes de crédito ({pendientesCount} pendientes)
        </button>
        <button
          type="button"
          className={tab === "precios_especiales" ? "active" : ""}
          onClick={() => setTab("precios_especiales")}
        >
          Precios Especiales
        </button>
        <button
          type="button"
          className={tab === "mapa" ? "active" : ""}
          onClick={() => setTab("mapa")}
        >
          Mapa de Clientes
        </button>
      </nav>

      <ErrorAlert error={error} onDismiss={() => setError(null)} />
      {warning ? <p className="warning-banner">{warning}</p> : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {tab === "clientes" ? (
        <div className="stack">
          <Modal
            open={showForm && canManage}
            onClose={() => setShowForm(false)}
            title={editing ? `Editar cliente: ${editing.nombre}` : "Registrar cliente nuevo"}
            maxWidthClass="max-w-3xl"
          >
            <form className="stack" onSubmit={onSaveClient} noValidate>
                <div className="filter-grid">
                  <label>
                    Nombre del cliente *
                    <input value={nombre} onChange={(e) => setNombre(e.target.value)} required />
                  </label>
                  <label>
                    {editing ? "Teléfono (opcional si no tiene)" : "Teléfono * (obligatorio)"}
                    <input
                      value={telefono}
                      onChange={(e) => setTelefono(e.target.value)}
                      onBlur={(e) => void checkDuplicatePhone(e.target.value)}
                      placeholder="Ej. 9988-7766"
                      required={!editing}
                    />
                  </label>
                  <label>
                    Punto de venta *
                    <select value={puntoId} onChange={(e) => setPuntoId(e.target.value)} required>
                      {opciones?.puntos.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {opciones?.puntos.find((p) => String(p.id) === puntoId)?.code !== "sala_de_ventas" ? (
                    <>
                      <label>
                        Zona *
                        <select value={zona} onChange={(e) => setZona(e.target.value)} required>
                          <option value="">Selecciona zona…</option>
                          {opciones?.zonas.map((z) => (
                            <option key={z.code} value={z.code}>
                              {z.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Ruta *
                        <select value={ruta} onChange={(e) => setRuta(e.target.value)} required>
                          <option value="">Selecciona ruta…</option>
                          {opciones?.rutas.map((r) => (
                            <option key={r.code} value={r.code}>
                              {r.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    </>
                  ) : null}
                  <label>
                    Dirección / referencia (opcional)
                    <input
                      value={direccion}
                      onChange={(e) => setDireccion(e.target.value)}
                      placeholder="Barrio, referencia…"
                    />
                  </label>
                  <label>
                    RTN (opcional)
                    <input value={rtn} onChange={(e) => setRtn(e.target.value)} />
                  </label>
                  <label>
                    Día de visita
                    <select value={diaRuta} onChange={(e) => setDiaRuta(e.target.value)}>
                      <option value="">Sin día fijo</option>
                      {opciones?.dias.map((d) => (
                        <option key={d.code} value={d.code}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!isSellerOnly && opciones?.vendedores ? (
                    <label>
                      Vendedor asignado
                      <select value={vendedorId} onChange={(e) => setVendedorId(e.target.value)}>
                        <option value="">Sin vendedor</option>
                        {opciones.vendedores.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.full_name}
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : null}
                </div>

                {phoneWarning ? <p className="warning-banner">{phoneWarning}</p> : null}

                {canCredit ? (
                  <div className="filter-grid">
                    <label className="checkbox-inline">
                      <input
                        type="checkbox"
                        checked={creditoHab}
                        onChange={(e) => setCreditoHab(e.target.checked)}
                      />
                      Crédito autorizado por Gerencia
                    </label>
                    {creditoHab ? (
                      <>
                        <label>
                          Límite de crédito (L)
                          <SmartNumberInput
                            decimals={2}
                            min={0.01}
                            value={limiteCredito}
                            onChange={setLimiteCredito}
                            placeholder="0.00"
                            required
                          />
                        </label>
                        <label>
                          Días de crédito
                          <SmartNumberInput
                            decimals={0}
                            min={1}
                            max={365}
                            value={diasCredito}
                            onChange={setDiasCredito}
                            required
                          />
                        </label>
                      </>
                    ) : null}
                  </div>
                ) : (
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
                    <p className="perm-help" style={{ margin: 0 }}>
                      Para habilitar crédito a este cliente, envía una solicitud para aprobación de Gerencia.
                    </p>
                    {editing && !editing.credito_habilitado && editing.punto.code !== "ruta_foranea" ? (
                      <button
                        type="button"
                        className="button button-secondary"
                        onClick={() => {
                          setReqClienteId(String(editing.id))
                          setShowForm(false)
                          setTab("creditos")
                        }}
                      >
                        Solicitar crédito para este cliente
                      </button>
                    ) : null}
                  </div>
                )}

                <div className="filter-grid">
                  <label>
                    Categoría de precio
                    <select value={categoriaPrecio} onChange={(e) => setCategoriaPrecio(e.target.value)}>
                      <option value="1">Cat 1 (Base)</option>
                      <option value="2">Cat 2</option>
                      <option value="3">Cat 3</option>
                      <option value="4">Cat 4</option>
                      <option value="5">Cat 5</option>
                    </select>
                  </label>
                  <label>
                    Notas
                    <input value={notas} onChange={(e) => setNotas(e.target.value)} placeholder="Observaciones opcionales" />
                  </label>
                </div>

                <details
                  key={editing ? `cli-extra-${editing.id}` : "cli-extra-new"}
                  open={Boolean(editing && ((latitud && longitud) || (editing.equipos_asignados?.length ?? 0) > 0))}
                  style={{
                    border: "1px solid var(--line)",
                    borderRadius: "10px",
                    padding: "0.75rem 1rem",
                    background: "#f8fafc",
                  }}
                >
                  <summary style={{ cursor: "pointer", fontWeight: 600 }}>
                    Ubicación GPS y equipo (opcional)
                  </summary>
                  <div className="stack" style={{ marginTop: "0.75rem" }}>
                    <div className="filter-grid">
                      <label>
                        Latitud (GPS opcional)
                        <SmartNumberInput
                          decimals={6}
                          allowNegative
                          value={latitud}
                          onChange={setLatitud}
                          placeholder="Ej. 15.481000"
                        />
                      </label>
                      <label>
                        Longitud (GPS opcional)
                        <SmartNumberInput
                          decimals={6}
                          allowNegative
                          value={longitud}
                          onChange={setLongitud}
                          placeholder="Ej. -86.570000"
                        />
                      </label>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={usarMiUbicacion}
                        disabled={gpsLoading}
                      >
                        {gpsLoading ? "Obteniendo GPS…" : "Usar mi ubicación"}
                      </button>
                      {latitud && longitud ? (
                        <span className="muted" style={{ fontSize: "0.82rem" }}>
                          Coordenadas listas: {latitud}, {longitud}
                        </span>
                      ) : null}
                      {gpsError ? <span className="error" style={{ fontSize: "0.82rem" }}>{gpsError}</span> : null}
                    </div>

                    <div
                      style={{
                        border: "1px solid var(--line)",
                        borderRadius: "10px",
                        padding: "0.75rem 1rem",
                        background: "#fff",
                      }}
                    >
                  {editing && editing.equipos_asignados && editing.equipos_asignados.length > 0 ? (
                    <div style={{ marginBottom: "0.65rem" }}>
                      <strong style={{ fontSize: "0.9rem" }}>
                        Equipos asignados actualmente ({editing.equipos_asignados.length}):
                      </strong>
                      <ul style={{ margin: "0.35rem 0 0", paddingLeft: "1.1rem", fontSize: "0.86rem" }}>
                        {editing.equipos_asignados.map((eq) => (
                          <li key={eq.id}>
                            <strong>{eq.nombre}</strong> ({eq.tipo_label}) · SKU: <span className="code-mono">{eq.sku}</span>
                            {eq.serie ? ` · Serie: ${eq.serie}` : ""} · {eq.toma_label}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  <label className="checkbox-inline" style={{ fontWeight: 600 }}>
                    <input
                      type="checkbox"
                      checked={tieneEquipo}
                      onChange={(e) => setTieneEquipo(e.target.checked)}
                    />
                    ¿Tiene equipo asignado? {editing ? "(Agregar / asignar otro equipo)" : "(Opcional)"}
                  </label>

                  {tieneEquipo ? (
                    <div className="stack" style={{ marginTop: "0.75rem" }}>
                      <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap" }}>
                        <label className="checkbox-inline">
                          <input
                            type="radio"
                            name="equipoModo"
                            checked={equipoModo === "nuevo"}
                            onChange={() => setEquipoModo("nuevo")}
                          />
                          Registrar equipo nuevo
                        </label>
                        {(opciones?.equipos_disponibles?.length ?? 0) > 0 ? (
                          <label className="checkbox-inline">
                            <input
                              type="radio"
                              name="equipoModo"
                              checked={equipoModo === "existente"}
                              onChange={() => setEquipoModo("existente")}
                            />
                            Seleccionar equipo sin asignar ({opciones?.equipos_disponibles?.length})
                          </label>
                        ) : null}
                      </div>

                      {equipoModo === "existente" ? (
                        <div className="filter-grid">
                          <label>
                            Equipo disponible *
                            <select
                              value={equipoAsignacionId}
                              onChange={(e) => setEquipoAsignacionId(e.target.value)}
                              required={tieneEquipo && equipoModo === "existente"}
                            >
                              <option value="">Selecciona un equipo…</option>
                              {(opciones?.equipos_disponibles ?? []).map((eq) => (
                                <option key={eq.id} value={eq.id}>
                                  {eq.nombre} ({eq.tipo_label}) · SKU {eq.sku}
                                  {eq.serie ? ` · Serie ${eq.serie}` : ""}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Toma física
                            <select value={equipoToma} onChange={(e) => setEquipoToma(e.target.value)}>
                              {(opciones?.tomas_equipo ?? [
                                { code: "confirmado", name: "En toma física" },
                                { code: "pendiente", name: "Pendiente" },
                                { code: "sin_toma", name: "Sin toma" },
                              ]).map((t) => (
                                <option key={t.code} value={t.code}>
                                  {t.name}
                                </option>
                              ))}
                            </select>
                          </label>
                        </div>
                      ) : (
                        <div className="filter-grid">
                          <label>
                            Tipo de equipo
                            <select value={equipoTipo} onChange={(e) => setEquipoTipo(e.target.value)}>
                              {(opciones?.tipos_equipo ?? [
                                { code: "congelador", name: "Congelador" },
                                { code: "camara", name: "Cámara" },
                                { code: "dual", name: "Equipo dual" },
                                { code: "vitrina", name: "Vitrina" },
                                { code: "freidora", name: "Freidora" },
                                { code: "otro", name: "Otro" },
                              ]).map((t) => (
                                <option key={t.code} value={t.code}>
                                  {t.name}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Descripción / Nombre del equipo *
                            <input
                              value={equipoDescripcion}
                              onChange={(e) => setEquipoDescripcion(e.target.value)}
                              placeholder="Ej. Congelador horizontal 15 pies"
                              required={tieneEquipo && equipoModo === "nuevo"}
                            />
                          </label>
                          <label>
                            Serie (opcional)
                            <input
                              value={equipoSerie}
                              onChange={(e) => setEquipoSerie(e.target.value)}
                              placeholder="Ej. SN-449012"
                            />
                          </label>
                          <label>
                            SKU (opcional, autogenerado si vacío)
                            <input
                              value={equipoSku}
                              onChange={(e) => setEquipoSku(e.target.value)}
                              placeholder="Ej. CONG-105"
                            />
                          </label>
                          <label>
                            Toma física
                            <select value={equipoToma} onChange={(e) => setEquipoToma(e.target.value)}>
                              {(opciones?.tomas_equipo ?? [
                                { code: "confirmado", name: "En toma física" },
                                { code: "pendiente", name: "Pendiente" },
                                { code: "sin_toma", name: "Sin toma" },
                              ]).map((t) => (
                                <option key={t.code} value={t.code}>
                                  {t.name}
                                </option>
                              ))}
                            </select>
                          </label>
                        </div>
                      )}

                      <div className="filter-grid">
                        <label>
                          Latitud del equipo (opcional)
                          <SmartNumberInput
                            decimals={6}
                            allowNegative
                            value={equipoLatitud}
                            onChange={setEquipoLatitud}
                            placeholder="Ej. 15.481000"
                          />
                        </label>
                        <label>
                          Longitud del equipo (opcional)
                          <SmartNumberInput
                            decimals={6}
                            allowNegative
                            value={equipoLongitud}
                            onChange={setEquipoLongitud}
                            placeholder="Ej. -86.570000"
                          />
                        </label>
                      </div>
                    </div>
                  ) : null}
                </div>
                  </div>
                </details>

                <div className="actions">
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : editing ? "Guardar cambios" : "Registrar cliente"}
                  </button>
                </div>
              </form>

              {editing ? (
                <div
                  style={{
                    marginTop: "1.25rem",
                    paddingTop: "1rem",
                    borderTop: "1px solid var(--line)",
                  }}
                >
                  <h3 style={{ margin: "0 0 0.5rem", fontSize: "1rem" }}>
                    Productos con descuento / precio especial asignado
                  </h3>
                  {priceError ? <p className="error-banner">{priceError}</p> : null}

                  {canPrice ? (
                    <form
                      onSubmit={onAssignClientPrice}
                      noValidate
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 160px), 1fr))",
                        gap: "0.5rem",
                        alignItems: "end",
                        marginBottom: "0.75rem",
                        padding: "0.65rem",
                        background: "#f8fafc",
                        borderRadius: 8,
                        border: "1px solid var(--line)",
                      }}
                    >
                      <label style={{ margin: 0 }}>
                        Producto
                        <SearchableSelect
                          options={productSelectOptions}
                          value={priceProdId}
                          onChange={handlePriceProductChange}
                          placeholder="Buscar producto…"
                          searchPlaceholder="Código o nombre…"
                        />
                      </label>
                      <label style={{ margin: 0 }}>
                        Categoría de descuento
                        <select value={priceTier} onChange={(e) => handlePriceTierChange(e.target.value)}>
                          <option value="manual">Precio manual</option>
                          {(clientPricesData?.niveles_precio || []).map((n) => {
                            const pct = Number(n.descuento_porcentaje) || 0
                            return (
                              <option key={n.id} value={String(n.nivel)}>
                                {pct === 0 ? `Cat. ${n.nivel} (Base)` : `Cat. ${n.nivel} (-${pct}%)`}
                              </option>
                            )
                          })}
                        </select>
                      </label>
                      <label style={{ margin: 0 }}>
                        Precio (L)
                        <SmartNumberInput
                          decimals={2}
                          min={0.01}
                          value={priceManual}
                          onChange={(val) => {
                            setPriceManual(val)
                            setPriceTier("manual")
                          }}
                          placeholder="0.00"
                          required
                        />
                      </label>
                      <button
                        type="submit"
                        className="button"
                        disabled={priceSaving || !priceProdId || !priceManual}
                      >
                        {priceSaving ? "…" : "+ Asignar"}
                      </button>
                    </form>
                  ) : null}

                  {loadingPrices ? (
                    <p className="perm-help">Cargando descuentos asignados…</p>
                  ) : !clientPricesData || clientPricesData.precios.length === 0 ? (
                    <p className="perm-help">Este cliente no tiene precios especiales asignados; usa el precio base en todos los productos.</p>
                  ) : (
                    <div className="table-scroll" style={{ maxHeight: 240 }}>
                      <table>
                        <thead>
                          <tr>
                            <th>Producto</th>
                            <th className="num">Precio Base</th>
                            <th className="num">Precio Especial</th>
                            <th>Categoría</th>
                            {canPrice ? <th>Acción</th> : null}
                          </tr>
                        </thead>
                        <tbody>
                          {clientPricesData.precios.map((item) => {
                            const catLabel = detectDiscountCategory(
                              item.precio_base,
                              item.precio,
                              clientPricesData.niveles_precio,
                            )
                            return (
                              <tr key={item.id}>
                                <td>
                                  {item.producto_codigo ? (
                                    <span className="code-mono" style={{ marginRight: "0.35rem" }}>
                                      {item.producto_codigo}
                                    </span>
                                  ) : null}
                                  <strong>{item.producto_nombre}</strong>
                                </td>
                                <td className="num muted">{money(item.precio_base)}</td>
                                <td className="num"><strong>{money(item.precio)}</strong></td>
                                <td>
                                  <span className="pill">{catLabel}</span>
                                </td>
                                {canPrice ? (
                                  <td>
                                    <button
                                      type="button"
                                      className="button button-quiet"
                                      disabled={priceSaving}
                                      onClick={() => void onRemoveClientPrice(item)}
                                    >
                                      Quitar
                                    </button>
                                  </td>
                                ) : null}
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              ) : null}
          </Modal>

          <TableFullscreenContainer title="Clientes">
            <div className="stack">
              <section className="panel">
                <div className="filter-grid">
              <label>
                Buscar cliente (nombre, teléfono, RTN o código)
                <input
                  value={q}
                  onChange={(e) => {
                    setQ(e.target.value)
                    setPage(1)
                  }}
                  placeholder="Buscar…"
                />
              </label>
              <label>
                Punto de venta
                <select value={puntoFilter} onChange={(e) => onChangePuntoFilter(e.target.value)}>
                  <option value="">Todos los puntos</option>
                  {opciones?.puntos.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Zona {isSalaVentasFilter ? "(No aplica en Sala)" : ""}
                <select
                  value={zonaFilter}
                  disabled={isSalaVentasFilter}
                  onChange={(e) => {
                    setZonaFilter(e.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">Todas las zonas</option>
                  {opciones?.zonas.map((z) => (
                    <option key={z.code} value={z.code}>
                      {z.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Ruta {isSalaVentasFilter ? "(No aplica en Sala)" : ""}
                <select
                  value={rutaFilter}
                  disabled={isSalaVentasFilter}
                  onChange={(e) => {
                    setRutaFilter(e.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">Todas las rutas</option>
                  {opciones?.rutas.map((r) => (
                    <option key={r.code} value={r.code}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Crédito {isForaneaFilter ? "(Solo contado)" : ""}
                <select
                  value={isForaneaFilter ? "no" : creditoFilter}
                  disabled={isForaneaFilter}
                  onChange={(e) => {
                    setCreditoFilter(e.target.value)
                    setPage(1)
                  }}
                >
                  <option value="">Todos</option>
                  {!isForaneaFilter ? <option value="si">Con crédito</option> : null}
                  <option value="no">Solo contado</option>
                </select>
              </label>
            </div>
            {hasAnyFilter ? (
              <div className="actions" style={{ marginTop: "0.65rem" }}>
                <button type="button" className="button button-quiet" onClick={clearFilters}>
                  Limpiar filtros
                </button>
              </div>
            ) : null}
          </section>

          <section className="panel">
            {paginationBar}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <SortableTh label="Código" sortKey="codigo" sortConfig={cliSort} onSort={sortCli} />
                    <SortableTh label="Cliente" sortKey="nombre" sortConfig={cliSort} onSort={sortCli} />
                    <SortableTh label="Teléfono" sortKey="telefono" sortConfig={cliSort} onSort={sortCli} />
                    <SortableTh label="Zona / Ruta" sortKey="zona" sortConfig={cliSort} onSort={sortCli} />
                    <SortableTh label="Punto / Vendedor" sortKey="punto" sortConfig={cliSort} onSort={sortCli} />
                    <SortableTh label="Crédito" sortKey="credito" sortConfig={cliSort} onSort={sortCli} />
                    <SortableTh label="Registro" sortKey="creado_en" sortConfig={cliSort} onSort={sortCli} />
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedClientes.map((c, idx) => (
                    <tr key={c.id}>
                      <td className="muted">{(page - 1) * 50 + idx + 1}</td>
                      <td className="code-mono">{c.codigo}</td>
                      <td>
                        <strong>{c.nombre}</strong>
                        {c.direccion ? <div className="perm-help">{c.direccion}</div> : null}
                      </td>
                      <td>{c.telefono || <span className="badge-pill badge-warn">Sin teléfono</span>}</td>
                      <td>
                        <div>{c.zona_label || "—"}</div>
                        <div className="perm-help">{c.ruta_label || "—"}</div>
                      </td>
                      <td>
                        <div>{c.punto.name}</div>
                        <div className="perm-help">{c.vendedor?.full_name || "Sin vendedor"}</div>
                      </td>
                      <td>
                        {c.credito_habilitado ? (
                          <div>
                            <span className="badge-pill badge-ok">L {Number(c.limite_credito || 0).toLocaleString("es-HN")}</span>
                            <div className="perm-help">{c.dias_credito ?? 15} días</div>
                          </div>
                        ) : (
                          <span className="badge-pill badge-muted">Contado</span>
                        )}
                      </td>
                      <td>
                        <div className="perm-help">{shortDate(c.creado_en)}</div>
                        {c.creado_por ? <div className="perm-help">Por: {c.creado_por.full_name}</div> : null}
                      </td>
                      <td>
                        <div className="actions">
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() => setEstadoCuentaCliente({ id: c.id, nombre: c.nombre })}
                          >
                            Estado de cuenta
                          </button>
                          {canManage ? (
                            <button type="button" className="button button-quiet" onClick={() => openEditClient(c)}>
                              Editar
                            </button>
                          ) : null}
                          {canManage && !c.credito_habilitado && c.punto.code !== "ruta_foranea" ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => {
                                setReqClienteId(String(c.id))
                                setTab("creditos")
                              }}
                            >
                              Solicitar crédito
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {paginationBar}
              </section>
            </div>
          </TableFullscreenContainer>
        </div>
      ) : null}

      {tab === "creditos" ? (
        <div className="stack">
          {canManage ? (
            <section className="panel">
              <h2>Nueva solicitud de crédito</h2>
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Los vendedores y puntos de venta no pueden autorizar crédito por su cuenta. Toda solicitud queda pendiente hasta que Gerencia la apruebe o rechace. Ruta foránea es estrictamente de contado.
              </p>
              <form className="filter-grid" onSubmit={onCreateCreditRequest} noValidate>
                <label>
                  Cliente *
                  <SearchableSelect
                    value={reqClienteId}
                    onChange={setReqClienteId}
                    placeholder="Selecciona un cliente…"
                    searchPlaceholder="Buscar cliente por código, nombre, teléfono o RTN…"
                    options={(allCreditClients.length > 0 ? allCreditClients : pageData?.results ?? [])
                      .filter((c) => c.punto.code !== "ruta_foranea")
                      .map((c) => ({
                        value: String(c.id),
                        label: `${c.codigo} · ${c.nombre}`,
                        sublabel: c.punto.name,
                        keywords: `${c.telefono ?? ""} ${c.rtn ?? ""}`,
                      }))}
                  />
                </label>
                <label>
                  Monto solicitado (L) *
                  <SmartNumberInput
                    decimals={2}
                    min={0.01}
                    value={reqMonto}
                    onChange={setReqMonto}
                    placeholder="0.00"
                    required
                  />
                </label>
                <label>
                  Motivo / referencia
                  <input
                    value={reqMotivo}
                    onChange={(e) => setReqMotivo(e.target.value)}
                    placeholder="Historial de compras, respaldo…"
                  />
                </label>
                <button type="submit" className="button" disabled={saving}>
                  Enviar solicitud
                </button>
              </form>
            </section>
          ) : null}

          <section className="panel">
            <h2>Historial y solicitudes de crédito</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Fecha" sortKey="creado_en" sortConfig={solSort} onSort={sortSol} />
                    <SortableTh label="Cliente" sortKey="cliente_nombre" sortConfig={solSort} onSort={sortSol} />
                    <SortableTh label="Solicitante" sortKey="solicitante" sortConfig={solSort} onSort={sortSol} />
                    <SortableTh label="Monto solicitado" sortKey="monto_solicitado" sortConfig={solSort} onSort={sortSol} align="right" />
                    <SortableTh label="Motivo" sortKey="motivo" sortConfig={solSort} onSort={sortSol} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={solSort} onSort={sortSol} />
                    <th>Decisión de Gerencia</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedSolicitudes.length === 0 ? (
                    <tr>
                      <td colSpan={7}>No hay solicitudes de crédito registradas.</td>
                    </tr>
                  ) : (
                    sortedSolicitudes.map((sol) => (
                      <tr key={sol.id}>
                        <td>{shortDate(sol.creado_en)}</td>
                        <td>
                          <strong>{sol.cliente_nombre}</strong>
                          <div className="perm-help">
                            {sol.cliente_codigo} · {sol.cliente_punto}
                          </div>
                        </td>
                        <td>{sol.solicitado_por.full_name}</td>
                        <td className="num">{money(sol.monto_solicitado)}</td>
                        <td>{sol.motivo || "—"}</td>
                        <td>
                          <span
                            className={
                              sol.estado === "aprobada"
                                ? "badge-pill badge-ok"
                                : sol.estado === "rechazada"
                                  ? "badge-pill badge-danger"
                                  : "badge-pill badge-warn"
                            }
                          >
                            {sol.estado_label}
                          </span>
                        </td>
                        <td>
                          {sol.estado === "pendiente" && canCredit ? (
                            <div className="stack">
                              <div className="actions">
                                <SmartNumberInput
                                  decimals={2}
                                  min={0.01}
                                  placeholder="Límite L"
                                  style={{ width: "110px" }}
                                  value={resolveAmount[sol.id] ?? sol.monto_solicitado}
                                  onChange={(val) =>
                                    setResolveAmount({ ...resolveAmount, [sol.id]: val })
                                  }
                                />
                                <input
                                  placeholder="Comentario gerencia"
                                  value={resolveComment[sol.id] ?? ""}
                                  onChange={(e) =>
                                    setResolveComment({ ...resolveComment, [sol.id]: e.target.value })
                                  }
                                />
                              </div>
                              <div className="actions">
                                <button
                                  type="button"
                                  className="button"
                                  disabled={saving}
                                  onClick={() => onResolveCredit(sol, "aprobada")}
                                >
                                  Aprobar
                                </button>
                                <button
                                  type="button"
                                  className="button button-quiet"
                                  disabled={saving}
                                  onClick={() => onResolveCredit(sol, "rechazada")}
                                >
                                  Rechazar
                                </button>
                              </div>
                            </div>
                          ) : sol.resuelto_por ? (
                            <div>
                              <strong>{sol.resuelto_por.full_name}</strong>
                              <div className="perm-help">{shortDate(sol.resuelto_en)}</div>
                              {sol.comentario_gerencia ? (
                                <div className="perm-help">{sol.comentario_gerencia}</div>
                              ) : null}
                            </div>
                          ) : (
                            <span className="perm-help">Esperando revisión de Gerencia</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : null}

      {tab === "precios_especiales" ? <PreciosEspecialesPanel /> : null}
      {tab === "mapa" ? <ClientesMap opciones={opciones} /> : null}

      <EstadoCuentaClienteModal
        open={Boolean(estadoCuentaCliente)}
        clienteId={estadoCuentaCliente?.id ?? null}
        clienteNombreFallback={estadoCuentaCliente?.nombre}
        onClose={() => setEstadoCuentaCliente(null)}
      />
    </div>
  )
}
