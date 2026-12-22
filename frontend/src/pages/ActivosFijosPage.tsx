import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"

interface CuentaContableOpt {
  id: number
  codigo: string
  nombre: string
  tipo: string
  naturaleza: string
}

interface CompraRecienteOpt {
  id: number
  codigo: string
  numero_factura: string
  fecha: string
  total: string
  proveedor__nombre: string
}

interface ResumenActivos {
  kpis: {
    activos_vigentes: number
    activos_baja_o_vendidos: number
    categorias_activas: number
    bajas_pendientes: number
    costo_total: string
    depreciacion_acumulada_total: string
    valor_libros_total: string
  }
  cuentas_contables: CuentaContableOpt[]
  compras_recientes: CompraRecienteOpt[]
}

interface CategoriaActivo {
  id: number
  nombre: string
  vida_util_meses: number
  valor_residual_porcentaje: string
  cuenta_activo: number
  cuenta_activo_codigo: string
  cuenta_activo_nombre: string
  cuenta_depreciacion_acumulada: number
  cuenta_dep_acum_codigo: string
  cuenta_dep_acum_nombre: string
  cuenta_gasto_depreciacion: number
  cuenta_gasto_dep_codigo: string
  cuenta_gasto_dep_nombre: string
  activo: boolean
}

interface DepreciacionItem {
  id: number
  activo: number
  activo_codigo: string
  activo_nombre: string
  categoria_nombre: string
  anio: number
  mes: number
  monto_depreciado: string
  partida_contable: number | null
  partida_numero: string
  ejecutado_por_nombre: string
  creado_en: string
}

interface BajaActivoItem {
  id: number
  activo: number
  activo_codigo: string
  activo_nombre: string
  fecha: string
  motivo: string
  valor_venta: string | null
  ganancia_perdida: string
  estado: "pendiente" | "aprobada" | "rechazada"
  estado_display: string
  solicitado_por: number | null
  solicitado_por_nombre: string
  aprobado_por: number | null
  aprobado_por_nombre: string
  aprobado_en: string | null
  partida_contable: number | null
  partida_numero: string
}

interface ActivoFijoItem {
  id: number
  codigo: string
  nombre: string
  descripcion: string
  categoria: number
  categoria_nombre: string
  fecha_adquisicion: string
  costo_adquisicion: string
  valor_residual: string
  vida_util_meses: number
  depreciacion_acumulada: string
  valor_en_libros: string
  depreciacion_mensual_estimada: string
  ubicacion: string
  responsable: string
  compra_origen: number | null
  compra_codigo: string
  estado: "activo" | "dado_de_baja" | "vendido"
  estado_display: string
  creado_por_nombre: string
  historial_depreciaciones?: DepreciacionItem[]
  bajas?: BajaActivoItem[]
}

interface EjecucionDepreciacionRes {
  anio: number
  mes: number
  fecha_contable: string
  procesados: number
  omitidos_ya_depreciados: number
  omitidos_depreciados_total: number
  total_depreciado: string
  partida_id: number | null
  partida_numero: string | null
}

type TabKey = "catalogo" | "depreciaciones" | "bajas" | "categorias"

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

const moneyFmt = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function formatMoney(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return "L 0.00"
  const num = Number(value)
  if (Number.isNaN(num)) return String(value)
  return moneyFmt.format(num)
}

function formatDate(value: string | null | undefined) {
  if (!value) return "—"
  const [y, m, d] = value.slice(0, 10).split("-")
  return y && m && d ? `${d}/${m}/${y}` : value
}

