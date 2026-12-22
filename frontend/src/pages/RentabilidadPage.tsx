import { useCallback, useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import {
  ApiError,
  crearGastoDirectoRuta,
  eliminarGastoDirectoRuta,
  fetchRentabilidadResumen,
} from "../api.ts"
import type {
  RentabilidadFiltrosParams,
  RentabilidadResumenResponse,
} from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"
import { getLocalDateISO, getLocalMonthISO } from "../date.ts"
import { downloadExcel } from "../export.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"

const moneyFmt = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function formatMoney(val: string | number | null | undefined): string {
  const num = Number(val ?? 0)
  return Number.isFinite(num) ? moneyFmt.format(num) : "L 0.00"
}

function formatQty(val: string | number | null | undefined): string {
  const num = Number(val ?? 0)
  if (!Number.isFinite(num)) return "0"
  return num.toLocaleString("es-HN", { minimumFractionDigits: 0, maximumFractionDigits: 3 })
}

type TabKey = "producto" | "cliente" | "ruta" | "pdv" | "mermas"

const TIPOS_GASTO_RUTA = [
  { value: "combustible", label: "Combustible" },
  { value: "viaticos", label: "Viáticos" },
  { value: "peaje", label: "Peaje" },
  { value: "hielo", label: "Hielo" },
  { value: "reparacion_menor", label: "Reparación menor" },
  { value: "otro", label: "Otro" },
]

export function RentabilidadPage() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code ?? ""
  const isAdminGerenciaContador = Boolean(
    user?.is_admin || roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador",
  )
  const allowed =
    isAdminGerenciaContador || can("reportes.finanzas") || can("contabilidad.libros")

  const today = new Date()
  const defaultMes = getLocalMonthISO(today)

  const [tab, setTab] = useState<TabKey>("producto")
  const [mes, setMes] = useState(defaultMes)
  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [zona, setZona] = useState("")
  const [bodega, setBodega] = useState("")
  const [vendedor, setVendedor] = useState("")

  const [data, setData] = useState<RentabilidadResumenResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [feedback, setFeedback] = useState("")
  const [busqueda, setBusqueda] = useState("")

  // Modal nuevo gasto directo de ruta
  const [gastoModalOpen, setGastoModalOpen] = useState(false)
  const [gastoFecha, setGastoFecha] = useState(() => getLocalDateISO(today))
  const [gastoTipo, setGastoTipo] = useState("combustible")
  const [gastoMonto, setGastoMonto] = useState("")
  const [gastoVehiculo, setGastoVehiculo] = useState("")
  const [gastoCarga, setGastoCarga] = useState("")
  const [gastoRutaCodigo, setGastoRutaCodigo] = useState("")
  const [gastoRef, setGastoRef] = useState("")
  const [gastoObs, setGastoObs] = useState("")
  const [savingGasto, setSavingGasto] = useState(false)

  const cargar = useCallback(async () => {
    if (!allowed) return
    setLoading(true)
    setError("")
    try {
      const params: RentabilidadFiltrosParams = {}
      if (desde || hasta) {
        if (desde) params.desde = desde
        if (hasta) params.hasta = hasta
      } else if (mes) {
        params.mes = mes
      }
      if (zona) params.zona = zona
      if (bodega) params.bodega = bodega
      if (vendedor) params.vendedor = vendedor
      const res = await fetchRentabilidadResumen(params)
      setData(res)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el análisis de rentabilidad.")
    } finally {
      setLoading(false)
    }
  }, [allowed, mes, desde, hasta, zona, bodega, vendedor])

  useEffect(() => {
    cargar()
  }, [cargar])

  if (!allowed) return <Navigate to="/" replace />

  const limpiarFiltros = () => {
    setMes(defaultMes)
    setDesde("")
    setHasta("")
    setZona("")
    setBodega("")
    setVendedor("")
    setBusqueda("")
  }

  const handleCrearGasto = async (e: FormEvent) => {
    e.preventDefault()
    setError("")
    setFeedback("")
    const montoNum = Number(gastoMonto)
    if (!Number.isFinite(montoNum) || montoNum <= 0) {
      setError("Ingresa un monto válido mayor que cero.")
      return
    }
    if (!gastoVehiculo && !gastoCarga && !gastoRutaCodigo) {
      setError("Selecciona al menos un vehículo, una carga o una ruta.")
      return
    }
    setSavingGasto(true)
    try {
      await crearGastoDirectoRuta({
        fecha: gastoFecha,
        tipo: gastoTipo,
        monto: montoNum.toFixed(2),
        vehiculo: gastoVehiculo ? Number(gastoVehiculo) : null,
        carga: gastoCarga ? Number(gastoCarga) : null,
        ruta_codigo: gastoRutaCodigo || undefined,
        comprobante_ref: gastoRef.trim(),
        observaciones: gastoObs.trim(),
      })
      setGastoModalOpen(false)
      setGastoMonto("")
      setGastoRef("")
      setGastoObs("")
      setFeedback("Gasto directo de ruta registrado y descontado del margen operativo.")
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo registrar el gasto de ruta.")
    } finally {
      setSavingGasto(false)
    }
  }

  const handleEliminarGasto = async (id: number) => {
    setError("")
    setFeedback("")
    try {
      await eliminarGastoDirectoRuta(id)
      setFeedback("Gasto de ruta eliminado.")
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo eliminar el gasto.")
    }
  }

  const qLower = busqueda.trim().toLowerCase()
  const productosFiltrados = useMemo(
    () =>
      (data?.por_producto ?? []).filter(
        (r) =>
          !qLower ||
          r.nombre.toLowerCase().includes(qLower) ||
          r.codigo.toLowerCase().includes(qLower) ||
          r.categoria.toLowerCase().includes(qLower),
      ),
    [data, qLower],
  )
  const clientesFiltrados = useMemo(
    () =>
      (data?.por_cliente ?? []).filter(
        (r) =>
          !qLower ||
          r.nombre.toLowerCase().includes(qLower) ||
          r.codigo.toLowerCase().includes(qLower) ||
          r.zona.toLowerCase().includes(qLower),
      ),
    [data, qLower],
  )
  const rutasFiltradas = useMemo(
    () =>
      (data?.por_ruta ?? []).filter(
        (r) =>
          !qLower ||
          r.ruta_nombre.toLowerCase().includes(qLower) ||
          r.vendedor_nombre.toLowerCase().includes(qLower),
      ),
    [data, qLower],
  )
  const pdvFiltrados = useMemo(
    () =>
      (data?.por_punto_venta ?? []).filter(
        (r) => !qLower || r.nombre.toLowerCase().includes(qLower) || r.codigo.toLowerCase().includes(qLower),
      ),
    [data, qLower],
  )

  const handleExportarExcel = async () => {
    if (!data) return
    const k = data.kpis
    const periodo = `${data.filtros_aplicados.desde} al ${data.filtros_aplicados.hasta}`
    await downloadExcel(
      `rentabilidad-${data.filtros_aplicados.desde}-${data.filtros_aplicados.hasta}.xlsx`,
      [
        {
          nombre: "Resumen KPI",
          columnasMonto: [1],
          filas: [
            ["Indicador", "Valor"],
            ["Período", periodo],
            ["Facturas vigentes", k.facturas_count],
            ["Ventas Netas (L.)", Number(k.ventas_netas)],
            ["Costo de Ventas (L.)", Number(k.costo_ventas)],
            ["Descuentos Cedidos (L.)", Number(k.descuentos_cedidos)],
            ["Descuentos Precio Especial (L.)", Number(k.descuentos_precio_especial)],
            ["Margen Bruto Real (L.)", Number(k.margen_bruto)],
            ["Margen Bruto (%)", `${k.margen_bruto_porcentaje}%`],
            ["Gastos Directos de Ruta (L.)", Number(k.gastos_directos_ruta)],
            ["Margen Operativo (L.)", Number(k.margen_operativo)],
            ["Margen Operativo (%)", `${k.margen_operativo_porcentaje}%`],
            ["Costo Total de Mermas (L.)", Number(k.costo_mermas)],
            ["% Utilidad Perdida por Merma", `${k.porcentaje_utilidad_perdida_merma}%`],
            ["Utilidad Bruta Post-Mermas (L.)", Number(k.utilidad_bruta_post_mermas)],
          ],
        },
        {
          nombre: "Por Producto",
          columnasMonto: [4, 5, 6, 7],
          filas: [
            ["Código", "Producto", "Categoría", "Cantidad", "Ventas Netas", "Costo Ventas", "Desc. Cedidos", "Margen Bruto L.", "Margen %"],
            ...data.por_producto.map((r) => [
              r.codigo,
              r.nombre,
              r.categoria,
              Number(r.unidades_vendidas),
              Number(r.ventas_netas),
              Number(r.costo_ventas),
              Number(r.descuentos_cedidos),
              Number(r.margen_bruto),
              `${r.margen_porcentaje}%`,
            ]),
          ],
        },
        {
          nombre: "Por Cliente",
          columnasMonto: [4, 5, 6, 7, 8, 9],
          filas: [
            ["Código", "Cliente", "Zona", "Ruta", "Venta Lista", "Desc. Especial", "Desc. Manual", "Ventas Netas", "Costo Ventas", "Margen Bruto L.", "Margen %"],
            ...data.por_cliente.map((r) => [
              r.codigo,
              r.nombre,
              r.zona,
              r.ruta,
              Number(r.venta_lista),
              Number(r.descuento_precio_especial),
              Number(r.descuento_manual),
              Number(r.ventas_netas),
              Number(r.costo_ventas),
              Number(r.margen_bruto),
              `${r.margen_porcentaje}%`,
            ]),
          ],
        },
        {
          nombre: "Por Ruta",
          columnasMonto: [3, 4, 5, 7, 8],
          filas: [
            ["Ruta", "Vendedor", "Facturas", "Ventas Netas", "Costo Ventas", "Margen Bruto L.", "Margen Bruto %", "Gastos Directos", "Margen Operativo L.", "Margen Op. %"],
            ...data.por_ruta.map((r) => [
              r.ruta_nombre,
              r.vendedor_nombre,
              r.facturas_count,
              Number(r.ventas_netas),
              Number(r.costo_ventas),
              Number(r.margen_bruto),
              `${r.margen_bruto_porcentaje}%`,
              Number(r.gastos_directos),
              Number(r.margen_operativo),
              `${r.margen_operativo_porcentaje}%`,
            ]),
          ],
        },
        {
          nombre: "Gastos de Ruta",
          columnasMonto: [4],
          filas: [
            ["Fecha", "Tipo", "Ruta", "Vehículo", "Monto", "Vendedor", "Comprobante", "Observaciones"],
            ...data.gastos_directos_detalle.map((g) => [
              g.fecha,
              g.tipo_label,
              g.ruta_codigo,
              g.vehiculo_nombre,
              Number(g.monto),
              g.vendedor_nombre,
              g.comprobante_ref,
              g.observaciones,
            ]),
          ],
        },
        {
          nombre: "Por Punto de Venta",
          columnasMonto: [3, 4, 5, 6],
          filas: [
            ["Punto de Venta", "Turnos Caja", "Facturas", "Ventas Netas", "Costo Ventas", "Descuentos", "Margen Bruto L.", "Margen %"],
            ...data.por_punto_venta.map((r) => [
              r.nombre,
              r.turnos_caja_count,
              r.facturas_count,
              Number(r.ventas_netas),
              Number(r.costo_ventas),
              Number(r.descuentos_cedidos),
              Number(r.margen_bruto),
              `${r.margen_porcentaje}%`,
            ]),
          ],
        },
        {
          nombre: "Impacto de Mermas",
          columnasMonto: [3, 4],
          filas: [
            ["Producto", "Unidad", "Cantidad Merma", "Costo Merma", "Margen Producto", "% Utilidad Prod. Perdida", "% Utilidad Total Perdida"],
            ...data.impacto_mermas.por_producto.map((r) => [
              r.nombre,
              r.unidad,
              Number(r.cantidad_merma),
              Number(r.costo_merma),
              Number(r.margen_bruto_producto),
              `${r.pct_utilidad_producto_perdida}%`,
              `${r.pct_utilidad_total_perdida}%`,
            ]),
          ],
        },
      ],
      {
        titulo: "Rentabilidad Real, Costos de Ruta e Impacto de Mermas",
        subtitulo: `Período ${periodo}`,
      },
    )
  }

  const kpis = data?.kpis
  const mermasResumen = data?.impacto_mermas.resumen

  const maxMargenProd = Math.max(
    1,
    ...(productosFiltrados.slice(0, 8).map((r) => Math.abs(Number(r.ventas_netas)))),
  )
  const maxMargenCli = Math.max(
    1,
    ...(clientesFiltrados.slice(0, 8).map((r) => Math.abs(Number(r.margen_bruto)))),
  )
  const maxRutaVal = Math.max(
    1,
    ...(rutasFiltradas.map((r) => Math.max(Math.abs(Number(r.margen_bruto)), Math.abs(Number(r.gastos_directos))))),
  )
  const maxPdvVal = Math.max(
    1,
    ...(pdvFiltrados.map((r) => Math.abs(Number(r.ventas_netas)))),
  )
  const maxMermaProd = Math.max(
    1,
    ...((data?.impacto_mermas.por_producto ?? []).slice(0, 8).map((r) => Number(r.costo_merma))),
  )

  return (
    <div className="page report-page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Panel de Gerencia · Módulo 18</p>
          <h1>Rentabilidad y Costos de Operación</h1>
          <p className="lede">
            Margen bruto real, rentabilidad neta por cliente, gastos directos de ruta e impacto de mermas sobre la utilidad.
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <button
            type="button"
            className="button button-quiet"
            onClick={() => setGastoModalOpen(true)}
          >
            + Gasto Directo de Ruta
          </button>
          <button
            type="button"
            className="button"
            onClick={handleExportarExcel}
            disabled={!data || loading}
          >
            Exportar Excel
          </button>
        </div>
      </header>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {feedback ? (
        <p className="ok" role="status">
          {feedback}
        </p>
      ) : null}

      {/* Filtros */}
      <section className="panel" style={{ marginBottom: "1rem", padding: "0.85rem 1rem" }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: "0.65rem",
            alignItems: "end",
          }}
        >
          <label>
            Mes
            <input
              type="month"
              value={mes}
              onChange={(e) => {
                setMes(e.target.value)
                setDesde("")
                setHasta("")
              }}
            />
          </label>
          <label>
            Desde
            <input
              type="date"
              value={desde || data?.filtros_aplicados.desde || ""}
              onChange={(e) => setDesde(e.target.value)}
            />
          </label>
          <label>
            Hasta
            <input
              type="date"
              value={hasta || data?.filtros_aplicados.hasta || ""}
              onChange={(e) => setHasta(e.target.value)}
            />
          </label>
          <label>
            Zona
            <select value={zona} onChange={(e) => setZona(e.target.value)}>
              <option value="">Todas las zonas</option>
              {(data?.catalogos.zonas ?? []).map((z) => (
                <option key={z.codigo} value={z.codigo}>
                  {z.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Bodega
            <select value={bodega} onChange={(e) => setBodega(e.target.value)}>
              <option value="">Todas las bodegas</option>
              {(data?.catalogos.bodegas ?? []).map((b) => (
                <option key={b.id} value={String(b.id)}>
                  {b.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Vendedor
            <select value={vendedor} onChange={(e) => setVendedor(e.target.value)}>
              <option value="">Todos los vendedores</option>
              {(data?.catalogos.vendedores ?? []).map((v) => (
                <option key={v.id} value={String(v.id)}>
                  {v.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Buscar en tabla
            <input
              type="search"
              placeholder="Producto, cliente, ruta…"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
            />
          </label>
          <button type="button" className="button button-quiet" onClick={limpiarFiltros}>
            Limpiar filtros
          </button>
        </div>
      </section>

      {/* Tarjetas KPI */}
      {kpis ? (
        <section
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
            gap: "0.75rem",
            marginBottom: "1rem",
          }}
        >
          <article className="panel" style={{ padding: "0.9rem 1rem" }}>
            <p className="eyebrow">Ventas Netas ({kpis.facturas_count} fac.)</p>
            <strong style={{ fontSize: "1.3rem", color: "#10284a" }}>{formatMoney(kpis.ventas_netas)}</strong>
            <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.82rem" }}>
              Desc. cedidos: {formatMoney(kpis.descuentos_cedidos)}
            </p>
          </article>

          <article className="panel" style={{ padding: "0.9rem 1rem" }}>
            <p className="eyebrow">Costo de Ventas</p>
            <strong style={{ fontSize: "1.3rem", color: "#334155" }}>{formatMoney(kpis.costo_ventas)}</strong>
            <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.82rem" }}>
              Desc. especiales: {formatMoney(kpis.descuentos_precio_especial)}
            </p>
          </article>

          <article className="panel" style={{ padding: "0.9rem 1rem" }}>
            <p className="eyebrow">Margen Bruto Real</p>
            <strong
              style={{
                fontSize: "1.3rem",
                color: Number(kpis.margen_bruto) >= 0 ? "#15803d" : "#b91c1c",
              }}
            >
              {formatMoney(kpis.margen_bruto)}
            </strong>
            <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.82rem" }}>
              Margen: {kpis.margen_bruto_porcentaje}%
            </p>
          </article>

          <article className="panel" style={{ padding: "0.9rem 1rem" }}>
            <p className="eyebrow">Gastos Directos de Ruta</p>
            <strong style={{ fontSize: "1.3rem", color: "#b45309" }}>{formatMoney(kpis.gastos_directos_ruta)}</strong>
            <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.82rem" }}>
              {data?.gastos_directos_detalle.length ?? 0} registro(s) en período
            </p>
          </article>

          <article className="panel" style={{ padding: "0.9rem 1rem" }}>
            <p className="eyebrow">Margen Operativo</p>
            <strong
              style={{
                fontSize: "1.3rem",
                color: Number(kpis.margen_operativo) >= 0 ? "#0f766e" : "#b91c1c",
              }}
            >
              {formatMoney(kpis.margen_operativo)}
            </strong>
            <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.82rem" }}>
              Operativo: {kpis.margen_operativo_porcentaje}%
            </p>
          </article>

          <article
            className="panel"
            style={{
              padding: "0.9rem 1rem",
              borderColor: Number(kpis.costo_mermas) > 0 ? "#fca5a5" : undefined,
            }}
          >
            <p className="eyebrow">Impacto por Mermas</p>
            <strong style={{ fontSize: "1.3rem", color: "#b91c1c" }}>{formatMoney(kpis.costo_mermas)}</strong>
            <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.82rem" }}>
              {kpis.porcentaje_utilidad_perdida_merma}% de utilidad bruta perdida
            </p>
          </article>
        </section>
      ) : null}

      {/* Pestañas */}
      <nav className="account-tabs" aria-label="Dimensiones de rentabilidad">
        <button type="button" className={tab === "producto" ? "active" : ""} onClick={() => setTab("producto")}>
          Por Producto
        </button>
        <button type="button" className={tab === "cliente" ? "active" : ""} onClick={() => setTab("cliente")}>
          Por Cliente
        </button>
        <button type="button" className={tab === "ruta" ? "active" : ""} onClick={() => setTab("ruta")}>
          Por Ruta
        </button>
        <button type="button" className={tab === "pdv" ? "active" : ""} onClick={() => setTab("pdv")}>
          Por Punto de Venta
        </button>
        <button type="button" className={tab === "mermas" ? "active" : ""} onClick={() => setTab("mermas")}>
          Impacto de Mermas
        </button>
      </nav>

      {loading && !data ? <p className="boot">Calculando rentabilidad…</p> : null}

      {/* TAB 1: POR PRODUCTO */}
      {tab === "producto" && data ? (
        <section style={{ display: "grid", gap: "1rem" }}>
          {productosFiltrados.length > 0 ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <h2 style={{ marginTop: 0, fontSize: "1.05rem" }}>Top Productos · Ventas Netas vs Margen Bruto</h2>
              <div style={{ display: "grid", gap: "0.55rem" }}>
                {productosFiltrados.slice(0, 8).map((r) => {
                  const wVenta = Math.max(2, (Number(r.ventas_netas) / maxMargenProd) * 100)
                  const wMargen = Math.max(0, (Math.max(0, Number(r.margen_bruto)) / maxMargenProd) * 100)
                  return (
                    <div key={r.producto_id} style={{ display: "grid", gap: "0.2rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong>{r.nombre}</strong>
                        <span>
                          Venta: {formatMoney(r.ventas_netas)} · Margen: <strong>{formatMoney(r.margen_bruto)}</strong> ({r.margen_porcentaje}%)
                        </span>
                      </div>
                      <div style={{ background: "#e2e8f0", borderRadius: "6px", height: "12px", overflow: "hidden", position: "relative" }}>
                        <div style={{ width: `${wVenta}%`, height: "100%", background: "#93c5fd", position: "absolute", left: 0, top: 0 }} />
                        <div style={{ width: `${wMargen}%`, height: "100%", background: "#16a34a", position: "absolute", left: 0, top: 0 }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ) : null}

          <div className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Producto</th>
                  <th>Categoría</th>
                  <th className="num">Unidades</th>
                  <th className="num">Ventas Netas</th>
                  <th className="num">Costo Ventas</th>
                  <th className="num">Desc. Cedidos</th>
                  <th className="num">Margen Bruto</th>
                  <th className="num">Margen %</th>
                </tr>
              </thead>
              <tbody>
                {productosFiltrados.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="muted">
                      No hay ventas registradas para los filtros seleccionados.
                    </td>
                  </tr>
                ) : (
                  productosFiltrados.map((r) => (
                    <tr key={r.producto_id}>
                      <td>
                        <strong>{r.nombre}</strong>
                        {r.codigo ? <div className="muted" style={{ fontSize: "0.78rem" }}>{r.codigo}</div> : null}
                      </td>
                      <td>{r.categoria}</td>
                      <td className="num">
                        {formatQty(r.unidades_vendidas)} {r.unidad}
                      </td>
                      <td className="num">{formatMoney(r.ventas_netas)}</td>
                      <td className="num">{formatMoney(r.costo_ventas)}</td>
                      <td className="num">{formatMoney(r.descuentos_cedidos)}</td>
                      <td className="num" style={{ fontWeight: 700, color: Number(r.margen_bruto) >= 0 ? "#15803d" : "#b91c1c" }}>
                        {formatMoney(r.margen_bruto)}
                      </td>
                      <td className="num">{r.margen_porcentaje}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* TAB 2: POR CLIENTE */}
      {tab === "cliente" && data ? (
        <section style={{ display: "grid", gap: "1rem" }}>
          {clientesFiltrados.length > 0 ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <h2 style={{ marginTop: 0, fontSize: "1.05rem" }}>Top Clientes por Rentabilidad Neta</h2>
              <div style={{ display: "grid", gap: "0.55rem" }}>
                {clientesFiltrados.slice(0, 8).map((r) => {
                  const wBar = Math.max(2, (Math.max(0, Number(r.margen_bruto)) / maxMargenCli) * 100)
                  return (
                    <div key={r.cliente_id} style={{ display: "grid", gap: "0.2rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem", gap: "0.5rem", flexWrap: "wrap" }}>
                        <span>
                          <strong>{r.nombre}</strong> <span className="muted">(Cat. {r.categoria_precio})</span>
                        </span>
                        <span>
                          Margen: <strong>{formatMoney(r.margen_bruto)}</strong> ({r.margen_porcentaje}%) · Desc. esp.: {formatMoney(r.descuento_precio_especial)}
                        </span>
                      </div>
                      <div style={{ background: "#e2e8f0", borderRadius: "6px", height: "10px", overflow: "hidden" }}>
                        <div style={{ width: `${wBar}%`, height: "100%", background: "#0284c7" }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ) : null}

          <div className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Cliente</th>
                  <th>Zona / Ruta</th>
                  <th className="num">Fac.</th>
                  <th className="num">Venta Lista</th>
                  <th className="num">Desc. Especial</th>
                  <th className="num">Desc. Manual</th>
                  <th className="num">Ventas Netas</th>
                  <th className="num">Costo</th>
                  <th className="num">Margen Neto</th>
                  <th className="num">%</th>
                </tr>
              </thead>
              <tbody>
                {clientesFiltrados.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="muted">
                      No hay ventas por cliente en este período.
                    </td>
                  </tr>
                ) : (
                  clientesFiltrados.map((r) => (
                    <tr key={r.cliente_id}>
                      <td>
                        <strong>{r.nombre}</strong>
                        <div className="muted" style={{ fontSize: "0.78rem" }}>
                          {r.codigo} · Cat. {r.categoria_precio}
                        </div>
                      </td>
                      <td>
                        {r.zona} / {r.ruta}
                      </td>
                      <td className="num">{r.facturas_count}</td>
                      <td className="num">{formatMoney(r.venta_lista)}</td>
                      <td className="num" style={{ color: "#b45309" }}>{formatMoney(r.descuento_precio_especial)}</td>
                      <td className="num">{formatMoney(r.descuento_manual)}</td>
                      <td className="num">{formatMoney(r.ventas_netas)}</td>
                      <td className="num">{formatMoney(r.costo_ventas)}</td>
                      <td className="num" style={{ fontWeight: 700, color: Number(r.margen_bruto) >= 0 ? "#15803d" : "#b91c1c" }}>
                        {formatMoney(r.margen_bruto)}
                      </td>
                      <td className="num">{r.margen_porcentaje}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* TAB 3: POR RUTA */}
      {tab === "ruta" && data ? (
        <section style={{ display: "grid", gap: "1rem" }}>
          {rutasFiltradas.length > 0 ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <h2 style={{ marginTop: 0, fontSize: "1.05rem" }}>Margen Bruto vs Gastos Directos por Ruta / Vendedor</h2>
              <div style={{ display: "grid", gap: "0.65rem" }}>
                {rutasFiltradas.map((r, idx) => {
                  const wBruto = Math.max(0, (Math.max(0, Number(r.margen_bruto)) / maxRutaVal) * 100)
                  const wGasto = Math.max(0, (Number(r.gastos_directos) / maxRutaVal) * 100)
                  return (
                    <div key={`${r.ruta_codigo}-${r.vendedor_id ?? idx}`} style={{ display: "grid", gap: "0.25rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong>
                          {r.ruta_nombre} · {r.vendedor_nombre}
                        </strong>
                        <span>
                          Bruto: {formatMoney(r.margen_bruto)} − Gastos: {formatMoney(r.gastos_directos)} ={" "}
                          <strong style={{ color: Number(r.margen_operativo) >= 0 ? "#0f766e" : "#b91c1c" }}>
                            {formatMoney(r.margen_operativo)}
                          </strong>
                        </span>
                      </div>
                      <div style={{ display: "grid", gap: "3px" }}>
                        <div style={{ background: "#e2e8f0", borderRadius: "4px", height: "8px", overflow: "hidden" }}>
                          <div style={{ width: `${wBruto}%`, height: "100%", background: "#16a34a" }} />
                        </div>
                        <div style={{ background: "#f1f5f9", borderRadius: "4px", height: "8px", overflow: "hidden" }}>
                          <div style={{ width: `${wGasto}%`, height: "100%", background: "#f59e0b" }} />
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ) : null}

          <div className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Ruta</th>
                  <th>Vendedor</th>
                  <th className="num">Fac.</th>
                  <th className="num">Ventas Netas</th>
                  <th className="num">Costo</th>
                  <th className="num">Margen Bruto</th>
                  <th className="num">Gastos Ruta</th>
                  <th className="num">Margen Operativo</th>
                  <th className="num">Op. %</th>
                </tr>
              </thead>
              <tbody>
                {rutasFiltradas.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="muted">
                      No hay actividad en rutas para este período.
                    </td>
                  </tr>
                ) : (
                  rutasFiltradas.map((r, idx) => (
                    <tr key={`${r.ruta_codigo}-${r.vendedor_id ?? idx}`}>
                      <td><strong>{r.ruta_nombre}</strong></td>
                      <td>{r.vendedor_nombre}</td>
                      <td className="num">{r.facturas_count}</td>
                      <td className="num">{formatMoney(r.ventas_netas)}</td>
                      <td className="num">{formatMoney(r.costo_ventas)}</td>
                      <td className="num">{formatMoney(r.margen_bruto)}</td>
                      <td className="num" style={{ color: "#b45309" }}>{formatMoney(r.gastos_directos)}</td>
                      <td className="num" style={{ fontWeight: 700, color: Number(r.margen_operativo) >= 0 ? "#0f766e" : "#b91c1c" }}>
                        {formatMoney(r.margen_operativo)}
                      </td>
                      <td className="num">{r.margen_operativo_porcentaje}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="panel table-wrap" style={{ padding: "1rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem", flexWrap: "wrap", gap: "0.5rem" }}>
              <h2 style={{ margin: 0, fontSize: "1.05rem" }}>
                Gastos Directos de Ruta ({data.gastos_directos_detalle.length})
              </h2>
              <button type="button" className="button button-quiet" onClick={() => setGastoModalOpen(true)}>
                + Registrar Gasto
              </button>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Tipo</th>
                  <th>Ruta / Vehículo</th>
                  <th>Vendedor</th>
                  <th>Comprobante</th>
                  <th className="num">Monto</th>
                  {isAdminGerenciaContador ? <th>Acción</th> : null}
                </tr>
              </thead>
              <tbody>
                {data.gastos_directos_detalle.length === 0 ? (
                  <tr>
                    <td colSpan={isAdminGerenciaContador ? 7 : 6} className="muted">
                      Sin gastos directos de ruta en el período.
                    </td>
                  </tr>
                ) : (
                  data.gastos_directos_detalle.map((g) => (
                    <tr key={g.id}>
                      <td>{g.fecha}</td>
                      <td>{g.tipo_label}</td>
                      <td>
                        {g.ruta_codigo || "Sin ruta"}
                        {g.vehiculo_nombre ? ` · ${g.vehiculo_nombre}` : ""}
                      </td>
                      <td>{g.vendedor_nombre}</td>
                      <td>{g.comprobante_ref || "—"}</td>
                      <td className="num">{formatMoney(g.monto)}</td>
                      {isAdminGerenciaContador ? (
                        <td>
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() => handleEliminarGasto(g.id)}
                          >
                            Eliminar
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

      {/* TAB 4: POR PUNTO DE VENTA */}
      {tab === "pdv" && data ? (
        <section style={{ display: "grid", gap: "1rem" }}>
          {pdvFiltrados.length > 0 ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <h2 style={{ marginTop: 0, fontSize: "1.05rem" }}>Rentabilidad por Punto de Venta / Caja</h2>
              <div style={{ display: "grid", gap: "0.55rem" }}>
                {pdvFiltrados.map((r) => {
                  const wV = Math.max(2, (Number(r.ventas_netas) / maxPdvVal) * 100)
                  const wM = Math.max(0, (Math.max(0, Number(r.margen_bruto)) / maxPdvVal) * 100)
                  return (
                    <div key={r.punto_id} style={{ display: "grid", gap: "0.2rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong>{r.nombre}</strong>
                        <span>
                          Ventas: {formatMoney(r.ventas_netas)} · Margen: <strong>{formatMoney(r.margen_bruto)}</strong> ({r.margen_porcentaje}%)
                        </span>
                      </div>
                      <div style={{ background: "#e2e8f0", borderRadius: "6px", height: "12px", overflow: "hidden", position: "relative" }}>
                        <div style={{ width: `${wV}%`, height: "100%", background: "#a5b4fc", position: "absolute", left: 0, top: 0 }} />
                        <div style={{ width: `${wM}%`, height: "100%", background: "#059669", position: "absolute", left: 0, top: 0 }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ) : null}

          <div className="panel table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Punto de Venta / Caja</th>
                  <th className="num">Turnos Caja</th>
                  <th className="num">Facturas</th>
                  <th className="num">Ventas Netas</th>
                  <th className="num">Costo Ventas</th>
                  <th className="num">Desc. Cedidos</th>
                  <th className="num">Margen Bruto</th>
                  <th className="num">Margen %</th>
                </tr>
              </thead>
              <tbody>
                {pdvFiltrados.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="muted">
                      No hay ventas por punto de venta en este período.
                    </td>
                  </tr>
                ) : (
                  pdvFiltrados.map((r) => (
                    <tr key={r.punto_id}>
                      <td>
                        <strong>{r.nombre}</strong>
                        <div className="muted" style={{ fontSize: "0.78rem" }}>{r.codigo}</div>
                      </td>
                      <td className="num">{r.turnos_caja_count}</td>
                      <td className="num">{r.facturas_count}</td>
                      <td className="num">{formatMoney(r.ventas_netas)}</td>
                      <td className="num">{formatMoney(r.costo_ventas)}</td>
                      <td className="num">{formatMoney(r.descuentos_cedidos)}</td>
                      <td className="num" style={{ fontWeight: 700, color: Number(r.margen_bruto) >= 0 ? "#15803d" : "#b91c1c" }}>
                        {formatMoney(r.margen_bruto)}
                      </td>
                      <td className="num">{r.margen_porcentaje}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* TAB 5: IMPACTO DE MERMAS */}
      {tab === "mermas" && data && mermasResumen ? (
        <section style={{ display: "grid", gap: "1rem" }}>
          <div className="panel" style={{ padding: "1rem" }}>
            <h2 style={{ marginTop: 0, fontSize: "1.05rem" }}>
              Reporte de Impacto por Mermas sobre la Utilidad Bruta
            </h2>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                gap: "0.75rem",
                marginBottom: "0.9rem",
              }}
            >
              <div>
                <p className="eyebrow">Utilidad Bruta Total</p>
                <strong style={{ fontSize: "1.15rem" }}>{formatMoney(mermasResumen.utilidad_bruta_total)}</strong>
              </div>
              <div>
                <p className="eyebrow">Pérdida por Mermas</p>
                <strong style={{ fontSize: "1.15rem", color: "#b91c1c" }}>
                  {formatMoney(mermasResumen.costo_total_mermas)}
                </strong>
              </div>
              <div>
                <p className="eyebrow">% de Ganancia Perdida</p>
                <strong style={{ fontSize: "1.15rem", color: "#b91c1c" }}>
                  {mermasResumen.porcentaje_utilidad_perdida}%
                </strong>
              </div>
              <div>
                <p className="eyebrow">Utilidad Post-Mermas</p>
                <strong style={{ fontSize: "1.15rem", color: "#15803d" }}>
                  {formatMoney(mermasResumen.utilidad_bruta_post_mermas)}
                </strong>
              </div>
            </div>
            <div style={{ background: "#dcfce7", borderRadius: "8px", height: "16px", overflow: "hidden", position: "relative" }}>
              <div
                style={{
                  width: `${Math.min(100, Math.max(0, Number(mermasResumen.porcentaje_utilidad_perdida)))}%`,
                  height: "100%",
                  background: "#dc2626",
                }}
                title={`Merma: ${mermasResumen.porcentaje_utilidad_perdida}% de la utilidad bruta`}
              />
            </div>
          </div>

          {data.impacto_mermas.por_producto.length > 0 ? (
            <div className="panel" style={{ padding: "1rem" }}>
              <h3 style={{ marginTop: 0, fontSize: "1rem" }}>Mermas por Producto (Costo y % de Utilidad)</h3>
              <div style={{ display: "grid", gap: "0.5rem" }}>
                {data.impacto_mermas.por_producto.slice(0, 8).map((r) => {
                  const w = Math.max(2, (Number(r.costo_merma) / maxMermaProd) * 100)
                  return (
                    <div key={r.producto_id} style={{ display: "grid", gap: "0.2rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.86rem", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong>{r.nombre}</strong>
                        <span>
                          {formatQty(r.cantidad_merma)} {r.unidad} · Costo: <strong>{formatMoney(r.costo_merma)}</strong> ({r.pct_utilidad_total_perdida}% de utilidad total)
                        </span>
                      </div>
                      <div style={{ background: "#fee2e2", borderRadius: "6px", height: "10px", overflow: "hidden" }}>
                        <div style={{ width: `${w}%`, height: "100%", background: "#dc2626" }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          ) : null}

          <div className="panel table-wrap">
            <h3 style={{ margin: "0.85rem 1rem 0.5rem", fontSize: "1rem" }}>Desglose por Bodega / Ubicación</h3>
            <table>
              <thead>
                <tr>
                  <th>Bodega / Ubicación</th>
                  <th className="num">Movimientos</th>
                  <th className="num">Cantidad Merma</th>
                  <th className="num">Costo Merma</th>
                  <th className="num">% de Merma</th>
                  <th className="num">% Utilidad Perdida</th>
                </tr>
              </thead>
              <tbody>
                {data.impacto_mermas.por_bodega.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="muted">
                      No se registraron mermas en este período.
                    </td>
                  </tr>
                ) : (
                  data.impacto_mermas.por_bodega.map((b) => (
                    <tr key={b.ubicacion_id}>
                      <td><strong>{b.ubicacion_nombre}</strong></td>
                      <td className="num">{b.movimientos_count}</td>
                      <td className="num">{formatQty(b.cantidad_merma)}</td>
                      <td className="num" style={{ color: "#b91c1c", fontWeight: 700 }}>{formatMoney(b.costo_merma)}</td>
                      <td className="num">{b.pct_del_total_merma}%</td>
                      <td className="num">{b.pct_utilidad_total_perdida}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="panel table-wrap">
            <h3 style={{ margin: "0.85rem 1rem 0.5rem", fontSize: "1rem" }}>Desglose por Producto</h3>
            <table>
              <thead>
                <tr>
                  <th>Producto</th>
                  <th className="num">Cant. Merma</th>
                  <th className="num">Costo Merma</th>
                  <th className="num">Margen Prod.</th>
                  <th className="num">% Util. Prod. Perdida</th>
                  <th className="num">% Util. Total Perdida</th>
                </tr>
              </thead>
              <tbody>
                {data.impacto_mermas.por_producto.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="muted">
                      No hay productos con merma en este período.
                    </td>
                  </tr>
                ) : (
                  data.impacto_mermas.por_producto.map((p) => (
                    <tr key={p.producto_id}>
                      <td>
                        <strong>{p.nombre}</strong>
                        {p.codigo ? <div className="muted" style={{ fontSize: "0.78rem" }}>{p.codigo}</div> : null}
                      </td>
                      <td className="num">
                        {formatQty(p.cantidad_merma)} {p.unidad}
                      </td>
                      <td className="num" style={{ color: "#b91c1c", fontWeight: 700 }}>{formatMoney(p.costo_merma)}</td>
                      <td className="num">{formatMoney(p.margen_bruto_producto)}</td>
                      <td className="num">{p.pct_utilidad_producto_perdida}%</td>
                      <td className="num">{p.pct_utilidad_total_perdida}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* Modal Nuevo Gasto Directo de Ruta */}
      <Modal
        open={gastoModalOpen}
        onClose={() => setGastoModalOpen(false)}
        title="Registrar Gasto Directo de Ruta"
      >
        <form onSubmit={handleCrearGasto} style={{ display: "grid", gap: "0.75rem" }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.65rem" }}>
            <label>
              Fecha
              <input type="date" value={gastoFecha} onChange={(e) => setGastoFecha(e.target.value)} required />
            </label>
            <label>
              Tipo de gasto
              <select value={gastoTipo} onChange={(e) => setGastoTipo(e.target.value)}>
                {TIPOS_GASTO_RUTA.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.65rem" }}>
            <label>
              Monto (L.)
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={gastoMonto}
                onChange={(e) => setGastoMonto(sanitizeMoneyInput(e.target.value))}
                onBlur={() => setGastoMonto((prev) => formatMoneyBlur(prev))}
                required
              />
            </label>
            <label>
              Comprobante / Ref.
              <input
                type="text"
                placeholder="Ej. FAC-9910"
                value={gastoRef}
                onChange={(e) => setGastoRef(e.target.value)}
              />
            </label>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.65rem" }}>
            <label>
              Vehículo
              <select value={gastoVehiculo} onChange={(e) => setGastoVehiculo(e.target.value)}>
                <option value="">Seleccionar vehículo…</option>
                {(data?.catalogos.vehiculos ?? []).map((v) => (
                  <option key={v.id} value={String(v.id)}>
                    {v.nombre}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Ruta
              <select value={gastoRutaCodigo} onChange={(e) => setGastoRutaCodigo(e.target.value)}>
                <option value="">Automática / Seleccionar…</option>
                {(data?.catalogos.rutas ?? []).map((r) => (
                  <option key={r.id} value={r.codigo}>
                    {r.nombre}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <label>
            Carga / Jornada (opcional)
            <select value={gastoCarga} onChange={(e) => setGastoCarga(e.target.value)}>
              <option value="">Sin carga específica</option>
              {(data?.catalogos.cargas_recientes ?? []).map((c) => (
                <option key={c.id} value={String(c.id)}>
                  Carga #{c.id} · {c.fecha} · {c.vehiculo_nombre}
                </option>
              ))}
            </select>
          </label>

          <label>
            Observaciones
            <textarea
              rows={2}
              value={gastoObs}
              onChange={(e) => setGastoObs(e.target.value)}
              placeholder="Detalle del gasto operativo…"
            />
          </label>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
            <button type="button" className="button button-quiet" onClick={() => setGastoModalOpen(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={savingGasto}>
              {savingGasto ? "Guardando…" : "Guardar gasto"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
