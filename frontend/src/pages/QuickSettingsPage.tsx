import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import {
  ApiError,
  DEFAULT_EMISOR_FISCAL_SAR,
  api,
  fetchConfiguracionFiscalSAR,
  resolveError,
  savePuntoRangoSAR,
  updateEmisorFiscalSAR,
} from "../api.ts"
import type {
  AlertaRangoSAR,
  EmisorFiscalSAR,
  PuntoVentaFiscalSAR,
} from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"
import { Modal } from "../components/Modal.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"

type PuntoAdmin = {
  id: number
  code: string
  name: string
  sort_order: number
  activo: boolean
  tiene_historial: boolean
}

type ZonaAdmin = {
  id: number
  codigo: string
  nombre: string
  activa: boolean
  tiene_historial: boolean
}

type RutaAdmin = {
  id: number
  codigo: string
  nombre: string
  descripcion: string
  activa: boolean
  tiene_historial: boolean
}

type ProveedorAdmin = {
  id: number
  nombre: string
  rtn: string
  contacto: string
  telefono: string
  condicion_pago: "contado" | "credito" | string
  condicion_label: string
  dias_credito: number
  activo: boolean
}

type FlotaVehiculo = {
  id: number
  codigo: string
  nombre: string
  tipo?: string
  tipo_label: string
  placa?: string
  vendedor_nombre: string
  disponible: boolean
  en_mantenimiento: boolean
  motivo_mantenimiento: string
  estado_flota: string
  estado_flota_label: string
  estado_color: string
  tiene_historial?: boolean
}

type VendedorOpt = { id: number; full_name: string }
type TipoVehiculoOpt = { code: string; name: string }

type SettingsTab = "puntos" | "rutas_zonas" | "proveedores" | "flota" | "fiscal_sar"

type RangoDraft = {
  cai: string
  rango_desde: string
  rango_hasta: string
  correlativo_actual: string
  fecha_limite_emision: string
}

type AppVersionConfig = {
  min_version_code: number
  latest_version_name: string
  download_url: string
  update_message: string
  force_update: boolean
  updated_at?: string
}

type GithubLatestRelease = {
  tag_name: string
  version_name: string
  suggested_version_code: number
  release_notes: string
  download_url: string
  published_at: string
}

const DEFAULT_APK_URL =
  "https://github.com/Gustavo1490/pollo-o-vendedor-apk/releases/latest/download/pollo-o-vendedor.apk"

function compareVersionNames(a: string, b: string): number {
  const partsA = a.replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0)
  const partsB = b.replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0)
  const len = Math.max(partsA.length, partsB.length)
  for (let i = 0; i < len; i++) {
    const diff = (partsA[i] ?? 0) - (partsB[i] ?? 0)
    if (diff !== 0) return diff
  }
  return 0
}

function isGithubReleaseNewer(
  github: GithubLatestRelease,
  published: AppVersionConfig
): boolean {
  if (github.suggested_version_code > published.min_version_code) {
    return true
  }
  if (
    github.suggested_version_code === published.min_version_code &&
    compareVersionNames(github.version_name, published.latest_version_name) > 0
  ) {
    return true
  }
  return false
}