export function ActivosFijosPage() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code || ""
  const isGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")
  const hasAccess = isGerencia || roleCode === "contador" || can("contabilidad.libros")

  const today = useMemo(() => new Date(), [])
  const [tab, setTab] = useState<TabKey>("catalogo")
  const [anioRun, setAnioRun] = useState<number>(today.getFullYear())
  const [mesRun, setMesRun] = useState<number>(today.getMonth() + 1)

  const [resumen, setResumen] = useState<ResumenActivos | null>(null)
  const [categorias, setCategorias] = useState<CategoriaActivo[]>([])
  const [activos, setActivos] = useState<ActivoFijoItem[]>([])
  const [depreciaciones, setDepreciaciones] = useState<DepreciacionMensualItemFallback[]>([])
  const [bajas, setBajas] = useState<BajaActivoItem[]>([])

  const [q, setQ] = useState("")
  const [estadoFilter, setEstadoFilter] = useState("")
  const [categoriaFilter, setCategoriaFilter] = useState("")
  const [depAnioFilter, setDepAnioFilter] = useState("")
  const [depMesFilter, setDepMesFilter] = useState("")

  const [loading, setLoading] = useState(true)
  const [runningDep, setRunningDep] = useState(false)
  const [error, setError] = useState("")
  const [feedback, setFeedback] = useState("")

  // Modales
  const [modalActivoOpen, setModalActivoOpen] = useState(false)
  const [modalCategoriaOpen, setModalCategoriaOpen] = useState(false)
  const [modalBajaOpen, setModalBajaOpen] = useState(false)
  const [detalleActivo, setDetalleActivo] = useState<ActivoFijoItem | null>(null)

  // Form Nuevo Activo
  const [actNombre, setActNombre] = useState("")
  const [actCategoria, setActCategoria] = useState("")
  const [actFecha, setActFecha] = useState(() => getLocalDateISO(today))
  const [actCosto, setActCosto] = useState("")
  const [actResidual, setActResidual] = useState("")
  const [actVidaMeses, setActVidaMeses] = useState("60")
  const [actUbicacion, setActUbicacion] = useState("")
  const [actResponsable, setActResponsable] = useState("")
  const [actCompraOrigen, setActCompraOrigen] = useState("")
  const [actDescripcion, setActDescripcion] = useState("")

  // Form Nueva Categoría
  const [catNombre, setCatNombre] = useState("")
  const [catVidaMeses, setCatVidaMeses] = useState("60")
  const [catResidualPct, setCatResidualPct] = useState("0.00")
  const [catCtaActivo, setCatCtaActivo] = useState("")
  const [catCtaDepAcum, setCatCtaDepAcum] = useState("")
  const [catCtaGastoDep, setCatCtaGastoDep] = useState("")

  // Form Solicitud Baja
  const [bajaActivoId, setBajaActivoId] = useState("")
  const [bajaFecha, setBajaFecha] = useState(() => getLocalDateISO(today))
  const [bajaValorVenta, setBajaValorVenta] = useState("")
  const [bajaMotivo, setBajaMotivo] = useState("")

  const loadAll = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const activosParams = new URLSearchParams()
      if (q.trim()) activosParams.set("q", q.trim())
      if (estadoFilter) activosParams.set("estado", estadoFilter)
      if (categoriaFilter) activosParams.set("categoria", categoriaFilter)

      const depParams = new URLSearchParams()
      if (depAnioFilter.trim()) depParams.set("anio", depAnioFilter.trim())
      if (depMesFilter) depParams.set("mes", depMesFilter)

      const [resData, catData, actData, depData, bajaData] = await Promise.all([
        api<ResumenActivos>("/api/activos-fijos/resumen/"),
        api<CategoriaActivo[]>("/api/activos-fijos/categorias/"),
        api<ActivoFijoItem[]>(`/api/activos-fijos/activos/?${activosParams.toString()}`),
        api<DepreciacionItem[]>(`/api/activos-fijos/depreciaciones/?${depParams.toString()}`),
        api<BajaActivoItem[]>("/api/activos-fijos/bajas/"),
      ])
      setResumen(resData)
      setCategorias(catData)
      setActivos(actData)
      setDepreciaciones(depData)
      setBajas(bajaData)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar los activos fijos.")
    } finally {
      setLoading(false)
    }
  }, [q, estadoFilter, categoriaFilter, depAnioFilter, depMesFilter])

  useEffect(() => {
    if (hasAccess) {
      void loadAll()
    }
  }, [hasAccess, loadAll])

  if (!hasAccess) {
    return <Navigate to="/" replace />
  }

  const handleEjecutarDepreciacion = async () => {
    setRunningDep(true)
    setError("")
    setFeedback("")
    try {
      const res = await api<EjecucionDepreciacionRes>(
        "/api/activos-fijos/depreciaciones/ejecutar/",
        {
          method: "POST",
          body: JSON.stringify({ anio: anioRun, mes: mesRun }),
        },
      )
      if (res.procesados === 0) {
        setFeedback(
          `Período ${String(res.mes).padStart(2, "0")}/${res.anio}: sin activos nuevos por depreciar (${res.omitidos_ya_depreciados} ya depreciados este mes).`,
        )
      } else {
        setFeedback(
          `Depreciación ${String(res.mes).padStart(2, "0")}/${res.anio} ejecutada: ${res.procesados} activo(s), total ${formatMoney(res.total_depreciado)}, Partida ${res.partida_numero || "generada"}.`,
        )
      }
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error al ejecutar depreciación del mes.")
    } finally {
      setRunningDep(false)
    }
  }

  const handleCreateActivo = async (e: FormEvent) => {
    e.preventDefault()
    setError("")
    setFeedback("")
    try {
      await api("/api/activos-fijos/activos/", {
        method: "POST",
        body: JSON.stringify({
          nombre: actNombre.trim(),
          categoria: Number(actCategoria),
          fecha_adquisicion: actFecha,
          costo_adquisicion: actCosto,
          valor_residual: actResidual || "0.00",
          vida_util_meses: Number(actVidaMeses),
          ubicacion: actUbicacion.trim(),
          responsable: actResponsable.trim(),
          compra_origen: actCompraOrigen ? Number(actCompraOrigen) : null,
          descripcion: actDescripcion.trim(),
        }),
      })
      setModalActivoOpen(false)
      setActNombre("")
      setActCosto("")
      setActResidual("")
      setActUbicacion("")
      setActResponsable("")
      setActCompraOrigen("")
      setActDescripcion("")
      setFeedback("Activo fijo registrado correctamente.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo registrar el activo fijo.")
    }
  }

  const handleCreateCategoria = async (e: FormEvent) => {
    e.preventDefault()
    setError("")
    setFeedback("")
    try {
      await api("/api/activos-fijos/categorias/", {
        method: "POST",
        body: JSON.stringify({
          nombre: catNombre.trim(),
          vida_util_meses: Number(catVidaMeses),
          valor_residual_porcentaje: catResidualPct || "0.00",
          cuenta_activo: Number(catCtaActivo),
          cuenta_depreciacion_acumulada: Number(catCtaDepAcum),
          cuenta_gasto_depreciacion: Number(catCtaGastoDep),
        }),
      })
      setModalCategoriaOpen(false)
      setCatNombre("")
      setFeedback("Categoría de activo creada correctamente.")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo crear la categoría.")
    }
  }

  const handleSolicitarBaja = async (e: FormEvent) => {
    e.preventDefault()
    setError("")
    setFeedback("")
    try {
      await api("/api/activos-fijos/bajas/", {
        method: "POST",
        body: JSON.stringify({
          activo: Number(bajaActivoId),
          fecha: bajaFecha,
          motivo: bajaMotivo.trim(),
          valor_venta: bajaValorVenta.trim() !== "" ? bajaValorVenta.trim() : null,
        }),
      })
      setModalBajaOpen(false)
      setBajaActivoId("")
      setBajaValorVenta("")
      setBajaMotivo("")
      setFeedback("Solicitud de baja registrada y enviada para aprobación de Gerencia.")
      setTab("bajas")
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo registrar la solicitud de baja.")
    }
  }

  const handleAprobarBaja = async (baja: BajaActivoItem) => {
    setError("")
    setFeedback("")
    try {
      const updated = await api<BajaActivoItem>(`/api/activos-fijos/bajas/${baja.id}/aprobar/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setFeedback(
        `Baja de ${updated.activo_codigo} aprobada. Partida contable: ${updated.partida_numero || "generada"}.`,
      )
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo aprobar la baja.")
    }
  }

  const handleRechazarBaja = async (baja: BajaActivoItem) => {
    setError("")
    setFeedback("")
    try {
      await api(`/api/activos-fijos/bajas/${baja.id}/rechazar/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setFeedback(`Solicitud de baja de ${baja.activo_codigo} rechazada.`)
      await loadAll()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo rechazar la baja.")
    }
  }

  const openDetalleActivo = async (id: number) => {
    try {
      const detail = await api<ActivoFijoItem>(`/api/activos-fijos/activos/${id}/`)
      setDetalleActivo(detail)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el detalle del activo.")
    }
  }

  const openBajaModalFor = (activoId?: number) => {
    if (activoId) setBajaActivoId(String(activoId))
    setBajaFecha(getLocalDateISO())
    setBajaValorVenta("")
    setBajaMotivo("")
    setModalBajaOpen(true)
  }

  const activosVigentes = activos.filter((a) => a.estado === "activo")
  const activoParaBaja = activos.find((a) => String(a.id) === bajaActivoId)
  const gananciaPerdidaPreview = useMemo(() => {
    if (!activoParaBaja) return null
    const libros = Number(activoParaBaja.valor_en_libros || 0)
    const venta = bajaValorVenta.trim() !== "" ? Number(bajaValorVenta) : 0
    if (Number.isNaN(venta)) return null
    return venta - libros
  }, [activoParaBaja, bajaValorVenta])

  const cuentasActivo = (resumen?.cuentas_contables || []).filter((c) => c.codigo.startsWith("1201"))
  const cuentasDepAcum = (resumen?.cuentas_contables || []).filter((c) => c.codigo.startsWith("1202"))
  const cuentasGastoDep = (resumen?.cuentas_contables || []).filter((c) => c.codigo.startsWith("61"))

  return (
    <div className="page-wrap">
      <header className="page-header" style={{ display: "flex", flexWrap: "wrap", gap: "1rem", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h1>Activos Fijos</h1>
          <p className="subtitle">
            Control de propiedad, planta y equipo, depreciación mensual automática en línea recta y bajas contables.
          </p>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center" }}>
          <select
            aria-label="Mes de depreciación"
            value={mesRun}
            onChange={(e) => setMesRun(Number(e.target.value))}
          >
            {MESES.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
          <input
            aria-label="Año de depreciación"
            type="number"
            min={2000}
            max={2100}
            value={anioRun}
            onChange={(e) => setAnioRun(Number(e.target.value))}
            style={{ width: "5.5rem" }}
          />
          <button
            type="button"
            className="btn-primary"
            disabled={runningDep}
            onClick={() => void handleEjecutarDepreciacion()}
          >
            {runningDep ? "Ejecutando…" : "Ejecutar Depreciación del Mes"}
          </button>
        </div>
      </header>

      {error ? <p className="msg-error" role="alert">{error}</p> : null}
      {feedback ? <p className="msg-ok">{feedback}</p> : null}

      {resumen ? (
        <section className="kpi-strip" aria-label="Resumen de activos fijos">
          <div className="kpi-box">
            <span className="kpi-label">Activos Vigentes</span>
            <strong className="kpi-value">{resumen.kpis.activos_vigentes}</strong>
          </div>
          <div className="kpi-box">
            <span className="kpi-label">Costo Adquisición</span>
            <strong className="kpi-value">{formatMoney(resumen.kpis.costo_total)}</strong>
          </div>
          <div className="kpi-box kpi-gold">
            <span className="kpi-label">Depreciación Acumulada</span>
            <strong className="kpi-value">{formatMoney(resumen.kpis.depreciacion_acumulada_total)}</strong>
          </div>
          <div className="kpi-box">
            <span className="kpi-label">Valor en Libros</span>
            <strong className="kpi-value">{formatMoney(resumen.kpis.valor_libros_total)}</strong>
          </div>
          <div className="kpi-box kpi-red">
            <span className="kpi-label">Bajas Pendientes</span>
            <strong className="kpi-value">{resumen.kpis.bajas_pendientes}</strong>
          </div>
        </section>
      ) : null}

      <div className="account-tabs" role="tablist" aria-label="Secciones de Activos Fijos">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "catalogo"}
          className={tab === "catalogo" ? "active" : ""}
          onClick={() => setTab("catalogo")}
        >
          Catálogo de Activos ({activos.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "depreciaciones"}
          className={tab === "depreciaciones" ? "active" : ""}
          onClick={() => setTab("depreciaciones")}
        >
          Historial de Depreciaciones ({depreciaciones.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "bajas"}
          className={tab === "bajas" ? "active" : ""}
          onClick={() => setTab("bajas")}
        >
          Bajas de Activos ({bajas.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "categorias"}
          className={tab === "categorias" ? "active" : ""}
          onClick={() => setTab("categorias")}
        >
          Categorías ({categorias.length})
        </button>
      </div>

      {tab === "catalogo" ? (
        <section className="panel">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem" }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", flex: 1 }}>
              <input
                type="search"
                placeholder="Buscar código, nombre, ubicación…"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                style={{ minWidth: "220px", flex: 1, maxWidth: "320px" }}
              />
              <select value={estadoFilter} onChange={(e) => setEstadoFilter(e.target.value)}>
                <option value="">Todos los estados</option>
                <option value="activo">Activos</option>
                <option value="dado_de_baja">Dados de baja</option>
                <option value="vendido">Vendidos</option>
              </select>
              <select value={categoriaFilter} onChange={(e) => setCategoriaFilter(e.target.value)}>
                <option value="">Todas las categorías</option>
                {categorias.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.nombre}
                  </option>
                ))}
              </select>
            </div>

            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <button type="button" className="btn-secondary" onClick={() => openBajaModalFor()}>
                + Solicitar Baja
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => {
                  if (categorias.length > 0 && !actCategoria) {
                    setActCategoria(String(categorias[0].id))
                    setActVidaMeses(String(categorias[0].vida_util_meses))
                  }
                  setModalActivoOpen(true)
                }}
              >
                + Nuevo Activo
              </button>
            </div>
          </div>

          {loading ? (
            <p>Cargando activos fijos…</p>
          ) : activos.length === 0 ? (
            <p className="empty-state">No hay activos fijos registrados con los filtros actuales.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Código</th>
                    <th>Activo</th>
                    <th>Categoría</th>
                    <th>Adquisición</th>
                    <th className="money">Costo</th>
                    <th className="money">Dep. Acum.</th>
                    <th className="money">Valor Libros</th>
                    <th>Estado</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {activos.map((a) => (
                    <tr key={a.id}>
                      <td><strong>{a.codigo}</strong></td>
                      <td>
                        <div>{a.nombre}</div>
                        {a.ubicacion || a.responsable ? (
                          <small style={{ color: "var(--muted)" }}>
                            {[a.ubicacion, a.responsable].filter(Boolean).join(" · ")}
                          </small>
                        ) : null}
                      </td>
                      <td>{a.categoria_nombre}</td>
                      <td>{formatDate(a.fecha_adquisicion)}</td>
                      <td className="money">{formatMoney(a.costo_adquisicion)}</td>
                      <td className="money">{formatMoney(a.depreciacion_acumulada)}</td>
                      <td className="money"><strong>{formatMoney(a.valor_en_libros)}</strong></td>
                      <td>
                        <span
                          className={`badge-pill ${
                            a.estado === "activo"
                              ? "badge-ok"
                              : a.estado === "vendido"
                                ? "badge-info"
                                : "badge-muted"
                          }`}
                        >
                          {a.estado_display}
                        </span>
                      </td>
                      <td>
                        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                          <button type="button" className="btn-secondary" onClick={() => void openDetalleActivo(a.id)}>
                            Detalle
                          </button>
                          {a.estado === "activo" ? (
                            <button type="button" className="btn-secondary" onClick={() => openBajaModalFor(a.id)}>
                              Baja
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {tab === "depreciaciones" ? (
        <section className="panel">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "1rem", alignItems: "center" }}>
            <input
              type="number"
              placeholder="Año (ej. 2026)"
              value={depAnioFilter}
              onChange={(e) => setDepAnioFilter(e.target.value)}
              style={{ width: "9rem" }}
            />
            <select value={depMesFilter} onChange={(e) => setDepMesFilter(e.target.value)}>
              <option value="">Todos los meses</option>
              {MESES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          {depreciaciones.length === 0 ? (
            <p className="empty-state">No hay depreciaciones registradas.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Período</th>
                    <th>Código</th>
                    <th>Activo</th>
                    <th>Categoría</th>
                    <th className="money">Monto Depreciado</th>
                    <th>Partida Contable</th>
                    <th>Ejecutado por</th>
                  </tr>
                </thead>
                <tbody>
                  {depreciaciones.map((d) => (
                    <tr key={d.id}>
                      <td>{String(d.mes).padStart(2, "0")}/{d.anio}</td>
                      <td><strong>{d.activo_codigo}</strong></td>
                      <td>{d.activo_nombre}</td>
                      <td>{d.categoria_nombre}</td>
                      <td className="money">{formatMoney(d.monto_depreciado)}</td>
                      <td>{d.partida_numero || "—"}</td>
                      <td>{d.ejecutado_por_nombre || "Sistema / Cron"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {tab === "bajas" ? (
        <section className="panel">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem", flexWrap: "wrap", gap: "0.5rem" }}>
            <p style={{ margin: 0, color: "var(--muted)" }}>
              Las bajas requieren aprobación de Gerencia o Administración (con segregación anti auto-aprobación).
            </p>
            <button type="button" className="btn-primary" onClick={() => openBajaModalFor()}>
              + Solicitar Baja
            </button>
          </div>

          {bajas.length === 0 ? (
            <p className="empty-state">No hay solicitudes o registros de bajas de activos.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Fecha</th>
                    <th>Activo</th>
                    <th>Motivo</th>
                    <th className="money">Valor Venta</th>
                    <th className="money">Ganancia / Pérdida</th>
                    <th>Estado</th>
                    <th>Partida</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {bajas.map((b) => {
                    const esMismoUsuario = Boolean(user?.id && b.solicitado_por && user.id === b.solicitado_por)
                    return (
                      <tr key={b.id}>
                        <td>{formatDate(b.fecha)}</td>
                        <td>
                          <strong>{b.activo_codigo}</strong> · {b.activo_nombre}
                        </td>
                        <td>{b.motivo}</td>
                        <td className="money">{b.valor_venta !== null ? formatMoney(b.valor_venta) : "Descarte"}</td>
                        <td className="money">
                          <span className={Number(b.ganancia_perdida) >= 0 ? "badge-pill badge-ok" : "badge-pill badge-danger"}>
                            {formatMoney(b.ganancia_perdida)}
                          </span>
                        </td>
                        <td>
                          <span
                            className={`badge-pill ${
                              b.estado === "aprobada"
                                ? "badge-ok"
                                : b.estado === "rechazada"
                                  ? "badge-danger"
                                  : "badge-warn"
                            }`}
                          >
                            {b.estado_display}
                          </span>
                        </td>
                        <td>{b.partida_numero || "—"}</td>
                        <td>
                          {b.estado === "pendiente" && isGerencia ? (
                            <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                              <button
                                type="button"
                                className="btn-primary"
                                disabled={esMismoUsuario}
                                title={esMismoUsuario ? "No puedes aprobar una baja solicitada por ti mismo" : "Aprobar baja"}
                                onClick={() => void handleAprobarBaja(b)}
                              >
                                Aprobar
                              </button>
                              <button
                                type="button"
                                className="btn-secondary"
                                onClick={() => void handleRechazarBaja(b)}
                              >
                                Rechazar
                              </button>
                            </div>
                          ) : (
                            <small style={{ color: "var(--muted)" }}>
                              {b.aprobado_por_nombre ? `Por ${b.aprobado_por_nombre}` : "—"}
                            </small>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      {tab === "categorias" ? (
        <section className="panel">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem", flexWrap: "wrap", gap: "0.5rem" }}>
            <p style={{ margin: 0, color: "var(--muted)" }}>
              Configura la vida útil y las cuentas contables de activo, depreciación acumulada y gasto.
            </p>
            <button type="button" className="btn-primary" onClick={() => setModalCategoriaOpen(true)}>
              + Nueva Categoría
            </button>
          </div>

          {categorias.length === 0 ? (
            <p className="empty-state">No hay categorías configuradas aún. Crea la primera categoría para registrar activos.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Categoría</th>
                    <th>Vida Útil</th>
                    <th>Residual %</th>
                    <th>Cuenta Activo</th>
                    <th>Cuenta Dep. Acumulada</th>
                    <th>Cuenta Gasto Dep.</th>
                  </tr>
                </thead>
                <tbody>
                  {categorias.map((c) => (
                    <tr key={c.id}>
                      <td><strong>{c.nombre}</strong></td>
                      <td>{c.vida_util_meses} meses</td>
                      <td>{c.valor_residual_porcentaje}%</td>
                      <td>{c.cuenta_activo_codigo} · {c.cuenta_activo_nombre}</td>
                      <td>{c.cuenta_dep_acum_codigo} · {c.cuenta_dep_acum_nombre}</td>
                      <td>{c.cuenta_gasto_dep_codigo} · {c.cuenta_gasto_dep_nombre}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : null}

      <Modal open={modalActivoOpen} onClose={() => setModalActivoOpen(false)} title="Nuevo Activo Fijo">
        <form onSubmit={(e) => void handleCreateActivo(e)} style={{ display: "grid", gap: "0.75rem" }}>
          <label>
            Nombre del activo *
            <input required value={actNombre} onChange={(e) => setActNombre(e.target.value)} placeholder="Ej. Cuarto Frío Secundario" />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "0.75rem" }}>
            <label>
              Categoría *
              <select
                required
                value={actCategoria}
                onChange={(e) => {
                  setActCategoria(e.target.value)
                  const found = categorias.find((c) => String(c.id) === e.target.value)
                  if (found) setActVidaMeses(String(found.vida_util_meses))
                }}
              >
                <option value="">Seleccione categoría…</option>
                {categorias.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.nombre}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Fecha de adquisición *
              <input required type="date" value={actFecha} onChange={(e) => setActFecha(e.target.value)} />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: "0.75rem" }}>
            <label>
              Costo adquisición (L) *
              <input required type="number" step="0.01" min="0.01" value={actCosto} onChange={(e) => setActCosto(e.target.value)} />
            </label>
            <label>
              Valor residual (L)
              <input type="number" step="0.01" min="0" value={actResidual} onChange={(e) => setActResidual(e.target.value)} placeholder="0.00" />
            </label>
            <label>
              Vida útil (meses) *
              <input required type="number" min="1" value={actVidaMeses} onChange={(e) => setActVidaMeses(e.target.value)} />
            </label>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "0.75rem" }}>
            <label>
              Ubicación
              <input value={actUbicacion} onChange={(e) => setActUbicacion(e.target.value)} placeholder="Ej. Bodega Principal" />
            </label>
            <label>
              Responsable
              <input value={actResponsable} onChange={(e) => setActResponsable(e.target.value)} placeholder="Ej. Encargado de Bodega" />
            </label>
          </div>
          <label>
            Compra de origen (opcional)
            <select value={actCompraOrigen} onChange={(e) => setActCompraOrigen(e.target.value)}>
              <option value="">Sin compra vinculada</option>
              {(resumen?.compras_recientes || []).map((cmp) => (
                <option key={cmp.id} value={cmp.id}>
                  {cmp.codigo} · Fact. {cmp.numero_factura} ({cmp.proveedor__nombre})
                </option>
              ))}
            </select>
          </label>
          <label>
            Descripción / Serie
            <textarea rows={2} value={actDescripcion} onChange={(e) => setActDescripcion(e.target.value)} />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setModalActivoOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary">
              Guardar Activo
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={modalCategoriaOpen} onClose={() => setModalCategoriaOpen(false)} title="Nueva Categoría de Activo">
        <form onSubmit={(e) => void handleCreateCategoria(e)} style={{ display: "grid", gap: "0.75rem" }}>
          <label>
            Nombre de categoría *
            <input required value={catNombre} onChange={(e) => setCatNombre(e.target.value)} placeholder="Ej. Equipo de Refrigeración" />
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
            <label>
              Vida útil estándar (meses) *
              <input required type="number" min="1" value={catVidaMeses} onChange={(e) => setCatVidaMeses(e.target.value)} />
            </label>
            <label>
              Valor residual (%)
              <input type="number" step="0.01" min="0" max="99.99" value={catResidualPct} onChange={(e) => setCatResidualPct(e.target.value)} />
            </label>
          </div>
          <label>
            Cuenta contable de Activo *
            <select required value={catCtaActivo} onChange={(e) => setCatCtaActivo(e.target.value)}>
              <option value="">Seleccione cuenta…</option>
              {(cuentasActivo.length > 0 ? cuentasActivo : resumen?.cuentas_contables || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.codigo} · {c.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Cuenta de Depreciación Acumulada *
            <select required value={catCtaDepAcum} onChange={(e) => setCatCtaDepAcum(e.target.value)}>
              <option value="">Seleccione cuenta…</option>
              {(cuentasDepAcum.length > 0 ? cuentasDepAcum : resumen?.cuentas_contables || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.codigo} · {c.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Cuenta de Gasto por Depreciación *
            <select required value={catCtaGastoDep} onChange={(e) => setCatCtaGastoDep(e.target.value)}>
              <option value="">Seleccione cuenta…</option>
              {(cuentasGastoDep.length > 0 ? cuentasGastoDep : resumen?.cuentas_contables || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.codigo} · {c.nombre}
                </option>
              ))}
            </select>
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setModalCategoriaOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary">
              Crear Categoría
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={modalBajaOpen} onClose={() => setModalBajaOpen(false)} title="Solicitar Baja de Activo Fijo">
        <form onSubmit={(e) => void handleSolicitarBaja(e)} style={{ display: "grid", gap: "0.75rem" }}>
          <label>
            Activo vigente *
            <select required value={bajaActivoId} onChange={(e) => setBajaActivoId(e.target.value)}>
              <option value="">Seleccione activo…</option>
              {activosVigentes.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.codigo} · {a.nombre} (Libros: {formatMoney(a.valor_en_libros)})
                </option>
              ))}
            </select>
          </label>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
            <label>
              Fecha de baja *
              <input required type="date" value={bajaFecha} onChange={(e) => setBajaFecha(e.target.value)} />
            </label>
            <label>
              Valor de venta (opcional, L)
              <input
                type="number"
                step="0.01"
                min="0"
                value={bajaValorVenta}
                onChange={(e) => setBajaValorVenta(e.target.value)}
                placeholder="Vacío si es descarte"
              />
            </label>
          </div>
          {gananciaPerdidaPreview !== null ? (
            <p style={{ margin: 0, fontSize: "0.9rem" }}>
              Resultado estimado en baja:{" "}
              <strong>
                {gananciaPerdidaPreview >= 0 ? "Ganancia" : "Pérdida"} de {formatMoney(Math.abs(gananciaPerdidaPreview))}
              </strong>
            </p>
          ) : null}
          <label>
            Motivo de baja *
            <textarea required rows={3} value={bajaMotivo} onChange={(e) => setBajaMotivo(e.target.value)} placeholder="Describa el motivo de la baja o venta…" />
          </label>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="btn-secondary" onClick={() => setModalBajaOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="btn-primary">
              Enviar Solicitud
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={Boolean(detalleActivo)} onClose={() => setDetalleActivo(null)} title={detalleActivo ? `${detalleActivo.codigo} · ${detalleActivo.nombre}` : ""}>
        {detalleActivo ? (
          <div style={{ display: "grid", gap: "1rem" }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: "0.5rem" }}>
              <div><small>Categoría</small><div><strong>{detalleActivo.categoria_nombre}</strong></div></div>
              <div><small>Costo</small><div><strong>{formatMoney(detalleActivo.costo_adquisicion)}</strong></div></div>
              <div><small>Dep. Acumulada</small><div><strong>{formatMoney(detalleActivo.depreciacion_acumulada)}</strong></div></div>
              <div><small>Valor en Libros</small><div><strong>{formatMoney(detalleActivo.valor_en_libros)}</strong></div></div>
            </div>
            <div>
              <h4 style={{ margin: "0 0 0.5rem" }}>Depreciaciones Registradas</h4>
              {(detalleActivo.historial_depreciaciones || []).length === 0 ? (
                <p style={{ color: "var(--muted)", margin: 0 }}>Sin depreciaciones registradas aún.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Período</th>
                        <th className="money">Monto</th>
                        <th>Partida</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(detalleActivo.historial_depreciaciones || []).map((h) => (
                        <tr key={h.id}>
                          <td>{String(h.mes).padStart(2, "0")}/{h.anio}</td>
                          <td className="money">{formatMoney(h.monto_depreciado)}</td>
                          <td>{h.partida_numero || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  )
}

type DepreciacionMensualItemFallback = DepreciacionItem
