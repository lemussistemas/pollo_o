import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate, useSearchParams } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"

type FlotaItem = {
  id: number
  nombre: string
  ruta_predeterminada_label: string
  vendedor_nombre: string
  disponible: boolean
  estado_flota: string
  estado_flota_label: string
}

type MovimientoCamion = {
  id: number
  vehiculo_id: number
  vehiculo_nombre: string
  ruta_label: string
  vendedor_nombre: string
  fecha: string
  estado_operativo: string
  estado_label: string
  tiene_retorno: boolean
  total_cargado: string
  total_sobrante: string
  total_danado?: string
  productos_danados?: {
    producto_id: number | null
    codigo: string
    producto: string
    unidad: string
    cantidad: string
    vendedor: string
    ruta: string
    fecha: string
    motivo: string
  }[]
  lineas: {
    id: number
    producto_nombre: string
    unidad: string
    lote: string
    cargado: string
    despachado: string
    vendido: string
    sobrante: string
  }[]
}

type RetornoDetalle = {
  carga: {
    id: number
    vehiculo_nombre: string
    fecha: string
    estado?: string
    ruta_autorizada?: string
    regreso_declarado_en?: string | null
    declaracion_regreso?: { observaciones?: string; danados?: { producto?: string; cantidad?: number | string; motivo?: string }[] } | null
    productos_danados?: {
      producto_id: number | null
      codigo: string
      producto: string
      unidad: string
      cantidad: string
      motivo: string
    }[]
    lineas: {
      id: number
      producto_nombre: string
      unidad: string
      lote: string
      cantidad?: string
      cargado?: string
      despachado: string
      vendido: string
      pendiente: string
      regresado: string | null
      danado: string | null
    }[]
  } | null
  retorno: { id: number; nota: string } | null
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtQty(val: string | number, unidad: string) {
  const n = Number(val)
  return `${n.toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unidad === "libra" ? "LB" : "UN"}`
}

export function ReturnPage() {
  const { can } = useAuth()
  const allowed = can("distribucion.retorno")
  const canOperate = can("distribucion.retorno", "operate")
  const [searchParams] = useSearchParams()

  const [flota, setFlota] = useState<FlotaItem[]>([])
  const [movimientos, setMovimientos] = useState<MovimientoCamion[]>([])

  // Optional filters (ALL empty by default so user sees ALL trucks & recent movements immediately!)
  const [vehFilter, setVehFilter] = useState("")
  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [estadoFilter, setEstadoFilter] = useState("")

  // Selected load for return inspection
  const [selectedVeh, setSelectedVeh] = useState(searchParams.get("vehiculo") || "")
  const [selectedFecha, setSelectedFecha] = useState(searchParams.get("fecha") || "")
  const [detalle, setDetalle] = useState<RetornoDetalle | null>(null)
  const [counts, setCounts] = useState<Record<number, string>>({})
  const [liqInfo, setLiqInfo] = useState<{
    efectivo_esperado: string
    transferencias_esperadas: string
    total_esperado: string
  } | null>(null)
  const [efectivoEntregado, setEfectivoEntregado] = useState("0.00")
  const [transferenciasReportadas, setTransferenciasReportadas] = useState("0.00")
  const [obsLiquidacion, setObsLiquidacion] = useState("")

  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  const loadOverview = useCallback(async () => {
    const params = new URLSearchParams()
    if (vehFilter) params.set("vehiculo", vehFilter)
    if (desde) params.set("desde", desde)
    if (hasta) params.set("hasta", hasta)
    if (estadoFilter) params.set("estado", estadoFilter)
    const qs = params.toString()
    const data = await api<{ flota: FlotaItem[]; ultimos_movimientos: MovimientoCamion[] }>(
      `/api/distribucion/chequeos/${qs ? `?${qs}` : ""}`,
    )
    setFlota(data.flota)
    setMovimientos(data.ultimos_movimientos)
  }, [vehFilter, desde, hasta, estadoFilter])

  const loadDetalle = useCallback(async (vehId: string, dateStr: string) => {
    if (!vehId || !dateStr) {
      setDetalle(null)
      return
    }
    const data = await api<RetornoDetalle>(`/api/distribucion/retornos/?vehiculo=${vehId}&fecha=${dateStr}`)
    setDetalle(data)
    if (data.carga) {
      const initial: Record<number, string> = {}
      for (const l of data.carga.lineas) {
        const clamped = Math.max(0, Number(l.pendiente))
        initial[l.id] = l.regresado !== null ? String(Number(l.regresado)) : String(clamped)
      }
      setCounts(initial)
      try {
        const liq = await api<{
          efectivo_esperado: string
          transferencias_esperadas: string
          total_esperado: string
        }>(`/api/distribucion/cargas/${data.carga.id}/liquidar/`)
        setLiqInfo(liq)
        setEfectivoEntregado(liq.efectivo_esperado)
        setTransferenciasReportadas(liq.transferencias_esperadas)
      } catch {
        setLiqInfo(null)
      }
    }
  }, [])

  useEffect(() => {
    if (!allowed) return
    void loadOverview().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudieron cargar los movimientos de camiones."),
    )
  }, [allowed, loadOverview])

  useEffect(() => {
    if (!allowed || !selectedVeh || !selectedFecha) return
    void loadDetalle(selectedVeh, selectedFecha).catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el detalle de regreso."),
    )
  }, [allowed, selectedVeh, selectedFecha, loadDetalle])

  const { sortedItems: sortedDetalleLineas, sortConfig: detSort, requestSort: sortDet } = useSortableData(
    detalle?.carga?.lineas ?? [],
    {
      entregado: (l) => Number(l.despachado) + Number(l.vendido),
    },
  )

  const { sortedItems: sortedMovimientos, sortConfig: movSort, requestSort: sortMov } = useSortableData(
    movimientos,
    {
      estado: (m) => m.estado_operativo || "",
    },
  )

  if (!allowed) return <Navigate to="/" replace />

  async function onSubmitReturn(event: FormEvent) {
    event.preventDefault()
    if (!detalle?.carga) return
    setError("")
    setSuccess("")
    for (const l of detalle.carga.lineas ?? []) {
      const raw = counts[l.id] ?? ""
      const val = Number(raw)
      const maxFisico = Math.max(0, Number(l.pendiente))
      if (String(raw).trim() === "" || !Number.isFinite(val) || val < 0 || val > maxFisico) {
        setError(`Verifica la cantidad devuelta para "${l.producto_nombre}" (debe estar entre 0 y ${maxFisico}).`)
        return
      }
    }
    if (efectivoEntregado.trim() === "" || !Number.isFinite(Number(efectivoEntregado)) || Number(efectivoEntregado) < 0) {
      setError("Ingresa el efectivo entregado (0 o mayor).")
      return
    }
    if (
      transferenciasReportadas.trim() === "" ||
      !Number.isFinite(Number(transferenciasReportadas)) ||
      Number(transferenciasReportadas) < 0
    ) {
      setError("Ingresa el monto de transferencias reportadas (0 o mayor).")
      return
    }
    setSaving(true)
    try {
      const lineas = (detalle.carga?.lineas ?? []).map((l) => ({
        linea_id: l.id,
        regresado: counts[l.id] ?? "0",
      }))
      await api(`/api/distribucion/cargas/${detalle.carga.id}/liquidar/`, {
        method: "POST",
        body: JSON.stringify({
          lineas,
          efectivo_entregado: efectivoEntregado,
          transferencias_reportadas: transferenciasReportadas,
          observaciones: obsLiquidacion,
        }),
      })
      setSuccess(
        `Liquidación física y monetaria registrada para ${detalle.carga.vehiculo_nombre}. Enviada a Gerencia para autorizar el cierre y liberar el camión.`,
      )
      setSelectedVeh("")
      setSelectedFecha("")
      setDetalle(null)
      await loadOverview()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el regreso.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Control de regreso a bodega</p>
          <h1>Regreso de camiones y chequeo de descarga</h1>
          <p className="lede">
            Aquí ves de inmediato todos los camiones y sus últimos movimientos. Usa los filtros solo cuando quieras buscar una fecha o camión específico.
          </p>
        </div>
      </header>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {/* Estado de todos los camiones */}
      <section className="kpi-strip">
        {flota.map((v) => (
          <div key={v.id} className={v.disponible ? "kpi-box" : "kpi-box kpi-gold"}>
            <p className="kpi-label">{v.nombre}</p>
            <div style={{ margin: "0.3rem 0" }}>
              <span className={v.disponible ? "badge-pill badge-ok" : "badge-pill badge-warn"}>
                {v.estado_flota_label}
              </span>
            </div>
            <p className="perm-help">
              Ruta: {v.ruta_predeterminada_label} · {v.vendedor_nombre}
            </p>
          </div>
        ))}
      </section>

      {/* Modal bloqueante de chequeo de regreso cuando se selecciona una carga */}
      {detalle?.carga ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 820 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Chequeo físico de descarga en bodega</p>
                <h2>
                  {detalle.carga.vehiculo_nombre} · {fmtDate(detalle.carga.fecha)}
                </h2>
              </div>
              <button
                type="button"
                className="button button-quiet"
                onClick={() => {
                  setSelectedVeh("")
                  setSelectedFecha("")
                  setDetalle(null)
                }}
              >
                Cerrar
              </button>
            </div>
            <div className="modal-body-blocking">
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                {detalle.retorno
                  ? "Este camión ya completó su descarga y quedó Disponible."
                  : "Confirma cuánto sobrante regresó en buen estado a bodega. La diferencia se registra automáticamente como salida por dañado."}
              </p>

              {detalle.carga.regreso_declarado_en ? (
                <div
                  className="success-banner"
                  style={{ marginBottom: "0.75rem", background: "var(--alert-warning-bg)", borderColor: "var(--alert-warning-border)", color: "var(--alert-warning-text)" }}
                >
                  <strong>Regreso declarado por el vendedor:</strong>{" "}
                  {new Date(detalle.carga.regreso_declarado_en).toLocaleString("es-HN", {
                    dateStyle: "short",
                    timeStyle: "short",
                  })}
                  {detalle.carga.declaracion_regreso?.observaciones
                    ? ` · Observaciones: ${detalle.carga.declaracion_regreso.observaciones}`
                    : ""}
                </div>
              ) : null}

              <form onSubmit={onSubmitReturn} noValidate className="stack">
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>#</th>
                        <SortableTh label="Producto" sortKey="producto_nombre" sortConfig={detSort} onSort={sortDet} />
                        <SortableTh label="Lote" sortKey="lote" sortConfig={detSort} onSort={sortDet} />
                        <SortableTh label="Cargado" sortKey="cantidad" sortConfig={detSort} onSort={sortDet} align="right" />
                        <SortableTh label="Entregado / Vendido" sortKey="entregado" sortConfig={detSort} onSort={sortDet} align="right" />
                        <SortableTh label="Sobrante esperado" sortKey="pendiente" sortConfig={detSort} onSort={sortDet} align="right" />
                        <SortableTh label="Regresó bien a bodega" sortKey="regresado" sortConfig={detSort} onSort={sortDet} align="right" />
                        <SortableTh label="Dañado / Merma" sortKey="danado" sortConfig={detSort} onSort={sortDet} align="right" />
                      </tr>
                    </thead>
                    <tbody>
                      {sortedDetalleLineas.map((l, idx) => {
                        const entregado = Number(l.despachado) + Number(l.vendido)
                        const pendNum = Number(l.pendiente)
                        const maxFisico = Math.max(0, pendNum)
                        const danadoLive =
                          detalle.retorno || !canOperate
                            ? Number(l.danado ?? 0)
                            : Math.max(0, maxFisico - Number(counts[l.id] ?? 0))
                        return (
                          <tr key={l.id}>
                            <td className="muted">{idx + 1}</td>
                            <td>
                              <strong>{l.producto_nombre}</strong>
                            </td>
                            <td>{l.lote || "—"}</td>
                            <td className="num">{fmtQty(l.cantidad ?? l.cargado ?? 0, l.unidad)}</td>
                            <td className="num">{fmtQty(entregado, l.unidad)}</td>
                            <td className="num">
                              {pendNum < 0 ? (
                                <div>
                                  <strong style={{ color: "#b91c1c" }}>0 {l.unidad === "libra" ? "LB" : "UN"}</strong>
                                  <div className="perm-help" style={{ color: "#b91c1c" }}>
                                    Desfase offline ({fmtQty(Math.abs(pendNum), l.unidad)} de más)
                                  </div>
                                </div>
                              ) : (
                                <strong>{fmtQty(pendNum, l.unidad)}</strong>
                              )}
                            </td>
                            <td className="num">
                              {detalle.retorno || !canOperate ? (
                                <strong>{fmtQty(l.regresado ?? 0, l.unidad)}</strong>
                              ) : (
                                <SmartNumberInput
                                  decimals={3}
                                  min={0}
                                  max={maxFisico}
                                  style={{ width: "110px", textAlign: "right" }}
                                  value={counts[l.id] ?? "0"}
                                  onChange={(val) => setCounts({ ...counts, [l.id]: val })}
                                  required
                                />
                              )}
                            </td>
                            <td className="num">
                              <strong style={{ color: danadoLive > 0 ? "#b91c1c" : "var(--muted)" }}>
                                {fmtQty(danadoLive, l.unidad)}
                              </strong>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                {!detalle.retorno && canOperate ? (
                  <>
                    <div
                      style={{
                        padding: "0.85rem 1rem",
                        background: "var(--bg-card-subtle)",
                        borderRadius: 8,
                        border: "1px solid var(--line)",
                      }}
                    >
                      <p style={{ fontWeight: 700, marginBottom: "0.45rem" }}>
                        Conciliación monetaria de ruta (requerida para autorización de Gerencia)
                      </p>
                      {liqInfo ? (
                        <p className="perm-help" style={{ marginBottom: "0.6rem" }}>
                          Efectivo esperado: <strong>L {Number(liqInfo.efectivo_esperado).toLocaleString("es-HN", { minimumFractionDigits: 2 })}</strong> ·
                          Transferencias esperadas: <strong>L {Number(liqInfo.transferencias_esperadas).toLocaleString("es-HN", { minimumFractionDigits: 2 })}</strong>
                        </p>
                      ) : null}
                      <div className="filter-grid">
                        <label>
                          Efectivo entregado (L) *
                          <SmartNumberInput
                            decimals={2}
                            min={0}
                            value={efectivoEntregado}
                            onChange={setEfectivoEntregado}
                            required
                          />
                        </label>
                        <label>
                          Transferencias reportadas (L) *
                          <SmartNumberInput
                            decimals={2}
                            min={0}
                            value={transferenciasReportadas}
                            onChange={setTransferenciasReportadas}
                            required
                          />
                        </label>
                        <label>
                          Observaciones de liquidación
                          <input
                            value={obsLiquidacion}
                            onChange={(e) => setObsLiquidacion(e.target.value)}
                            placeholder="Ej. Sin diferencias o motivo de faltante"
                          />
                        </label>
                      </div>
                    </div>
                    <div className="actions" style={{ justifyContent: "flex-end" }}>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => {
                          setSelectedVeh("")
                          setSelectedFecha("")
                          setDetalle(null)
                        }}
                      >
                        Cancelar
                      </button>
                      <button type="submit" className="button" disabled={saving}>
                        {saving ? "Enviando…" : "Enviar liquidación a Gerencia"}
                      </button>
                    </div>
                  </>
                ) : null}
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Filtros opcionales */}
      <TableFullscreenContainer title="Rutas y Regreso · Movimientos de camiones">
        <div className="stack">
          <section className="panel">
            <div className="filter-grid">
          <label>
            Filtrar por camión
            <select value={vehFilter} onChange={(e) => setVehFilter(e.target.value)}>
              <option value="">Todos los camiones</option>
              {flota.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Estado
            <select value={estadoFilter} onChange={(e) => setEstadoFilter(e.target.value)}>
              <option value="">Todos los estados</option>
              <option value="pendiente_salida">Pendiente chequeo salida</option>
              <option value="pendiente_regreso">Pendiente chequeo regreso</option>
              <option value="pendiente_confirmacion_regreso">Cierre automático · Pendiente confirmación</option>
              <option value="completado">Descargado y cerrado</option>
            </select>
          </label>
          <label>
            Desde fecha
            <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} />
          </label>
          <label>
            Hasta fecha
            <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} />
          </label>
        </div>
      </section>

      {/* Tabla de todos los últimos movimientos de camiones */}
      <section className="panel">
        <h2>Últimos movimientos de todos los camiones ({movimientos.length})</h2>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <SortableTh label="Fecha" sortKey="fecha" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Camión" sortKey="vehiculo_nombre" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Ruta" sortKey="ruta_label" sortConfig={movSort} onSort={sortMov} />
                <SortableTh label="Vendedor" sortKey="vendedor_nombre" sortConfig={movSort} onSort={sortMov} />
                <th>Productos</th>
                <th>Producto dañado / Merma</th>
                <SortableTh label="Estado" sortKey="estado" sortConfig={movSort} onSort={sortMov} />
                <th>Acción</th>
              </tr>
            </thead>
            <tbody>
              {sortedMovimientos.length === 0 ? (
                <tr>
                  <td colSpan={9}>No hay movimientos de camiones registrados con estos filtros.</td>
                </tr>
              ) : (
                sortedMovimientos.map((m, idx) => (
                  <tr key={m.id}>
                    <td className="muted">{idx + 1}</td>
                    <td>{fmtDate(m.fecha)}</td>
                    <td>
                      <strong>{m.vehiculo_nombre}</strong>
                    </td>
                    <td>{m.ruta_label}</td>
                    <td>{m.vendedor_nombre}</td>
                    <td>
                      {(m.lineas ?? []).map((l) => (
                        <div key={l.id} className="perm-help">
                          {l.producto_nombre}: {fmtQty(l.cargado, l.unidad)} (sobrante {fmtQty(l.sobrante, l.unidad)})
                        </div>
                      ))}
                    </td>
                    <td>
                      {(m.productos_danados ?? []).length === 0 ? (
                        <span className="muted">Sin merma</span>
                      ) : (
                        (m.productos_danados ?? []).map((d, i) => (
                          <div key={`${m.id}-dan-${i}`} style={{ color: "#b91c1c", fontSize: "0.85rem", fontWeight: 600 }}>
                            {d.producto}: {fmtQty(d.cantidad, d.unidad)}
                          </div>
                        ))
                      )}
                    </td>
                    <td>
                      <span
                        className={
                          m.tiene_retorno
                            ? "badge-pill badge-ok"
                            : m.estado_operativo === "pendiente_regreso" || m.estado_operativo === "pendiente_confirmacion_regreso"
                              ? "badge-pill badge-info"
                              : "badge-pill badge-warn"
                        }
                      >
                        {m.estado_label}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className={m.tiene_retorno ? "button button-quiet" : "button"}
                        onClick={() => {
                          setSelectedVeh(String(m.vehiculo_id))
                          setSelectedFecha(m.fecha)
                        }}
                      >
                        {m.tiene_retorno
                          ? "Ver detalle"
                          : m.estado_operativo === "pendiente_confirmacion_regreso"
                            ? "Confirmar regreso y revisar"
                            : "Chequear regreso"}
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
        </div>
      </TableFullscreenContainer>
    </div>
  )
}