export function QuickSettingsPage() {
  const { user } = useAuth()
  const isGerencia = user?.role?.code === "admin" || user?.role?.code === "gerencia"

  const [tab, setTab] = useState<SettingsTab>("puntos")
  const [error, setError] = useState<ErrorAlertValue>(null)
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // Puntos de Venta
  const [puntos, setPuntos] = useState<PuntoAdmin[]>([])
  const [nuevoPunto, setNuevoPunto] = useState("")
  const [editPuntoId, setEditPuntoId] = useState<number | null>(null)
  const [editPuntoName, setEditPuntoName] = useState("")

  // Rutas y Zonas
  const [rutas, setRutas] = useState<RutaAdmin[]>([])
  const [nuevaRuta, setNuevaRuta] = useState("")
  const [nuevaRutaDesc, setNuevaRutaDesc] = useState("")
  const [editRutaId, setEditRutaId] = useState<number | null>(null)
  const [editRutaNombre, setEditRutaNombre] = useState("")
  const [editRutaDesc, setEditRutaDesc] = useState("")

  const [zonas, setZonas] = useState<ZonaAdmin[]>([])
  const [nuevaZona, setNuevaZona] = useState("")
  const [editZonaId, setEditZonaId] = useState<number | null>(null)
  const [editZonaNombre, setEditZonaNombre] = useState("")

  // Proveedores
  const [proveedores, setProveedores] = useState<ProveedorAdmin[]>([])
  const [provDiasDraft, setProvDiasDraft] = useState<Record<number, string>>({})

  // Flota
  const [flota, setFlota] = useState<FlotaVehiculo[]>([])
  const [mantMotivoDraft, setMantMotivoDraft] = useState<Record<number, string>>({})
  const [vendedoresFlota, setVendedoresFlota] = useState<VendedorOpt[]>([])
  const [tiposVehiculo, setTiposVehiculo] = useState<TipoVehiculoOpt[]>([
    { code: "camion", name: "Camión" },
    { code: "montacargas", name: "Montacargas" },
    { code: "motocarga", name: "Motocarga" },
    { code: "pickup", name: "Pick-up" },
    { code: "panel", name: "Panel" },
    { code: "otro", name: "Otro" },
  ])
  const [showAddVehModal, setShowAddVehModal] = useState(false)
  const [vehNombre, setVehNombre] = useState("")
  const [vehTipo, setVehTipo] = useState("camion")
  const [vehTipoCustom, setVehTipoCustom] = useState("")
  const [vehPlaca, setVehPlaca] = useState("")
  const [vehVendedorId, setVehVendedorId] = useState("")
  const [vehToDelete, setVehToDelete] = useState<FlotaVehiculo | null>(null)

  // App Vendedores (Android)
  const [minVersionCode, setMinVersionCode] = useState("1")
  const [latestVersionName, setLatestVersionName] = useState("1.0.0")
  const [downloadUrl, setDownloadUrl] = useState(DEFAULT_APK_URL)
  const [updateMessage, setUpdateMessage] = useState(
    "Hay una nueva versión obligatoria de la app. Actualiza para continuar."
  )
  const [forceUpdate, setForceUpdate] = useState(true)
  const [savingAppVersion, setSavingAppVersion] = useState(false)
  const [publishedAppVersion, setPublishedAppVersion] = useState<AppVersionConfig | null>(null)
  const [githubRelease, setGithubRelease] = useState<GithubLatestRelease | null>(null)
  const [checkingGithub, setCheckingGithub] = useState(false)
  const [githubError, setGithubError] = useState("")

  // Fiscal / SAR (Emisor + Rangos por Punto de Venta y Rutas)
  const [emisorForm, setEmisorForm] = useState<EmisorFiscalSAR>(DEFAULT_EMISOR_FISCAL_SAR)
  const [fiscalPuntos, setFiscalPuntos] = useState<PuntoVentaFiscalSAR[]>([])
  const [fiscalAlertas, setFiscalAlertas] = useState<AlertaRangoSAR[]>([])
  const [rangoDrafts, setRangoDrafts] = useState<Record<number, RangoDraft>>({})
  const [savingEmisor, setSavingEmisor] = useState(false)
  const [savingPuntoId, setSavingPuntoId] = useState<number | null>(null)
  const [emisorError, setEmisorError] = useState("")
  const [puntoErrors, setPuntoErrors] = useState<Record<number, string>>({})
  const [puntoSuccess, setPuntoSuccess] = useState<Record<number, string>>({})

  const syncFiscalState = useCallback(
    (fiscalRes: {
      emisor: EmisorFiscalSAR
      puntos: PuntoVentaFiscalSAR[]
      alertas: AlertaRangoSAR[]
    }) => {
      setEmisorForm({
        ...DEFAULT_EMISOR_FISCAL_SAR,
        ...fiscalRes.emisor,
      })
      setFiscalPuntos(fiscalRes.puntos || [])
      setFiscalAlertas(fiscalRes.alertas || [])
      const drafts: Record<number, RangoDraft> = {}
      for (const p of fiscalRes.puntos || []) {
        drafts[p.id] = {
          cai: p.rango?.cai || "",
          rango_desde: p.rango?.rango_desde || "",
          rango_hasta: p.rango?.rango_hasta || "",
          correlativo_actual: p.rango?.correlativo_actual_formateado || (p.rango ? String(p.rango.correlativo_actual) : ""),
          fecha_limite_emision: p.rango?.fecha_limite_emision || p.rango?.fecha_limite || "",
        }
      }
      setRangoDrafts(drafts)
    },
    []
  )

  const loadAll = useCallback(async () => {
    if (!isGerencia) return
    const [pRes, rRes, zRes, provRes, flotaRes, vehRes, appVerRes, fiscalRes] = await Promise.all([
      api<{ puntos: PuntoAdmin[] }>("/api/clientes/puntos/"),
      api<RutaAdmin[]>("/api/distribucion/rutas/?incluir_inactivas=1"),
      api<{ zonas: ZonaAdmin[] }>("/api/clientes/zonas/"),
      api<{ proveedores: ProveedorAdmin[] }>("/api/proveedores/"),
      api<{ flota: FlotaVehiculo[] }>("/api/distribucion/chequeos/"),
      api<{ vendedores?: VendedorOpt[]; tipos_vehiculo?: TipoVehiculoOpt[] }>("/api/distribucion/vehiculos/"),
      api<AppVersionConfig>("/api/app-version/"),
      fetchConfiguracionFiscalSAR(),
    ])
    setPuntos(pRes.puntos)
    setRutas(rRes)
    setZonas(zRes.zonas)
    setProveedores(provRes.proveedores)
    const diasMap: Record<number, string> = {}
    for (const p of provRes.proveedores) {
      diasMap[p.id] = String(p.dias_credito ?? 0)
    }
    setProvDiasDraft(diasMap)
    setFlota(flotaRes.flota)
    if (vehRes.vendedores) setVendedoresFlota(vehRes.vendedores)
    if (vehRes.tipos_vehiculo && vehRes.tipos_vehiculo.length > 0) setTiposVehiculo(vehRes.tipos_vehiculo)
    setMinVersionCode(String(appVerRes.min_version_code ?? 1))
    setLatestVersionName(appVerRes.latest_version_name || "1.0.0")
    setDownloadUrl(appVerRes.download_url || DEFAULT_APK_URL)
    setUpdateMessage(
      appVerRes.update_message ||
        "Hay una nueva versión obligatoria de la app. Actualiza para continuar."
    )
    setForceUpdate(Boolean(appVerRes.force_update))
    setPublishedAppVersion(appVerRes)
    syncFiscalState(fiscalRes)
  }, [isGerencia, syncFiscalState])

  const checkGithubLatest = useCallback(async () => {
    if (!isGerencia) return
    setCheckingGithub(true)
    setGithubError("")
    try {
      const release = await api<GithubLatestRelease>("/api/app-version/github-latest/")
      setGithubRelease(release)
    } catch (e: unknown) {
      setGithubError(
        e instanceof ApiError
          ? e.message
          : "No se pudo verificar la última versión en GitHub."
      )
    } finally {
      setCheckingGithub(false)
    }
  }, [isGerencia])

  useEffect(() => {
    void loadAll().catch((e: unknown) => {
      setError(resolveError(e, "No se pudieron cargar los ajustes rápidos."))
    })
    void checkGithubLatest()
  }, [loadAll, checkGithubLatest])

  const { sortedItems: sortedPuntos, sortConfig: ptoSort, requestSort: sortPto } = useSortableData(puntos, {
    estado: (p) => (p.activo ? "Activo" : "Inactivo"),
    historial: (p) => (p.tiene_historial ? "Con movimientos" : "Sin uso"),
  })
  const { sortedItems: sortedRutas, sortConfig: rutSort, requestSort: sortRut } = useSortableData(rutas, {
    estado: (r) => (r.activa ? "Activa" : "Inactiva"),
  })
  const { sortedItems: sortedZonas, sortConfig: zonSort, requestSort: sortZon } = useSortableData(zonas, {
    estado: (z) => (z.activa ? "Activa" : "Inactiva"),
  })
  const { sortedItems: sortedProveedores, sortConfig: provSort, requestSort: sortProv } = useSortableData(proveedores, {
    condicion: (p) => p.condicion_label || p.condicion_pago || "",
  })
  const { sortedItems: sortedFlota, sortConfig: floSort, requestSort: sortFlo } = useSortableData(flota, {
    motivo: (v) => v.motivo_mantenimiento || "",
  })

  if (!isGerencia) {
    return <Navigate to="/" replace />
  }

  // --- Puntos de Venta ---
  async function onCreatePunto(e: FormEvent) {
    e.preventDefault()
    if (!nuevoPunto.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api("/api/clientes/puntos/", {
        method: "POST",
        body: JSON.stringify({ name: nuevoPunto.trim() }),
      })
      setNuevoPunto("")
      setSuccess("Punto de venta agregado correctamente.")
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo agregar el punto de venta."))
    } finally {
      setSaving(false)
    }
  }

  async function onRenamePunto(id: number) {
    if (!editPuntoName.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/clientes/puntos/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ name: editPuntoName.trim() }),
      })
      setEditPuntoId(null)
      setSuccess("Punto de venta renombrado.")
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo renombrar el punto de venta."))
    } finally {
      setSaving(false)
    }
  }

  async function onTogglePuntoActivo(p: PuntoAdmin) {
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      if (p.activo) {
        const res = await api<{ detail: string }>(`/api/clientes/puntos/${p.id}/`, { method: "DELETE" })
        setSuccess(res.detail)
      } else {
        await api(`/api/clientes/puntos/${p.id}/`, {
          method: "PATCH",
          body: JSON.stringify({ activo: true }),
        })
        setSuccess(`Punto de venta "${p.name}" reactivado.`)
      }
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo actualizar el punto de venta."))
    } finally {
      setSaving(false)
    }
  }

  // --- Rutas ---
  async function onCreateRuta(e: FormEvent) {
    e.preventDefault()
    if (!nuevaRuta.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api("/api/distribucion/rutas/", {
        method: "POST",
        body: JSON.stringify({ nombre: nuevaRuta.trim(), descripcion: nuevaRutaDesc.trim() }),
      })
      setNuevaRuta("")
      setNuevaRutaDesc("")
      setSuccess("Ruta agregada correctamente.")
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo agregar la ruta."))
    } finally {
      setSaving(false)
    }
  }

  async function onSaveEditRuta(id: number) {
    if (!editRutaNombre.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/distribucion/rutas/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ nombre: editRutaNombre.trim(), descripcion: editRutaDesc.trim() }),
      })
      setEditRutaId(null)
      setSuccess("Ruta actualizada.")
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo actualizar la ruta."))
    } finally {
      setSaving(false)
    }
  }

  async function onToggleRutaActiva(r: RutaAdmin) {
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      if (r.activa) {
        const res = await api<{ detail: string }>(`/api/distribucion/rutas/${r.id}/`, { method: "DELETE" })
        setSuccess(res.detail)
      } else {
        await api(`/api/distribucion/rutas/${r.id}/`, {
          method: "PATCH",
          body: JSON.stringify({ activa: true }),
        })
        setSuccess(`Ruta "${r.nombre}" reactivada.`)
      }
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo cambiar el estado de la ruta."))
    } finally {
      setSaving(false)
    }
  }

  // --- Zonas ---
  async function onCreateZona(e: FormEvent) {
    e.preventDefault()
    if (!nuevaZona.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api("/api/clientes/zonas/", {
        method: "POST",
        body: JSON.stringify({ nombre: nuevaZona.trim() }),
      })
      setNuevaZona("")
      setSuccess("Zona agregada correctamente.")
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo agregar la zona."))
    } finally {
      setSaving(false)
    }
  }

  async function onSaveEditZona(id: number) {
    if (!editZonaNombre.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/clientes/zonas/${id}/`, {
        method: "PATCH",
        body: JSON.stringify({ nombre: editZonaNombre.trim() }),
      })
      setEditZonaId(null)
      setSuccess("Zona actualizada.")
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo actualizar la zona."))
    } finally {
      setSaving(false)
    }
  }

  async function onToggleZonaActiva(z: ZonaAdmin) {
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      if (z.activa) {
        const res = await api<{ detail: string }>(`/api/clientes/zonas/${z.id}/`, { method: "DELETE" })
        setSuccess(res.detail)
      } else {
        await api(`/api/clientes/zonas/${z.id}/`, {
          method: "PATCH",
          body: JSON.stringify({ activa: true }),
        })
        setSuccess(`Zona "${z.nombre}" reactivada.`)
      }
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo cambiar el estado de la zona."))
    } finally {
      setSaving(false)
    }
  }

  // --- Proveedores ---
  async function onToggleProveedorCondicion(p: ProveedorAdmin, nextCondicion: "contado" | "credito") {
    setSaving(true)
    setError(null)
    setSuccess("")
    const dias = nextCondicion === "credito" ? Math.max(Number(provDiasDraft[p.id] || p.dias_credito || 15), 1) : 0
    try {
      await api(`/api/proveedores/${p.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          condicion_pago: nextCondicion,
          dias_credito: dias,
        }),
      })
      setSuccess(
        `${p.nombre}: ${nextCondicion === "contado" ? "Solo Contado" : `Crédito (${dias} días)`}.`,
      )
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo actualizar la condición del proveedor."))
    } finally {
      setSaving(false)
    }
  }

  async function onSaveProveedorDias(p: ProveedorAdmin) {
    const dias = Math.max(Number(provDiasDraft[p.id] ?? p.dias_credito ?? 0), 0)
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/proveedores/${p.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          condicion_pago: "credito",
          dias_credito: dias,
        }),
      })
      setSuccess(`${p.nombre}: plazo actualizado a ${dias} días.`)
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo guardar los días de crédito."))
    } finally {
      setSaving(false)
    }
  }

  async function onDeleteProveedor(p: ProveedorAdmin) {
    if (!window.confirm(`¿Eliminar al proveedor "${p.nombre}"?`)) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/proveedores/${p.id}/`, { method: "DELETE" })
      setSuccess(`Proveedor "${p.nombre}" eliminado correctamente.`)
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo eliminar el proveedor."))
    } finally {
      setSaving(false)
    }
  }

  // --- Flota ---
  async function onToggleMantenimiento(v: FlotaVehiculo) {
    setSaving(true)
    setError(null)
    setSuccess("")
    const nextMant = !v.en_mantenimiento
    const motivo = (mantMotivoDraft[v.id] || "").trim() || (nextMant ? "Mantenimiento preventivo" : "")
    try {
      await api(`/api/distribucion/vehiculos/${v.id}/mantenimiento/`, {
        method: "POST",
        body: JSON.stringify({
          en_mantenimiento: nextMant,
          motivo,
        }),
      })
      setSuccess(`${v.nombre} marcado como ${nextMant ? "En mantenimiento" : "Disponible"}.`)
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo cambiar el estado del vehículo."))
    } finally {
      setSaving(false)
    }
  }

  async function onRestablecerVehiculo(v: FlotaVehiculo) {
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      await api(`/api/distribucion/vehiculos/${v.id}/restablecer/`, {
        method: "POST",
        body: JSON.stringify({ motivo: "Restablecido desde Ajustes Rápidos de Gerencia" }),
      })
      setSuccess(`${v.nombre} restablecido a Disponible.`)
      await loadAll()
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo restablecer el vehículo."))
    } finally {
      setSaving(false)
    }
  }

  async function onAddVehiculo(e: FormEvent) {
    e.preventDefault()
    if (!vehNombre.trim()) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      const created = await api<{ nombre: string }>("/api/distribucion/vehiculos/", {
        method: "POST",
        body: JSON.stringify({
          nombre: vehNombre.trim(),
          tipo: vehTipo,
          tipo_personalizado: vehTipo === "otro" ? vehTipoCustom.trim() : "",
          placa: vehPlaca.trim(),
          vendedor_id: vehVendedorId ? Number(vehVendedorId) : null,
        }),
      })
      setShowAddVehModal(false)
      setVehNombre("")
      setVehTipo("camion")
      setVehTipoCustom("")
      setVehPlaca("")
      setVehVendedorId("")
      setSuccess(`Vehículo "${created.nombre}" agregado a la flota.`)
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo agregar el vehículo."))
    } finally {
      setSaving(false)
    }
  }

  async function onConfirmDeleteVehiculo() {
    if (!vehToDelete) return
    setSaving(true)
    setError(null)
    setSuccess("")
    try {
      const res = await api<{ detail: string }>(`/api/distribucion/vehiculos/${vehToDelete.id}/`, {
        method: "DELETE",
      })
      setVehToDelete(null)
      setSuccess(res.detail || "Vehículo quitado de la flota.")
      await loadAll()
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo quitar el vehículo."))
    } finally {
      setSaving(false)
    }
  }

  // --- App Vendedores (Android) ---
  async function onSaveAppVersion(e: FormEvent) {
    e.preventDefault()
    const code = Math.max(parseInt(minVersionCode, 10) || 1, 1)
    setSavingAppVersion(true)
    setError(null)
    setSuccess("")
    try {
      const updated = await api<AppVersionConfig>("/api/app-version/", {
        method: "PATCH",
        body: JSON.stringify({
          min_version_code: code,
          latest_version_name: latestVersionName.trim() || "1.0.0",
          update_message: updateMessage.trim(),
          force_update: forceUpdate,
        }),
      })
      setMinVersionCode(String(updated.min_version_code))
      setLatestVersionName(updated.latest_version_name)
      setDownloadUrl(updated.download_url || DEFAULT_APK_URL)
      setUpdateMessage(updated.update_message)
      setForceUpdate(Boolean(updated.force_update))
      setPublishedAppVersion(updated)
      setSuccess(
        `Aviso de actualización publicado (v${updated.latest_version_name}, versionCode mínimo ${updated.min_version_code}).`
      )
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo publicar el aviso de actualización."))
    } finally {
      setSavingAppVersion(false)
    }
  }

  async function onPublishGithubRelease(release: GithubLatestRelease) {
    const nextCode = Math.max(release.suggested_version_code || 1, 1)
    const nextVersionName = release.version_name.trim() || "1.0.0"
    const nextMessage = release.release_notes.trim() || updateMessage.trim()
    const nextDownloadUrl = release.download_url || DEFAULT_APK_URL

    setMinVersionCode(String(nextCode))
    setLatestVersionName(nextVersionName)
    setUpdateMessage(nextMessage)
    setDownloadUrl(nextDownloadUrl)

    setSavingAppVersion(true)
    setError(null)
    setSuccess("")
    try {
      const updated = await api<AppVersionConfig>("/api/app-version/", {
        method: "PATCH",
        body: JSON.stringify({
          min_version_code: nextCode,
          latest_version_name: nextVersionName,
          download_url: nextDownloadUrl,
          update_message: nextMessage,
          force_update: forceUpdate,
        }),
      })
      setMinVersionCode(String(updated.min_version_code))
      setLatestVersionName(updated.latest_version_name)
      setDownloadUrl(updated.download_url || DEFAULT_APK_URL)
      setUpdateMessage(updated.update_message)
      setForceUpdate(Boolean(updated.force_update))
      setPublishedAppVersion(updated)
      setSuccess(
        `Aviso de actualización publicado desde GitHub (v${updated.latest_version_name}, versionCode mínimo ${updated.min_version_code}).`
      )
    } catch (e: unknown) {
      setError(resolveError(e, "No se pudo publicar el aviso de actualización."))
    } finally {
      setSavingAppVersion(false)
    }
  }

  // --- Fiscal / SAR ---
  async function onSaveEmisor(e: FormEvent) {
    e.preventDefault()
    setSavingEmisor(true)
    setEmisorError("")
    setError(null)
    setSuccess("")
    try {
      const updated = await updateEmisorFiscalSAR({
        nombre_emisor: emisorForm.nombre_emisor.trim(),
        nombre_comercial: emisorForm.nombre_comercial.trim(),
        propietario: emisorForm.propietario.trim(),
        direccion: emisorForm.direccion.trim(),
        telefono: emisorForm.telefono.trim(),
        rtn: emisorForm.rtn.trim(),
        correo: emisorForm.correo.trim(),
      })
      syncFiscalState(updated)
      setSuccess("Datos del emisor fiscal SAR actualizados correctamente.")
    } catch (err: unknown) {
      const msg = err instanceof ApiError ? err.message : "No se pudo actualizar el emisor fiscal."
      setEmisorError(msg)
      setError(resolveError(err, "No se pudo actualizar el emisor fiscal."))
    } finally {
      setSavingEmisor(false)
    }
  }

  function updateRangoDraft(puntoId: number, field: keyof RangoDraft, value: string) {
    setRangoDrafts((prev) => ({
      ...prev,
      [puntoId]: {
        cai: prev[puntoId]?.cai ?? "",
        rango_desde: prev[puntoId]?.rango_desde ?? "",
        rango_hasta: prev[puntoId]?.rango_hasta ?? "",
        correlativo_actual: prev[puntoId]?.correlativo_actual ?? "",
        fecha_limite_emision: prev[puntoId]?.fecha_limite_emision ?? "",
        [field]: value,
      },
    }))
    setPuntoErrors((prev) => (prev[puntoId] ? { ...prev, [puntoId]: "" } : prev))
    setPuntoSuccess((prev) => (prev[puntoId] ? { ...prev, [puntoId]: "" } : prev))
  }

  async function onSavePuntoRango(e: FormEvent, punto: PuntoVentaFiscalSAR) {
    e.preventDefault()
    const draft = rangoDrafts[punto.id]
    if (!draft) return
    setSavingPuntoId(punto.id)
    setPuntoErrors((prev) => ({ ...prev, [punto.id]: "" }))
    setPuntoSuccess((prev) => ({ ...prev, [punto.id]: "" }))
    setError(null)
    setSuccess("")
    try {
      await savePuntoRangoSAR(punto.id, {
        tipo: "FACTURA",
        cai: draft.cai.trim(),
        rango_desde: draft.rango_desde.trim(),
        rango_hasta: draft.rango_hasta.trim(),
        correlativo_actual: draft.correlativo_actual.trim(),
        fecha_limite_emision: draft.fecha_limite_emision.trim(),
      })
      const refreshed = await fetchConfiguracionFiscalSAR()
      syncFiscalState(refreshed)
      setPuntoSuccess((prev) => ({
        ...prev,
        [punto.id]: `Rango SAR guardado para ${punto.name}.`,
      }))
      setSuccess(`Rango fiscal SAR actualizado para "${punto.name}".`)
    } catch (err: unknown) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "Error al guardar el rango SAR. Verifica el formato y que no haya solapamiento."
      setPuntoErrors((prev) => ({ ...prev, [punto.id]: msg }))
    } finally {
      setSavingPuntoId(null)
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Gerencia · Control central</p>
          <h1>Ajustes Rápidos</h1>
        </div>
      </header>

      <ErrorAlert error={error} onDismiss={() => setError(null)} />
      {success ? <p className="success-banner">{success}</p> : null}

      <div className="tabs">
        <button
          type="button"
          className={tab === "puntos" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("puntos")}
        >
          Puntos de Venta ({puntos.filter((p) => p.activo).length})
        </button>
        <button
          type="button"
          className={tab === "rutas_zonas" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("rutas_zonas")}
        >
          Rutas y Zonas ({rutas.filter((r) => r.activa).length} / {zonas.filter((z) => z.activa).length})
        </button>
        <button
          type="button"
          className={tab === "proveedores" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("proveedores")}
        >
          Condición de Proveedores ({proveedores.length})
        </button>
        <button
          type="button"
          className={tab === "flota" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("flota")}
        >
          Flota ({flota.length})
        </button>
        <button
          type="button"
          className={tab === "fiscal_sar" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("fiscal_sar")}
          style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem" }}
        >
          <span>Fiscal / SAR ({fiscalPuntos.length})</span>
          {fiscalAlertas.length > 0 ? (
            <span
              className="badge-pill badge-danger"
              style={{ fontSize: "0.72rem", padding: "0.08rem 0.45rem" }}
            >
              {fiscalAlertas.length}
            </span>
          ) : null}
        </button>
      </div>

      {tab === "puntos" ? (
        <section className="panel stack">
          <div>
            <h2>Puntos de Venta</h2>
            <p className="perm-help">
              Administra sucursales y canales de venta. Los cambios actualizan automáticamente los selectores de Caja, Facturas y Clientes. Si un punto ya tiene historial, se desactiva de forma segura (`activo = False`).
            </p>
          </div>

          <form
            onSubmit={onCreatePunto}
            style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "end" }}
          >
            <label style={{ flex: "1 1 260px", margin: 0 }}>
              Nuevo punto de venta
              <input
                value={nuevoPunto}
                onChange={(e) => setNuevoPunto(e.target.value)}
                placeholder="Ej. Sucursal Centro, Canal Mayorista…"
                required
              />
            </label>
            <button type="submit" className="button" disabled={saving || !nuevoPunto.trim()}>
              + Agregar punto
            </button>
          </form>

          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <SortableTh label="Nombre" sortKey="name" sortConfig={ptoSort} onSort={sortPto} />
                  <SortableTh label="Código" sortKey="code" sortConfig={ptoSort} onSort={sortPto} />
                  <SortableTh label="Estado" sortKey="estado" sortConfig={ptoSort} onSort={sortPto} />
                  <SortableTh label="Historial" sortKey="historial" sortConfig={ptoSort} onSort={sortPto} />
                  <th>Acciones</th>
                </tr>
              </thead>
              <tbody>
                {sortedPuntos.map((p) => (
                  <tr key={p.id} style={p.activo ? undefined : { opacity: 0.6 }}>
                    <td>
                      {editPuntoId === p.id ? (
                        <div style={{ display: "flex", gap: "0.35rem" }}>
                          <input
                            value={editPuntoName}
                            onChange={(e) => setEditPuntoName(e.target.value)}
                            style={{ maxWidth: 220 }}
                          />
                          <button
                            type="button"
                            className="button"
                            disabled={saving}
                            onClick={() => void onRenamePunto(p.id)}
                          >
                            Guardar
                          </button>
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() => setEditPuntoId(null)}
                          >
                            Cancelar
                          </button>
                        </div>
                      ) : (
                        <strong>{p.name}</strong>
                      )}
                    </td>
                    <td className="code-mono">{p.code}</td>
                    <td>
                      <span className="pill">{p.activo ? "Activo" : "Inactivo"}</span>
                    </td>
                    <td className="perm-help">{p.tiene_historial ? "Con registros" : "Sin uso"}</td>
                    <td>
                      <div className="actions">
                        <button
                          type="button"
                          className="button button-quiet"
                          disabled={saving}
                          onClick={() => {
                            setEditPuntoId(p.id)
                            setEditPuntoName(p.name)
                          }}
                        >
                          Renombrar
                        </button>
                        <button
                          type="button"
                          className="button button-quiet"
                          disabled={saving}
                          onClick={() => void onTogglePuntoActivo(p)}
                        >
                          {p.activo ? (p.tiene_historial ? "Desactivar" : "Eliminar") : "Reactivar"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "rutas_zonas" ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 300px), 1fr))", gap: "1rem" }}>
          <section className="panel stack">
            <div>
              <h2>Rutas de reparto y clientes</h2>
              <p className="perm-help">Se reflejan en Despacho y en la ficha de Clientes.</p>
            </div>
            <form onSubmit={onCreateRuta} className="filter-grid">
              <label>
                Nombre de ruta *
                <input
                  value={nuevaRuta}
                  onChange={(e) => setNuevaRuta(e.target.value)}
                  placeholder="Ej. Sabá / Tocoa"
                  required
                />
              </label>
              <label>
                Descripción (opcional)
                <input
                  value={nuevaRutaDesc}
                  onChange={(e) => setNuevaRutaDesc(e.target.value)}
                  placeholder="Referencia…"
                />
              </label>
              <div style={{ display: "flex", alignItems: "end" }}>
                <button type="submit" className="button" disabled={saving || !nuevaRuta.trim()}>
                  + Agregar ruta
                </button>
              </div>
            </form>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Ruta" sortKey="nombre" sortConfig={rutSort} onSort={sortRut} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={rutSort} onSort={sortRut} />
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedRutas.map((r) => (
                    <tr key={r.id} style={r.activa ? undefined : { opacity: 0.6 }}>
                      <td>
                        {editRutaId === r.id ? (
                          <div className="stack" style={{ gap: "0.35rem" }}>
                            <input
                              value={editRutaNombre}
                              onChange={(e) => setEditRutaNombre(e.target.value)}
                              placeholder="Nombre"
                            />
                            <input
                              value={editRutaDesc}
                              onChange={(e) => setEditRutaDesc(e.target.value)}
                              placeholder="Descripción"
                            />
                            <div className="actions">
                              <button
                                type="button"
                                className="button"
                                disabled={saving}
                                onClick={() => void onSaveEditRuta(r.id)}
                              >
                                Guardar
                              </button>
                              <button
                                type="button"
                                className="button button-quiet"
                                onClick={() => setEditRutaId(null)}
                              >
                                Cancelar
                              </button>
                            </div>
                          </div>
                        ) : (
                          <>
                            <strong>{r.nombre}</strong>
                            {r.descripcion ? <div className="perm-help">{r.descripcion}</div> : null}
                          </>
                        )}
                      </td>
                      <td>
                        <span className="pill">{r.activa ? "Activa" : "Inactiva"}</span>
                      </td>
                      <td>
                        <div className="actions">
                          <button
                            type="button"
                            className="button button-quiet"
                            disabled={saving}
                            onClick={() => {
                              setEditRutaId(r.id)
                              setEditRutaNombre(r.nombre)
                              setEditRutaDesc(r.descripcion || "")
                            }}
                          >
                            Editar
                          </button>
                          <button
                            type="button"
                            className="button button-quiet"
                            disabled={saving}
                            onClick={() => void onToggleRutaActiva(r)}
                          >
                            {r.activa ? (r.tiene_historial ? "Desactivar" : "Eliminar") : "Reactivar"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel stack">
            <div>
              <h2>Zonas de clientes</h2>
              <p className="perm-help">Agrupaciones geográficas disponibles al crear o filtrar clientes.</p>
            </div>
            <form
              onSubmit={onCreateZona}
              style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "end" }}
            >
              <label style={{ flex: "1 1 200px", margin: 0 }}>
                Nombre de zona *
                <input
                  value={nuevaZona}
                  onChange={(e) => setNuevaZona(e.target.value)}
                  placeholder="Ej. Barrio El Centro"
                  required
                />
              </label>
              <button type="submit" className="button" disabled={saving || !nuevaZona.trim()}>
                + Agregar zona
              </button>
            </form>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Zona" sortKey="nombre" sortConfig={zonSort} onSort={sortZon} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={zonSort} onSort={sortZon} />
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedZonas.map((z) => (
                    <tr key={z.id} style={z.activa ? undefined : { opacity: 0.6 }}>
                      <td>
                        {editZonaId === z.id ? (
                          <div style={{ display: "flex", gap: "0.35rem" }}>
                            <input
                              value={editZonaNombre}
                              onChange={(e) => setEditZonaNombre(e.target.value)}
                            />
                            <button
                              type="button"
                              className="button"
                              disabled={saving}
                              onClick={() => void onSaveEditZona(z.id)}
                            >
                              Guardar
                            </button>
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => setEditZonaId(null)}
                            >
                              Cancelar
                            </button>
                          </div>
                        ) : (
                          <strong>{z.nombre}</strong>
                        )}
                      </td>
                      <td>
                        <span className="pill">{z.activa ? "Activa" : "Inactiva"}</span>
                      </td>
                      <td>
                        <div className="actions">
                          <button
                            type="button"
                            className="button button-quiet"
                            disabled={saving}
                            onClick={() => {
                              setEditZonaId(z.id)
                              setEditZonaNombre(z.nombre)
                            }}
                          >
                            Editar
                          </button>
                          <button
                            type="button"
                            className="button button-quiet"
                            disabled={saving}
                            onClick={() => void onToggleZonaActiva(z)}
                          >
                            {z.activa ? (z.tiene_historial ? "Desactivar" : "Eliminar") : "Reactivar"}
                          </button>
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

      {tab === "proveedores" ? (
        <section className="panel stack">
          <div>
            <h2>Condición de Proveedores</h2>
            <p className="perm-help">
              Cambia en un clic si un proveedor opera Solo Contado o Acepta Crédito y ajusta sus días de plazo.
            </p>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <SortableTh label="Proveedor" sortKey="nombre" sortConfig={provSort} onSort={sortProv} />
                  <SortableTh label="RTN / Contacto" sortKey="rtn" sortConfig={provSort} onSort={sortProv} />
                  <SortableTh label="Condición rápida" sortKey="condicion" sortConfig={provSort} onSort={sortProv} />
                  <SortableTh label="Días de crédito" sortKey="dias_credito" sortConfig={provSort} onSort={sortProv} />
                </tr>
              </thead>
              <tbody>
                {sortedProveedores.length === 0 ? (
                  <tr>
                    <td colSpan={4}>Sin proveedores registrados.</td>
                  </tr>
                ) : (
                  sortedProveedores.map((p) => {
                    const isContado = p.condicion_pago === "contado"
                    return (
                      <tr key={p.id}>
                        <td><strong>{p.nombre}</strong></td>
                        <td>
                          <div className="code-mono">{p.rtn || "—"}</div>
                          <div className="perm-help">{p.telefono || p.contacto || "—"}</div>
                        </td>
                        <td>
                          <div className="actions">
                            <button
                              type="button"
                              className={isContado ? "button" : "button button-quiet"}
                              disabled={saving || isContado}
                              onClick={() => void onToggleProveedorCondicion(p, "contado")}
                            >
                              Solo Contado
                            </button>
                            <button
                              type="button"
                              className={!isContado ? "button" : "button button-quiet"}
                              disabled={saving || !isContado}
                              onClick={() => void onToggleProveedorCondicion(p, "credito")}
                            >
                              Acepta Crédito
                            </button>
                          </div>
                        </td>
                        <td>
                          {isContado ? (
                            <span className="muted">No aplica (0 días)</span>
                          ) : (
                            <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
                              <input
                                type="number"
                                min="0"
                                max="365"
                                value={provDiasDraft[p.id] ?? String(p.dias_credito ?? 0)}
                                onChange={(e) =>
                                  setProvDiasDraft((prev) => ({ ...prev, [p.id]: e.target.value }))
                                }
                                style={{ width: 80 }}
                              />
                              <button
                                type="button"
                                className="button button-quiet"
                                disabled={saving}
                                onClick={() => void onSaveProveedorDias(p)}
                              >
                                Guardar
                              </button>
                              <button
                                type="button"
                                className="button button-quiet text-red-600 hover:text-red-700"
                                disabled={saving}
                                onClick={() => void onDeleteProveedor(p)}
                              >
                                Eliminar
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "flota" ? (
        <section className="panel stack">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
            <div>
              <h2>Flota · Estado rápido</h2>
              <p className="perm-help" style={{ marginBottom: 0 }}>
                Agrega o quita vehículos (camiones, montacargas, etc.), alterna entre Disponible y En mantenimiento, o restablece un bloqueo operativo.
              </p>
            </div>
            <button
              type="button"
              className="button"
              onClick={() => {
                setError(null)
                setSuccess("")
                setShowAddVehModal(true)
              }}
            >
              + Agregar vehículo
            </button>
          </div>
          <TableFullscreenContainer title="Flota · Estado rápido">
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <SortableTh label="Vehículo" sortKey="nombre" sortConfig={floSort} onSort={sortFlo} />
                  <SortableTh label="Vendedor" sortKey="vendedor_nombre" sortConfig={floSort} onSort={sortFlo} />
                  <SortableTh label="Estado actual" sortKey="estado_flota_label" sortConfig={floSort} onSort={sortFlo} />
                  <SortableTh label="Motivo mantenimiento" sortKey="motivo" sortConfig={floSort} onSort={sortFlo} />
                  <th>Acción rápida</th>
                </tr>
              </thead>
              <tbody>
                {sortedFlota.length === 0 ? (
                  <tr>
                    <td colSpan={5}>No hay vehículos registrados.</td>
                  </tr>
                ) : (
                  sortedFlota.map((v) => (
                    <tr key={v.id}>
                      <td>
                        <strong>{v.nombre}</strong>
                        <div className="perm-help">
                          {v.tipo_label}
                          {v.placa ? ` · Placa ${v.placa}` : ""}
                        </div>
                      </td>
                      <td>{v.vendedor_nombre}</td>
                      <td>
                        <span className="pill">{v.estado_flota_label}</span>
                      </td>
                      <td>
                        {v.en_mantenimiento ? (
                          <span className="perm-help">{v.motivo_mantenimiento || "En taller"}</span>
                        ) : (
                          <input
                            value={mantMotivoDraft[v.id] ?? ""}
                            onChange={(e) =>
                              setMantMotivoDraft((prev) => ({ ...prev, [v.id]: e.target.value }))
                            }
                            placeholder="Motivo opcional…"
                            style={{ maxWidth: 200 }}
                          />
                        )}
                      </td>
                      <td>
                        <div className="actions">
                          <button
                            type="button"
                            className={v.en_mantenimiento ? "button" : "button button-quiet"}
                            disabled={saving}
                            onClick={() => void onToggleMantenimiento(v)}
                          >
                            {v.en_mantenimiento ? "Marcar Disponible" : "En mantenimiento"}
                          </button>
                          {!v.disponible && !v.en_mantenimiento ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={saving}
                              onClick={() => void onRestablecerVehiculo(v)}
                            >
                              Restablecer bloqueo
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="button button-quiet"
                            style={{ color: "#b91c1c" }}
                            disabled={saving}
                            onClick={() => setVehToDelete(v)}
                          >
                            Quitar
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          </TableFullscreenContainer>

          <Modal
            open={showAddVehModal}
            onClose={() => setShowAddVehModal(false)}
            title="Agregar vehículo a la flota"
          >
            <form className="stack" onSubmit={onAddVehiculo}>
              <label>
                Nombre del vehículo *
                <input
                  value={vehNombre}
                  onChange={(e) => setVehNombre(e.target.value)}
                  placeholder="Ej. Camión 4, Montacargas Bodega…"
                  required
                />
              </label>
              <label>
                Tipo de vehículo
                <select value={vehTipo} onChange={(e) => setVehTipo(e.target.value)}>
                  {tiposVehiculo.map((t) => (
                    <option key={t.code} value={t.code}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </label>
              {vehTipo === "otro" ? (
                <label>
                  Especificar tipo (opcional)
                  <input
                    value={vehTipoCustom}
                    onChange={(e) => setVehTipoCustom(e.target.value)}
                    placeholder="Ej. Furgoneta, Grúa, Triciclo…"
                  />
                </label>
              ) : null}
              <label>
                Placa / Identificador (opcional)
                <input
                  value={vehPlaca}
                  onChange={(e) => setVehPlaca(e.target.value)}
                  placeholder="Ej. HAA-1234"
                />
              </label>
              <label>
                Vendedor asignado (opcional)
                <select value={vehVendedorId} onChange={(e) => setVehVendedorId(e.target.value)}>
                  <option value="">Sin vendedor asignado</option>
                  {vendedoresFlota.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.full_name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="actions">
                <button type="submit" className="button" disabled={saving || !vehNombre.trim()}>
                  {saving ? "Guardando…" : "Guardar vehículo"}
                </button>
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={() => setShowAddVehModal(false)}
                >
                  Cancelar
                </button>
              </div>
            </form>
          </Modal>

          <Modal
            open={vehToDelete !== null}
            onClose={() => setVehToDelete(null)}
            title={vehToDelete ? `Quitar vehículo · ${vehToDelete.nombre}` : "Quitar vehículo"}
          >
            {vehToDelete ? (
              <div className="stack">
                {vehToDelete.tiene_historial ? (
                  <p className="warning-banner" style={{ margin: 0 }}>
                    <strong>{vehToDelete.nombre}</strong> ya tiene historial operativo (rutas, cargas, facturas o mantenimientos).
                    Para proteger la contabilidad y los registros históricos, se dará de <strong>baja lógica</strong> y quedará oculto de la flota activa y de nuevos despachos.
                  </p>
                ) : (
                  <p style={{ margin: 0 }}>
                    <strong>{vehToDelete.nombre}</strong> no tiene historial operativo registrado, por lo que se{" "}
                    <strong>eliminará permanentemente</strong> de la flota. ¿Deseas continuar?
                  </p>
                )}
                <div className="actions">
                  <button
                    type="button"
                    className="button"
                    style={{ background: "#b91c1c", borderColor: "#b91c1c" }}
                    disabled={saving}
                    onClick={() => void onConfirmDeleteVehiculo()}
                  >
                    {saving
                      ? "Procesando…"
                      : vehToDelete.tiene_historial
                        ? "Confirmar baja lógica"
                        : "Eliminar permanentemente"}
                  </button>
                  <button
                    type="button"
                    className="button button-quiet"
                    disabled={saving}
                    onClick={() => setVehToDelete(null)}
                  >
                    Cancelar
                  </button>
                </div>
              </div>
            ) : null}
          </Modal>
        </section>
      ) : null}

      {tab === "fiscal_sar" ? (
        <div className="stack">
          {fiscalAlertas.length > 0 ? (
            <div
              role="alert"
              style={{
                border: "1px solid #dc2626",
                background: "#fef2f2",
                color: "#991b1b",
                borderRadius: "10px",
                padding: "0.85rem 1rem",
              }}
            >
              <strong style={{ display: "block", marginBottom: "0.35rem" }}>
                Avisos fiscales SAR activos ({fiscalAlertas.length})
              </strong>
              <ul style={{ margin: 0, paddingLeft: "1.2rem", fontSize: "0.9rem" }}>
                {fiscalAlertas.map((al, idx) => (
                  <li key={`${al.punto_id ?? "g"}-${al.codigo}-${idx}`}>{al.mensaje}</li>
                ))}
              </ul>
            </div>
          ) : null}

          <section className="panel stack">
            <div>
              <h2>Emisor Fiscal (SAR)</h2>
              <p className="perm-help">
                Datos oficiales impresos en el encabezado del ticket térmico 80 mm para todas las facturas fiscales.
              </p>
            </div>

            {emisorError ? (
              <div
                role="alert"
                style={{
                  border: "1px solid #dc2626",
                  background: "#fef2f2",
                  color: "#991b1b",
                  borderRadius: "8px",
                  padding: "0.65rem 0.85rem",
                  fontSize: "0.9rem",
                  fontWeight: 600,
                }}
              >
                {emisorError}
              </div>
            ) : null}

            <form onSubmit={onSaveEmisor} className="stack" style={{ gap: "0.8rem" }}>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                  gap: "0.75rem",
                }}
              >
                <label style={{ margin: 0 }}>
                  Nombre del Emisor (Razón / Depósito)
                  <input
                    value={emisorForm.nombre_emisor}
                    onChange={(e) => setEmisorForm((f) => ({ ...f, nombre_emisor: e.target.value }))}
                    placeholder="DEPOSITO OLANCHITO"
                    required
                  />
                </label>
                <label style={{ margin: 0 }}>
                  Nombre Comercial
                  <input
                    value={emisorForm.nombre_comercial}
                    onChange={(e) => setEmisorForm((f) => ({ ...f, nombre_comercial: e.target.value }))}
                    placeholder="POLLO REY"
                  />
                </label>
                <label style={{ margin: 0 }}>
                  Propietario
                  <input
                    value={emisorForm.propietario}
                    onChange={(e) => setEmisorForm((f) => ({ ...f, propietario: e.target.value }))}
                    placeholder="PROP. ELICEO CASTRO Y FAMILIA"
                  />
                </label>
                <label style={{ margin: 0 }}>
                  RTN Emisor
                  <input
                    value={emisorForm.rtn}
                    onChange={(e) => setEmisorForm((f) => ({ ...f, rtn: e.target.value }))}
                    placeholder="07051954000776"
                    required
                  />
                </label>
                <label style={{ margin: 0 }}>
                  Teléfono
                  <input
                    value={emisorForm.telefono}
                    onChange={(e) => setEmisorForm((f) => ({ ...f, telefono: e.target.value }))}
                    placeholder="2446-2493"
                  />
                </label>
                <label style={{ margin: 0 }}>
                  Correo electrónico
                  <input
                    type="email"
                    value={emisorForm.correo}
                    onChange={(e) => setEmisorForm((f) => ({ ...f, correo: e.target.value }))}
                    placeholder="tamar_1963@yahoo.es"
                  />
                </label>
              </div>
              <label style={{ margin: 0 }}>
                Dirección fiscal completa
                <textarea
                  rows={2}
                  value={emisorForm.direccion}
                  onChange={(e) => setEmisorForm((f) => ({ ...f, direccion: e.target.value }))}
                  placeholder="BO. EL CENTRO, CALLE PRINCIPAL, LOCAL DE ESQUINA..."
                />
              </label>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button type="submit" className="button" disabled={savingEmisor}>
                  {savingEmisor ? "Guardando emisor…" : "Guardar datos del emisor"}
                </button>
              </div>
            </form>
          </section>

          <section className="panel stack">
            <div>
              <h2>Rangos SAR por Punto de Venta y Rutas ({fiscalPuntos.length})</h2>
              <p className="perm-help">
                Configura el CAI, rango autorizado (formato <code>XXX-XXX-XX-XXXXXXXX</code>), correlativo actual y fecha límite de emisión para cada local fijo y ruta de vendedores Android. El sistema bloquea automáticamente solapamientos entre puntos.
              </p>
            </div>

            {fiscalPuntos.length === 0 ? (
              <p className="perm-help">No hay puntos de venta activos registrados.</p>
            ) : (
              <div className="stack" style={{ gap: "0.9rem" }}>
                {fiscalPuntos.map((punto) => {
                  const rango = punto.rango
                  const draft = rangoDrafts[punto.id] || {
                    cai: "",
                    rango_desde: "",
                    rango_hasta: "",
                    correlativo_actual: "",
                    fecha_limite_emision: "",
                  }
                  const pError = puntoErrors[punto.id] || ""
                  const pOk = puntoSuccess[punto.id] || ""
                  const isBusy = savingPuntoId === punto.id
                  const isRuta =
                    punto.code.toLowerCase().includes("ruta") ||
                    punto.name.toLowerCase().includes("ruta") ||
                    punto.code.toLowerCase().includes("movil")

                  return (
                    <form
                      key={punto.id}
                      onSubmit={(e) => void onSavePuntoRango(e, punto)}
                      style={{
                        border:
                          pError || rango?.alerta_vencido || rango?.alerta_agotado
                            ? "1.5px solid #dc2626"
                            : rango?.alerta_pocas_facturas
                              ? "1.5px solid #d97706"
                              : "1px solid var(--line, #cbd5e1)",
                        borderRadius: "10px",
                        padding: "0.95rem 1rem",
                        background: "#ffffff",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "0.6rem",
                          flexWrap: "wrap",
                          marginBottom: "0.75rem",
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                          <strong style={{ fontSize: "1rem", color: "#0f172a" }}>{punto.name}</strong>
                          <span className="code-mono" style={{ fontSize: "0.78rem", color: "#64748b" }}>
                            ({punto.code})
                          </span>
                          <span className={isRuta ? "badge-pill badge-info" : "badge-pill badge-muted"}>
                            {isRuta ? "Ruta / App Android" : "Punto Fijo"}
                          </span>
                        </div>

                        <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
                          {!rango ? (
                            <span className="badge-pill badge-muted">Sin rango SAR asignado</span>
                          ) : (
                            <>
                              {rango.alerta_vencido ? (
                                <span className="badge-pill badge-danger">CAI Vencido</span>
                              ) : null}
                              {rango.alerta_agotado ? (
                                <span className="badge-pill badge-danger">Rango Agotado (0 disp.)</span>
                              ) : null}
                              {!rango.alerta_agotado && rango.alerta_pocas_facturas ? (
                                <span
                                  className="badge-pill"
                                  style={{
                                    background: "#fef3c7",
                                    color: "#92400e",
                                    border: "1px solid #f59e0b",
                                  }}
                                >
                                  Pocas facturas ({rango.facturas_restantes} disp.)
                                </span>
                              ) : null}
                              {!rango.alerta_vencido && !rango.alerta_agotado && !rango.alerta_pocas_facturas ? (
                                <span className="badge-pill badge-ok">
                                  Vigente · {rango.facturas_restantes.toLocaleString("es-HN")} disp.
                                </span>
                              ) : null}
                            </>
                          )}
                        </div>
                      </div>

                      {pError ? (
                        <div
                          role="alert"
                          style={{
                            border: "1px solid #dc2626",
                            background: "#fef2f2",
                            color: "#991b1b",
                            borderRadius: "8px",
                            padding: "0.65rem 0.85rem",
                            marginBottom: "0.75rem",
                            fontSize: "0.88rem",
                            fontWeight: 600,
                          }}
                        >
                          {pError}
                        </div>
                      ) : null}

                      {pOk ? (
                        <div
                          style={{
                            border: "1px solid #16a34a",
                            background: "#f0fdf4",
                            color: "#166534",
                            borderRadius: "8px",
                            padding: "0.55rem 0.8rem",
                            marginBottom: "0.75rem",
                            fontSize: "0.86rem",
                            fontWeight: 600,
                          }}
                        >
                          {pOk}
                        </div>
                      ) : null}

                      <div
                        style={{
                          display: "grid",
                          gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                          gap: "0.65rem",
                        }}
                      >
                        <label style={{ margin: 0, gridColumn: "span 2" }}>
                          CAI Autorizado
                          <input
                            value={draft.cai}
                            onChange={(e) => updateRangoDraft(punto.id, "cai", e.target.value)}
                            placeholder="47A6DD-53A082-4563E0-63BE03-090935-5B"
                            className="code-mono"
                            required
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Fecha límite de emisión
                          <input
                            type="date"
                            value={draft.fecha_limite_emision}
                            onChange={(e) => updateRangoDraft(punto.id, "fecha_limite_emision", e.target.value)}
                            required
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Rango desde (SAR)
                          <input
                            value={draft.rango_desde}
                            onChange={(e) => updateRangoDraft(punto.id, "rango_desde", e.target.value)}
                            placeholder="000-001-01-00337851"
                            className="code-mono"
                            required
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Rango hasta (SAR)
                          <input
                            value={draft.rango_hasta}
                            onChange={(e) => updateRangoDraft(punto.id, "rango_hasta", e.target.value)}
                            placeholder="000-001-01-00387850"
                            className="code-mono"
                            required
                          />
                        </label>
                        <label style={{ margin: 0 }}>
                          Correlativo actual (siguiente)
                          <input
                            value={draft.correlativo_actual}
                            onChange={(e) => updateRangoDraft(punto.id, "correlativo_actual", e.target.value)}
                            placeholder="000-001-01-00337851"
                            className="code-mono"
                            required
                          />
                        </label>
                      </div>

                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "0.75rem",
                          flexWrap: "wrap",
                          marginTop: "0.75rem",
                        }}
                      >
                        <span className="perm-help" style={{ margin: 0 }}>
                          {rango
                            ? `Siguiente factura: ${rango.correlativo_actual_formateado} · Límite: ${rango.fecha_limite_emision || rango.fecha_limite || "—"}`
                            : "Aún sin numeración SAR configurada para este punto."}
                        </span>
                        <button type="submit" className="button" disabled={isBusy}>
                          {isBusy ? "Guardando…" : "Guardar rango SAR"}
                        </button>
                      </div>
                    </form>
                  )
                })}
              </div>
            )}
          </section>
        </div>
      ) : null}

      <section className="panel stack" style={{ marginTop: "1rem" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "1rem",
            flexWrap: "wrap",
          }}
        >
          <div>
            <h2>Actualización App Vendedores (Android)</h2>
            <p className="perm-help" style={{ marginBottom: 0 }}>
              Controla la versión mínima permitida en campo y comparte el enlace directo de descarga del APK.
            </p>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
            <button
              type="button"
              className="button button-quiet"
              disabled={checkingGithub}
              onClick={() => void checkGithubLatest()}
            >
              {checkingGithub ? "Verificando…" : "Verificar en GitHub"}
            </button>
            <a
              href={githubRelease?.download_url || downloadUrl || DEFAULT_APK_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="button button-quiet"
            >
              Descargar APK (v{githubRelease?.version_name || latestVersionName || "1.0.0"})
            </a>
          </div>
        </div>

        {githubError ? <p className="error-banner">{githubError}</p> : null}

        {githubRelease &&
        publishedAppVersion &&
        isGithubReleaseNewer(githubRelease, publishedAppVersion) ? (
          <div
            style={{
              border: "1px solid var(--accent, #2563eb)",
              background: "rgba(37, 99, 235, 0.08)",
              borderRadius: "8px",
              padding: "0.75rem 1rem",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "0.75rem",
              flexWrap: "wrap",
            }}
          >
            <p style={{ margin: 0 }}>
              <strong>
                Nueva versión detectada en GitHub: {githubRelease.tag_name || `v${githubRelease.version_name}`} (código{" "}
                {githubRelease.suggested_version_code})
              </strong>
              {githubRelease.release_notes ? ` — ${githubRelease.release_notes}` : ""}
            </p>
            <button
              type="button"
              className="button"
              disabled={savingAppVersion}
              onClick={() => void onPublishGithubRelease(githubRelease)}
            >
              {savingAppVersion ? "Publicando…" : "Cargar y publicar aviso a vendedores"}
            </button>
          </div>
        ) : null}

        <form onSubmit={onSaveAppVersion} className="stack" style={{ gap: "0.75rem" }}>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "0.75rem",
            }}
          >
            <label style={{ margin: 0 }}>
              Código de versión mínimo (versionCode)
              <input
                type="number"
                min={1}
                step={1}
                value={minVersionCode}
                onChange={(e) => setMinVersionCode(e.target.value)}
                required
              />
            </label>
            <label style={{ margin: 0 }}>
              Nombre de versión (ej. 1.0.1)
              <input
                type="text"
                value={latestVersionName}
                onChange={(e) => setLatestVersionName(e.target.value)}
                placeholder="1.0.1"
                required
              />
            </label>
          </div>

          <label style={{ margin: 0 }}>
            Mensaje de aviso
            <textarea
              rows={2}
              value={updateMessage}
              onChange={(e) => setUpdateMessage(e.target.value)}
              placeholder="Hay una nueva versión obligatoria de la app. Actualiza para continuar."
              required
            />
          </label>

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "1rem",
              flexWrap: "wrap",
            }}
          >
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "0.5rem",
                margin: 0,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={forceUpdate}
                onChange={(e) => setForceUpdate(e.target.checked)}
                style={{ width: "auto" }}
              />
              <span>Bloqueo obligatorio</span>
            </label>

            <button type="submit" className="button" disabled={savingAppVersion}>
              {savingAppVersion ? "Publicando…" : "Publicar aviso de actualización"}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}
