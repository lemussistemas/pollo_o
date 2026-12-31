import { useCallback, useEffect, useState } from "react"
import { Link, Navigate, useSearchParams } from "react-router-dom"

import { ApiError, api, downloadAuthorized } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { DENOMINACIONES, type DesgloseBilletes } from "../components/BillDenominationInputs.tsx"
import { nombreBanco } from "../constants/bancos.ts"
import { getLocalDateISO } from "../date.ts"
import { ExportBar } from "../components/ExportBar.tsx"
import { SortableTh, useSortableData } from "../components/SortableTable.tsx"
import { downloadExcel, downloadPdf, type Hoja } from "../export.ts"
import type { DesgloseMedios, IngresoPorCuenta } from "../types.ts"

type InventarioUbicacion = {
  ubicacion_id: number
  codigo: string
  nombre: string
  tipo_label: string
  inicio_dia: string
  inicio_valor?: string
  entradas_compras: string
  entradas_valor?: string
  ventas: string
  ventas_valor?: string
  mermas: string
  mermas_valor?: string
  traslados_ajustes: string
  traslados_ajustes_valor?: string
  cierre_dia: string
  cierre_valor?: string
}

type CajaResumenPunto = {
  punto_id: number
  punto_nombre: string
  turnos_count: number
  estado: string
  efectivo_inicial: string
  ventas_contado: string
  ventas_credito: string
  transferencias_recibidas: string
  cobros_cxc: string
  egresos: string
  efectivo_esperado: string
  efectivo_contado: string | null
  diferencia: string
  desglose_final: Partial<DesgloseBilletes>
  alertas_sencillo: { denominacion: string; etiqueta: string; cantidad_actual: number; cantidad_minima: number }[]
}

type RutaActividad = {
  carga_id: number
  vehiculo: string
  vendedor: string
  ruta: string
  estado: string
  cantidad_cargada: string
  tiene_retorno: boolean
  retornado_bueno: string
  danado: string
  liquidacion_estado: string
  diferencia_monetaria: string
  tiene_diferencia_fisica: boolean
}

type BitacoraItem = {
  timestamp: string
  hora: string
  modulo: string
  accion: string
  usuario: string
  ubicacion: string
  referencia: string
  detalle: string
  monto: string | null
}

type CierreDiaPayload = {
  fecha: string
  inventario: {
    tiene_fotografia_apertura: boolean
    capturada_en: string | null
    global: {
      inicio_dia: string
      inicio_valor?: string
      entradas_compras: string
      entradas_valor?: string
      ventas: string
      ventas_valor?: string
      mermas: string
      mermas_valor?: string
      traslados_ajustes: string
      traslados_ajustes_valor?: string
      cierre_dia: string
      cierre_valor?: string
      compras_count: number
      compras_monto: string
    }
    por_ubicacion: InventarioUbicacion[]
  }
  finanzas_cajas: {
    denominaciones: string[]
    ingresos_por_medio?: DesgloseMedios
    ingresos_por_cuenta_bancaria?: IngresoPorCuenta[]
    totales: {
      efectivo_inicial: string
      ventas_contado: string
      ventas_credito: string
      ventas_totales: string
      transferencias_recibidas: string
      cobros_cxc: string
      egresos: string
      efectivo_esperado: string
      efectivo_contado: string
      diferencia: string
    }
    por_punto: CajaResumenPunto[]
  }
  flota_rutas: {
    camiones_activos: number
    rutas_realizadas: number
    cargas_despachadas_total: string
    retornos_buen_estado: string
    retornos_danado: string
    diferencias_pendientes: number
    diferencias_aprobadas: number
    rutas: RutaActividad[]
  }
  auditoria_descuentos?: {
    totales: {
      facturas_count: number
      venta_precio_lista: string
      venta_real: string
      descuento_especial: string
      descuento_manual: string
      descuento_total: string
      margen_descuento_pct: string
      lineas_especial: number
      lineas_manual: number
    }
    por_vendedor: {
      vendedor_id: number
      vendedor: string
      facturas_count: number
      venta_precio_lista: string
      venta_real: string
      descuento_especial: string
      descuento_manual: string
      descuento_total: string
      margen_descuento_pct: string
      lineas_especial: number
      lineas_manual: number
    }[]
  }
  bitacora: BitacoraItem[]
  cierre_diario?: {
    id: number
    estado: string
    estado_label: string
    cierre_automatico: boolean
    requiere_revision: boolean
    motivo_revision: string
  } | null
  checklist?: {
    cajas_abiertas: { id: number; punto: string; usuario: string; fecha_apertura: string }[]
    rutas_sin_liquidar: { id: number; vehiculo: string; fecha: string; estado_label: string }[]
    recepciones_pendientes: { id: number; codigo: string; proveedor: string; numero_factura: string }[]
    mermas_sin_aprobar: { id: number; producto: string; diferencia: string; motivo: string }[]
    alertas: string[]
    alertas_sar: { rango_id: number; punto: string; cai: string; tipo: string; severidad: string; mensaje: string }[]
    puede_cerrar: boolean
  }
}

function money(val: string | number | null | undefined) {
  if (val === null || val === undefined || val === "") return "—"
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function qty(val: string | number | null | undefined) {
  return Number(val || 0).toLocaleString("es-HN", { maximumFractionDigits: 3 })
}

function fmtDateTime(val: string | null | undefined) {
  if (!val) return "—"
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

function resumenBilletesTexto(desglose: Partial<DesgloseBilletes> | null | undefined) {
  if (!desglose) return "Sin conteo"
  const partes: string[] = []
  for (const d of DENOMINACIONES) {
    const c = Number(desglose[d] || 0)
    if (c > 0) partes.push(`L${d}×${c}`)
  }
  const mon = Number(desglose.monedas || 0)
  if (mon > 0) partes.push(`Mon: L${mon.toFixed(2)}`)
  return partes.length > 0 ? partes.join(" · ") : "Sin desglose"
}

export function DailySummaryPage() {
  const { user } = useAuth()
  const roleCode = user?.role?.code || ""
  const allowed = roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador" || roleCode === "chequeo"
  const canExecuteClose = roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador"
  const canDownloadBackup = roleCode === "admin" || roleCode === "gerencia"

  const [searchParams] = useSearchParams()
  const initialFechaParam = searchParams.get("fecha") || ""
  const [fecha, setFecha] = useState(() =>
    /^\d{4}-\d{2}-\d{2}$/.test(initialFechaParam) ? initialFechaParam : getLocalDateISO(),
  )
  const [data, setData] = useState<CierreDiaPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [capturing, setCapturing] = useState(false)
  const [closingDay, setClosingDay] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [downloadingBackup, setDownloadingBackup] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  const loadData = useCallback(async () => {
    if (!allowed) return
    setLoading(true)
    setError("")
    try {
      const res = await api<CierreDiaPayload>(`/api/contabilidad/cierre-dia/?fecha=${fecha}`)
      setData(res)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cargar el cierre diario.")
    } finally {
      setLoading(false)
    }
  }, [allowed, fecha])

  useEffect(() => {
    void loadData()
  }, [loadData])

  const { sortedItems: sortedUbicaciones, sortConfig: ubSort, requestSort: sortUb } = useSortableData(
    data?.inventario.por_ubicacion ?? [],
  )
  const { sortedItems: sortedPuntos, sortConfig: ptoSort, requestSort: sortPto } = useSortableData(
    data?.finanzas_cajas.por_punto ?? [],
  )
  const { sortedItems: sortedRutasDia, sortConfig: rdSort, requestSort: sortRD } = useSortableData(
    data?.flota_rutas.rutas ?? [],
  )
  const { sortedItems: sortedDescVend, sortConfig: dvSort, requestSort: sortDV } = useSortableData(
    data?.auditoria_descuentos?.por_vendedor ?? [],
  )
  const { sortedItems: sortedBitacora, sortConfig: bitSort, requestSort: sortBit } = useSortableData(
    data?.bitacora ?? [],
  )

  if (!allowed) return <Navigate to="/" replace />

  async function onCaptureSnapshot() {
    setCapturing(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ detail: string }>("/api/contabilidad/cierre-dia/apertura/", {
        method: "POST",
        body: JSON.stringify({ fecha }),
      })
      setSuccess(res.detail)
      await loadData()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo capturar la fotografía de apertura.")
    } finally {
      setCapturing(false)
    }
  }

  function buildHojas(): Hoja[] {
    if (!data) return []
    const inv = data.inventario
    const fin = data.finanzas_cajas
    const flo = data.flota_rutas
    return [
      {
        nombre: "Inventario del Día",
        filas: [
          ["Ubicación", "Tipo", "Inicio del día", "Entradas / Compras", "Ventas", "Mermas", "Traslados / Ajustes", "Cierre del día"],
          ...inv.por_ubicacion.map((u) => [
            u.nombre,
            u.tipo_label,
            Number(u.inicio_dia),
            Number(u.entradas_compras),
            Number(u.ventas),
            Number(u.mermas),
            Number(u.traslados_ajustes),
            Number(u.cierre_dia),
          ]),
          [
            "TOTAL GLOBAL",
            "",
            Number(inv.global.inicio_dia),
            Number(inv.global.entradas_compras),
            Number(inv.global.ventas),
            Number(inv.global.mermas),
            Number(inv.global.traslados_ajustes),
            Number(inv.global.cierre_dia),
          ],
        ],
      },
      {
        nombre: "Finanzas y Cajas",
        columnasMonto: [2, 3, 4, 5, 6, 7, 8, 9],
        filas: [
          [
            "Punto de Venta",
            "Estado",
            "Efectivo Inicial",
            "Ventas Contado",
            "Transferencias",
            "Cobros CxC",
            "Egresos",
            "Efectivo Esperado",
            "Efectivo Contado",
            "Diferencia",
            "Desglose Final de Billetes",
          ],
          ...fin.por_punto.map((p) => [
            p.punto_nombre,
            p.estado,
            Number(p.efectivo_inicial),
            Number(p.ventas_contado),
            Number(p.transferencias_recibidas),
            Number(p.cobros_cxc),
            Number(p.egresos),
            Number(p.efectivo_esperado),
            p.efectivo_contado !== null ? Number(p.efectivo_contado) : null,
            Number(p.diferencia),
            resumenBilletesTexto(p.desglose_final),
          ]),
        ],
      },
      {
        nombre: "Ingresos por Cuenta",
        columnasMonto: [3],
        filas: [
          ["Cuenta bancaria", "Banco", "Número de cuenta", "Total ingresado (L)", "Cantidad de pagos"],
          ...(fin.ingresos_por_cuenta_bancaria ?? []).map((c) => [
            c.nombre,
            c.banco ? nombreBanco(c.banco) : "—",
            c.numero_cuenta || "—",
            Number(c.total),
            c.cantidad_pagos,
          ]),
        ],
      },
      {
        nombre: "Flota y Rutas",
        columnasMonto: [8],
        filas: [
          ["Vehículo", "Vendedor", "Ruta", "Estado", "Cargado", "Retorno Bueno", "Dañado", "Liquidación", "Diferencia (L)"],
          ...flo.rutas.map((r) => [
            r.vehiculo,
            r.vendedor,
            r.ruta,
            r.estado,
            Number(r.cantidad_cargada),
            Number(r.retornado_bueno),
            Number(r.danado),
            r.liquidacion_estado,
            Number(r.diferencia_monetaria),
          ]),
        ],
      },
      {
        nombre: "Bitácora del Día",
        columnasMonto: [7],
        filas: [
          ["Hora", "Módulo", "Operación", "Usuario", "Ubicación", "Referencia", "Detalle", "Monto (L)"],
          ...data.bitacora.map((b) => [
            b.hora,
            b.modulo,
            b.accion,
            b.usuario,
            b.ubicacion,
            b.referencia,
            b.detalle,
            b.monto !== null ? Number(b.monto) : null,
          ]),
        ],
      },
    ]
  }

  async function onExportExcel() {
    if (!data) return
    setExporting(true)
    try {
      await downloadExcel(`cierre-diario-${data.fecha}.xlsx`, buildHojas(), {
        titulo: `Cierre y Resumen del Día — ${data.fecha}`,
        subtitulo: "Panel Ejecutivo: Cómo inició el día vs. Cómo terminó (Inventario, Cajas, Flota y Bitácora)",
      })
    } finally {
      setExporting(false)
    }
  }

  function onExportPdf() {
    if (!data) return
    downloadPdf(
      `cierre-diario-${data.fecha}.pdf`,
      `Cierre y Resumen del Día (${data.fecha})`,
      "Comparativo Apertura vs. Cierre · Gerencia y Contabilidad",
      buildHojas(),
    )
  }

  async function onDownloadBackup() {
    setDownloadingBackup(true)
    setError("")
    setSuccess("")
    try {
      await downloadAuthorized(
        `/api/cierre-dia/respaldo-contable/?fecha=${fecha}`,
        `respaldo_deposito_olanchito_${fecha}.zip`,
      )
      setSuccess(`Respaldo contable (${fecha}) descargado correctamente.`)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo descargar el respaldo contable.")
    } finally {
      setDownloadingBackup(false)
    }
  }

  async function onCloseDay() {
    setClosingDay(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ detail: string }>("/api/contabilidad/cierre-dia/", {
        method: "POST",
        body: JSON.stringify({ fecha }),
      })
      setSuccess(res.detail || "Cierre del día registrado correctamente.")
      await loadData()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cerrar el día.")
    } finally {
      setClosingDay(false)
    }
  }

  const inv = data?.inventario
  const fin = data?.finanzas_cajas
  const flo = data?.flota_rutas
  const checklist = data?.checklist

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Panel Ejecutivo · Gerencia y Contabilidad</p>
          <h1>Cierre y Resumen del Día</h1>
          <p className="lede">
            Cómo inició el día vs. cómo terminó: inventario global y por ubicación, tesorería y billetes en caja, flota en ruta y bitácora cronológica.
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.6rem", alignItems: "flex-end", flexWrap: "wrap" }}>
          <label style={{ margin: 0 }}>
            Fecha de jornada
            <input type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
          </label>
          {canExecuteClose ? (
            <>
              <button type="button" className="button button-quiet" disabled={capturing} onClick={() => void onCaptureSnapshot()}>
                {capturing ? "Capturando…" : "Capturar foto de apertura"}
              </button>
              <button
                type="button"
                className="button"
                disabled={closingDay || !data || (checklist ? !checklist.puede_cerrar : false)}
                onClick={() => void onCloseDay()}
              >
                {closingDay ? "Cerrando…" : "Cerrar el día"}
              </button>
            </>
          ) : null}
          {canDownloadBackup ? (
            <button
              type="button"
              className="button button-quiet"
              disabled={downloadingBackup}
              onClick={() => void onDownloadBackup()}
            >
              {downloadingBackup ? "Generando respaldo…" : "Descargar Respaldo Contable (.ZIP)"}
            </button>
          ) : null}
          <ExportBar excel={() => void onExportExcel()} pdf={onExportPdf} busy={exporting || !data} />
        </div>
      </header>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {loading && !data ? <p className="muted">Cargando cierre diario…</p> : null}

      {data && inv && fin && flo ? (
        <div className="stack">
          {data.cierre_diario?.cierre_automatico ? (
            <section
              className="panel"
              style={{
                borderLeft: "4px solid #d97706",
                background: "rgba(217, 119, 6, 0.08)",
              }}
            >
              <strong>{data.cierre_diario.estado_label}</strong>
              {data.cierre_diario.motivo_revision ? (
                <p className="perm-help" style={{ margin: "0.25rem 0 0" }}>
                  {data.cierre_diario.motivo_revision}
                </p>
              ) : null}
            </section>
          ) : null}
          {checklist ? (
            <section className="panel stack" style={{ gap: "0.75rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
                <h2 style={{ margin: 0 }}>Checklist previo al cierre</h2>
                <span className="perm-help" style={{ margin: 0 }}>
                  {checklist.puede_cerrar
                    ? "Listo para cerrar el día"
                    : "Hay bloqueos pendientes antes de cerrar"}
                </span>
              </div>

              {checklist.cajas_abiertas.length > 0 ? (
                <div
                  role="alert"
                  style={{
                    border: "1px solid #dc2626",
                    background: "rgba(220, 38, 38, 0.08)",
                    color: "#991b1b",
                    borderRadius: "8px",
                    padding: "0.75rem 1rem",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.75rem",
                    flexWrap: "wrap",
                  }}
                >
                  <div>
                    <strong>
                      Bloqueo de cierre: Hay {checklist.cajas_abiertas.length} caja(s) abierta(s).
                    </strong>{" "}
                    Debes cerrar y arquear todas las cajas antes de cerrar el día.
                  </div>
                  <Link to="/caja" className="button">
                    Ir a Caja para cerrarlas
                  </Link>
                </div>
              ) : null}

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
                  gap: "0.75rem",
                }}
              >
                <div style={{ padding: "0.6rem 0.75rem", borderRadius: "8px", border: "1px solid var(--border, #e2e8f0)" }}>
                  <p className="perm-help" style={{ margin: 0 }}>Cajas abiertas</p>
                  <strong style={{ fontSize: "1.15rem", color: checklist.cajas_abiertas.length > 0 ? "#dc2626" : "#16a34a" }}>
                    {checklist.cajas_abiertas.length}
                  </strong>
                </div>
                <div style={{ padding: "0.6rem 0.75rem", borderRadius: "8px", border: "1px solid var(--border, #e2e8f0)" }}>
                  <p className="perm-help" style={{ margin: 0 }}>Rutas sin liquidar</p>
                  <strong style={{ fontSize: "1.15rem", color: checklist.rutas_sin_liquidar.length > 0 ? "#d97706" : "#16a34a" }}>
                    {checklist.rutas_sin_liquidar.length}
                  </strong>
                </div>
                <div style={{ padding: "0.6rem 0.75rem", borderRadius: "8px", border: "1px solid var(--border, #e2e8f0)" }}>
                  <p className="perm-help" style={{ margin: 0 }}>Recepciones pendientes</p>
                  <strong style={{ fontSize: "1.15rem", color: checklist.recepciones_pendientes.length > 0 ? "#d97706" : "#16a34a" }}>
                    {checklist.recepciones_pendientes.length}
                  </strong>
                </div>
                <div style={{ padding: "0.6rem 0.75rem", borderRadius: "8px", border: "1px solid var(--border, #e2e8f0)" }}>
                  <p className="perm-help" style={{ margin: 0 }}>Mermas sin aprobar</p>
                  <strong style={{ fontSize: "1.15rem", color: checklist.mermas_sin_aprobar.length > 0 ? "#d97706" : "#16a34a" }}>
                    {checklist.mermas_sin_aprobar.length}
                  </strong>
                </div>
              </div>
            </section>
          ) : null}

          {/* BLOQUE 1: INVENTARIO GLOBAL Y POR UBICACIÓN */}
          <section className="panel">
            <div className="page-head" style={{ marginBottom: "0.75rem" }}>
              <div>
                <p className="eyebrow">Bloque 1 · Inventario</p>
                <h2>Resumen de Inventario Global y por Ubicación</h2>
                <p className="perm-help">
                  Fórmula: Existencias al inicio + Entradas/Compras − Ventas − Mermas = Existencias al cierre.{" "}
                  {inv.tiene_fotografia_apertura
                    ? `Fotografía de apertura registrada: ${fmtDateTime(inv.capturada_en)}.`
                    : "Apertura reconstruida a partir de movimientos de la fecha."}
                </p>
              </div>
              <span className="badge-pill badge-info">
                Compras del día: {inv.global.compras_count} ({money(inv.global.compras_monto)})
              </span>
            </div>

            <div className="kpi-strip" style={{ marginBottom: "0.9rem" }}>
              <div className="kpi-box">
                <p className="kpi-label">Inicio del día</p>
                <p className="kpi-value">{qty(inv.global.inicio_dia)}</p>
                <p className="perm-help" style={{ margin: "0.2rem 0 0" }}>
                  {money(inv.global.inicio_valor)}
                </p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">+ Entradas / Compras</p>
                <p className="kpi-value" style={{ color: "#15803d" }}>+{qty(inv.global.entradas_compras)}</p>
                <p className="perm-help" style={{ margin: "0.2rem 0 0" }}>
                  +{money(inv.global.entradas_valor)}
                </p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">− Ventas (costo)</p>
                <p className="kpi-value" style={{ color: "#1b4f9c" }}>−{qty(inv.global.ventas)}</p>
                <p className="perm-help" style={{ margin: "0.2rem 0 0" }}>
                  −{money(inv.global.ventas_valor)}
                </p>
              </div>
              <div className="kpi-box kpi-red">
                <p className="kpi-label">− Mermas / Dañado</p>
                <p className="kpi-value">−{qty(inv.global.mermas)}</p>
                <p className="perm-help" style={{ margin: "0.2rem 0 0" }}>
                  −{money(inv.global.mermas_valor)}
                </p>
              </div>
              <div className="kpi-box kpi-gold">
                <p className="kpi-label">= Existencias al cierre</p>
                <p className="kpi-value">{qty(inv.global.cierre_dia)}</p>
                <p className="perm-help" style={{ margin: "0.2rem 0 0", fontWeight: 600 }}>
                  {money(inv.global.cierre_valor)}
                </p>
              </div>
            </div>

            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Ubicación" sortKey="nombre" sortConfig={ubSort} onSort={sortUb} />
                    <SortableTh label="Tipo" sortKey="tipo_label" sortConfig={ubSort} onSort={sortUb} />
                    <SortableTh label="Inicio del día" sortKey="inicio_dia" sortConfig={ubSort} onSort={sortUb} align="right" />
                    <SortableTh label="+ Entradas" sortKey="entradas_compras" sortConfig={ubSort} onSort={sortUb} align="right" />
                    <SortableTh label="− Ventas" sortKey="ventas" sortConfig={ubSort} onSort={sortUb} align="right" />
                    <SortableTh label="− Mermas" sortKey="mermas" sortConfig={ubSort} onSort={sortUb} align="right" />
                    <SortableTh label="Traslados / Ajustes" sortKey="traslados_ajustes" sortConfig={ubSort} onSort={sortUb} align="right" />
                    <SortableTh label="= Cierre del día" sortKey="cierre_dia" sortConfig={ubSort} onSort={sortUb} align="right" />
                  </tr>
                </thead>
                <tbody>
                  {sortedUbicaciones.length === 0 ? (
                    <tr>
                      <td colSpan={8}>No hay ubicaciones activas registradas.</td>
                    </tr>
                  ) : (
                    sortedUbicaciones.map((u) => (
                      <tr key={u.ubicacion_id}>
                        <td>
                          <strong>{u.nombre}</strong> <span className="code-mono">{u.codigo}</span>
                        </td>
                        <td>{u.tipo_label}</td>
                        <td className="num">
                          <div>{qty(u.inicio_dia)}</div>
                          {u.inicio_valor !== undefined ? (
                            <div className="perm-help" style={{ margin: 0 }}>{money(u.inicio_valor)}</div>
                          ) : null}
                        </td>
                        <td className="num" style={{ color: "#15803d" }}>{qty(u.entradas_compras)}</td>
                        <td className="num">{qty(u.ventas)}</td>
                        <td className="num" style={{ color: Number(u.mermas) > 0 ? "#b91c1c" : undefined }}>
                          <div>{qty(u.mermas)}</div>
                          {Number(u.mermas_valor || 0) > 0 ? (
                            <div className="perm-help" style={{ margin: 0, color: "#b91c1c" }}>{money(u.mermas_valor)}</div>
                          ) : null}
                        </td>
                        <td className="num">{qty(u.traslados_ajustes)}</td>
                        <td className="num">
                          <strong>{qty(u.cierre_dia)}</strong>
                          {u.cierre_valor !== undefined ? (
                            <div className="perm-help" style={{ margin: 0 }}>
                              <strong>{money(u.cierre_valor)}</strong>
                            </div>
                          ) : null}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* BLOQUE 2: RESUMEN FINANCIERO Y CAJAS */}
          <section className="panel">
            <div className="page-head" style={{ marginBottom: "0.75rem" }}>
              <div>
                <p className="eyebrow">Bloque 2 · Tesorería</p>
                <h2>Resumen Financiero y Cajas por Punto de Venta</h2>
                <p className="perm-help">
                  Efectivo inicial, ventas contado, transferencias bancarias, cobros CxC, egresos y desglose físico final de billetes.
                </p>
              </div>
            </div>

            <div className="kpi-strip" style={{ marginBottom: "0.9rem" }}>
              <div className="kpi-box">
                <p className="kpi-label">Efectivo inicial</p>
                <p className="kpi-value">{money(fin.totales.efectivo_inicial)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Ventas contado</p>
                <p className="kpi-value">{money(fin.totales.ventas_contado)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Ventas crédito</p>
                <p className="kpi-value">{money(fin.totales.ventas_credito)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Ventas totales</p>
                <p className="kpi-value" style={{ color: "#1b4f9c" }}>{money(fin.totales.ventas_totales)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Transferencias recibidas</p>
                <p className="kpi-value">{money(fin.totales.transferencias_recibidas)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Cobros CxC</p>
                <p className="kpi-value">{money(fin.totales.cobros_cxc)}</p>
              </div>
              <div className="kpi-box kpi-red">
                <p className="kpi-label">Egresos efectivo</p>
                <p className="kpi-value">{money(fin.totales.egresos)}</p>
              </div>
              <div className="kpi-box kpi-gold">
                <p className="kpi-label">Efectivo final / esperado</p>
                <p className="kpi-value">{money(fin.totales.efectivo_esperado)}</p>
              </div>
            </div>

            {fin.ingresos_por_medio ? (
              <div style={{ marginBottom: "0.9rem" }}>
                <p className="perm-help" style={{ margin: "0 0 0.35rem", fontWeight: 700 }}>
                  Resumen consolidado de ingresos por medio de pago
                </p>
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
                    gap: "0.55rem",
                  }}
                >
                  {[
                    { key: "efectivo", label: "Efectivo" },
                    { key: "transferencia", label: "Transferencias" },
                    { key: "deposito", label: "Depósitos" },
                    { key: "voucher", label: "Vouchers (POS)" },
                    { key: "cheque", label: "Cheques" },
                  ].map((m) => (
                    <div
                      key={m.key}
                      style={{
                        padding: "0.55rem 0.75rem",
                        borderRadius: 8,
                        border: "1px solid var(--line, #d5e0ef)",
                        background: "#f8fafc",
                      }}
                    >
                      <div style={{ fontSize: "0.78rem", color: "#475569" }}>{m.label}</div>
                      <div style={{ fontWeight: 800, fontSize: "1.02rem", color: "#10284a" }}>
                        {money(fin.ingresos_por_medio?.[m.key] ?? 0)}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            <div style={{ marginBottom: "1rem" }}>
              <p className="perm-help" style={{ margin: "0 0 0.35rem", fontWeight: 700 }}>
                Ingresos consolidados por cuenta bancaria del depósito
              </p>
              <div className="table-scroll">
                <table className="table-compact">
                  <thead>
                    <tr>
                      <th>Cuenta bancaria</th>
                      <th>Banco</th>
                      <th>Número de cuenta</th>
                      <th className="num">Pagos</th>
                      <th className="num">Total ingresado</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(fin.ingresos_por_cuenta_bancaria ?? []).length === 0 ? (
                      <tr>
                        <td colSpan={5} className="muted">
                          No se registraron ingresos bancarios, vouchers ni cheques en esta fecha.
                        </td>
                      </tr>
                    ) : (
                      <>
                        {(fin.ingresos_por_cuenta_bancaria ?? []).map((cb, idx) => (
                          <tr key={`${cb.cuenta_bancaria_id ?? "sin"}-${cb.banco}-${idx}`}>
                            <td>
                              <strong>{cb.nombre}</strong>
                            </td>
                            <td>{cb.banco ? nombreBanco(cb.banco) : "—"}</td>
                            <td className="code-mono">{cb.numero_cuenta || "—"}</td>
                            <td className="num">{cb.cantidad_pagos}</td>
                            <td className="num">
                              <strong>{money(cb.total)}</strong>
                            </td>
                          </tr>
                        ))}
                        <tr className="row-total">
                          <td colSpan={3}>TOTAL INGRESOS NO EFECTIVO</td>
                          <td className="num">
                            {(fin.ingresos_por_cuenta_bancaria ?? []).reduce(
                              (acc, c) => acc + c.cantidad_pagos,
                              0,
                            )}
                          </td>
                          <td className="num">
                            {money(
                              (fin.ingresos_por_cuenta_bancaria ?? []).reduce(
                                (acc, c) => acc + Number(c.total || 0),
                                0,
                              ),
                            )}
                          </td>
                        </tr>
                      </>
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Punto de Venta" sortKey="punto_nombre" sortConfig={ptoSort} onSort={sortPto} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={ptoSort} onSort={sortPto} />
                    <SortableTh label="Inicial" sortKey="efectivo_inicial" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Contado" sortKey="ventas_contado" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Crédito" sortKey="ventas_credito" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Transfer." sortKey="transferencias_recibidas" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Cobros CxC" sortKey="cobros_cxc" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Egresos" sortKey="egresos" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Esperado" sortKey="efectivo_esperado" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <SortableTh label="Contado (Arqueo)" sortKey="efectivo_contado" sortConfig={ptoSort} onSort={sortPto} align="right" />
                    <th>Desglose final de billetes</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedPuntos.map((p) => (
                    <tr key={p.punto_id}>
                      <td>
                        <strong>{p.punto_nombre}</strong>
                        {p.alertas_sencillo.length > 0 ? (
                          <div>
                            <span className="badge-pill badge-warn">Sencillo bajo ({p.alertas_sencillo.length})</span>
                          </div>
                        ) : null}
                      </td>
                      <td>
                        <span
                          className={
                            p.estado === "Abierta"
                              ? "badge-pill badge-ok"
                              : p.estado === "Cerrada"
                                ? "badge-pill badge-info"
                                : "badge-pill badge-muted"
                          }
                        >
                          {p.estado}
                        </span>
                      </td>
                      <td className="num">{money(p.efectivo_inicial)}</td>
                      <td className="num">{money(p.ventas_contado)}</td>
                      <td className="num">{money(p.ventas_credito)}</td>
                      <td className="num">{money(p.transferencias_recibidas)}</td>
                      <td className="num">{money(p.cobros_cxc)}</td>
                      <td className="num">{money(p.egresos)}</td>
                      <td className="num">
                        <strong>{money(p.efectivo_esperado)}</strong>
                      </td>
                      <td className="num">
                        {p.efectivo_contado !== null ? (
                          <div>
                            <strong>{money(p.efectivo_contado)}</strong>
                            <div
                              className="perm-help"
                              style={{ color: Number(p.diferencia) < 0 ? "#b91c1c" : "#15803d" }}
                            >
                              Dif: {money(p.diferencia)}
                            </div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td style={{ fontSize: "0.84rem" }}>{resumenBilletesTexto(p.desglose_final)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* BLOQUE 3: ACTIVIDAD DE FLOTA Y RUTAS */}
          <section className="panel">
            <div className="page-head" style={{ marginBottom: "0.75rem" }}>
              <div>
                <p className="eyebrow">Bloque 3 · Distribución</p>
                <h2>Actividad de Flota y Rutas</h2>
                <p className="perm-help">
                  Camiones activos, rutas realizadas en el día, cargas despachadas, retornos físicos y liquidaciones.
                </p>
              </div>
            </div>

            <div className="kpi-strip" style={{ marginBottom: "0.9rem" }}>
              <div className="kpi-box">
                <p className="kpi-label">Camiones activos</p>
                <p className="kpi-value">{flo.camiones_activos}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Rutas realizadas hoy</p>
                <p className="kpi-value">{flo.rutas_realizadas}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Cargas despachadas</p>
                <p className="kpi-value">{qty(flo.cargas_despachadas_total)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Retornos (bueno / dañado)</p>
                <p className="kpi-value">
                  {qty(flo.retornos_buen_estado)} / {qty(flo.retornos_danado)}
                </p>
              </div>
              <div className="kpi-box kpi-gold">
                <p className="kpi-label">Dif. pendientes / aprobadas</p>
                <p className="kpi-value">
                  {flo.diferencias_pendientes} / {flo.diferencias_aprobadas}
                </p>
              </div>
            </div>

            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Vehículo" sortKey="vehiculo" sortConfig={rdSort} onSort={sortRD} />
                    <SortableTh label="Vendedor" sortKey="vendedor" sortConfig={rdSort} onSort={sortRD} />
                    <SortableTh label="Ruta" sortKey="ruta" sortConfig={rdSort} onSort={sortRD} />
                    <SortableTh label="Estado" sortKey="estado" sortConfig={rdSort} onSort={sortRD} />
                    <SortableTh label="Cargado" sortKey="cantidad_cargada" sortConfig={rdSort} onSort={sortRD} align="right" />
                    <SortableTh label="Retorno bueno" sortKey="retornado_bueno" sortConfig={rdSort} onSort={sortRD} align="right" />
                    <SortableTh label="Dañado" sortKey="danado" sortConfig={rdSort} onSort={sortRD} align="right" />
                    <SortableTh label="Liquidación" sortKey="liquidacion_estado" sortConfig={rdSort} onSort={sortRD} />
                    <SortableTh label="Diferencia (L)" sortKey="diferencia_monetaria" sortConfig={rdSort} onSort={sortRD} align="right" />
                  </tr>
                </thead>
                <tbody>
                  {sortedRutasDia.length === 0 ? (
                    <tr>
                      <td colSpan={9}>No hubo rutas ni cargas registradas en esta fecha.</td>
                    </tr>
                  ) : (
                    sortedRutasDia.map((r) => (
                      <tr key={r.carga_id}>
                        <td>
                          <strong>{r.vehiculo}</strong>
                        </td>
                        <td>{r.vendedor}</td>
                        <td>{r.ruta}</td>
                        <td>
                          <span className="badge-pill badge-info">{r.estado}</span>
                        </td>
                        <td className="num">{qty(r.cantidad_cargada)}</td>
                        <td className="num">{r.tiene_retorno ? qty(r.retornado_bueno) : "Pendiente"}</td>
                        <td className="num">{r.tiene_retorno ? qty(r.danado) : "—"}</td>
                        <td>
                          <span
                            className={
                              r.liquidacion_estado.includes("Aprobada")
                                ? "badge-pill badge-ok"
                                : r.liquidacion_estado.includes("Pendiente")
                                  ? "badge-pill badge-warn"
                                  : "badge-pill badge-muted"
                            }
                          >
                            {r.liquidacion_estado}
                          </span>
                        </td>
                        <td className="num">
                          <strong style={{ color: Number(r.diferencia_monetaria) < 0 ? "#b91c1c" : undefined }}>
                            {money(r.diferencia_monetaria)}
                          </strong>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          {/* BLOQUE 3B: AUDITORÍA DE PRECIOS Y DESCUENTOS POR VENDEDOR */}
          {data.auditoria_descuentos ? (
            <section className="panel">
              <div className="page-head" style={{ marginBottom: "0.75rem" }}>
                <div>
                  <p className="eyebrow">Auditoría de Gerencia · Precios y Descuentos</p>
                  <h2>Resumen de Margen y Descuentos por Vendedor</h2>
                  <p className="perm-help">
                    Comparativo entre precio de lista y precio aplicado en ventas vigentes del {data.fecha} (precios especiales de cliente y descuentos manuales).
                  </p>
                </div>
                <div className="pill">
                  Descuento total del día: <strong>{money(data.auditoria_descuentos.totales.descuento_total)}</strong> (
                  {data.auditoria_descuentos.totales.margen_descuento_pct}%)
                </div>
              </div>

              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <SortableTh label="Vendedor" sortKey="vendedor" sortConfig={dvSort} onSort={sortDV} />
                      <SortableTh label="Facturas" sortKey="facturas" sortConfig={dvSort} onSort={sortDV} align="right" />
                      <SortableTh label="Venta Lista" sortKey="venta_lista" sortConfig={dvSort} onSort={sortDV} align="right" />
                      <SortableTh label="Venta Real" sortKey="venta_real" sortConfig={dvSort} onSort={sortDV} align="right" />
                      <SortableTh label="Desc. Especial" sortKey="descuento_especial" sortConfig={dvSort} onSort={sortDV} align="right" />
                      <SortableTh label="Desc. Manual" sortKey="descuento_manual" sortConfig={dvSort} onSort={sortDV} align="right" />
                      <SortableTh label="Descuento Total" sortKey="descuento_total" sortConfig={dvSort} onSort={sortDV} align="right" />
                      <SortableTh label="% Desc." sortKey="porcentaje_descuento" sortConfig={dvSort} onSort={sortDV} align="right" />
                    </tr>
                  </thead>
                  <tbody>
                    {sortedDescVend.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="muted">
                          No hay ventas registradas para auditar en esta fecha.
                        </td>
                      </tr>
                    ) : (
                      <>
                        {sortedDescVend.map((v) => (
                          <tr key={v.vendedor_id}>
                            <td>
                              <strong>{v.vendedor}</strong>
                              {(v.lineas_especial > 0 || v.lineas_manual > 0) ? (
                                <div className="perm-help">
                                  {v.lineas_especial > 0 ? `${v.lineas_especial} esp.` : ""}
                                  {v.lineas_especial > 0 && v.lineas_manual > 0 ? " · " : ""}
                                  {v.lineas_manual > 0 ? `${v.lineas_manual} man.` : ""}
                                </div>
                              ) : null}
                            </td>
                            <td className="num">{v.facturas_count}</td>
                            <td className="num muted">{money(v.venta_precio_lista)}</td>
                            <td className="num"><strong>{money(v.venta_real)}</strong></td>
                            <td className="num">{money(v.descuento_especial)}</td>
                            <td className="num">{money(v.descuento_manual)}</td>
                            <td className="num">
                              <strong style={{ color: Number(v.descuento_total) > 0 ? "#b45309" : undefined }}>
                                {money(v.descuento_total)}
                              </strong>
                            </td>
                            <td className="num">{v.margen_descuento_pct}%</td>
                          </tr>
                        ))}
                        <tr className="row-total">
                          <td>TOTAL DÍA</td>
                          <td className="num">{data.auditoria_descuentos.totales.facturas_count}</td>
                          <td className="num">{money(data.auditoria_descuentos.totales.venta_precio_lista)}</td>
                          <td className="num">{money(data.auditoria_descuentos.totales.venta_real)}</td>
                          <td className="num">{money(data.auditoria_descuentos.totales.descuento_especial)}</td>
                          <td className="num">{money(data.auditoria_descuentos.totales.descuento_manual)}</td>
                          <td className="num">{money(data.auditoria_descuentos.totales.descuento_total)}</td>
                          <td className="num">{data.auditoria_descuentos.totales.margen_descuento_pct}%</td>
                        </tr>
                      </>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          {/* BLOQUE 4: BITÁCORA DE MOVIMIENTOS DEL DÍA */}
          <section className="panel">
            <div className="page-head" style={{ marginBottom: "0.75rem" }}>
              <div>
                <p className="eyebrow">Bloque 4 · Auditoría cronológica</p>
                <h2>Bitácora de Movimientos del Día ({data.bitacora.length})</h2>
                <p className="perm-help">
                  Todas las operaciones registradas el {data.fecha}: compras, traslados, facturas, cobros, ajustes y cierres.
                </p>
              </div>
            </div>

            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <SortableTh label="Hora" sortKey="hora" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Módulo" sortKey="modulo" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Operación" sortKey="accion" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Usuario" sortKey="usuario" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Ubicación" sortKey="ubicacion" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Referencia" sortKey="referencia" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Detalle" sortKey="detalle" sortConfig={bitSort} onSort={sortBit} />
                    <SortableTh label="Monto" sortKey="monto" sortConfig={bitSort} onSort={sortBit} align="right" />
                  </tr>
                </thead>
                <tbody>
                  {sortedBitacora.length === 0 ? (
                    <tr>
                      <td colSpan={8}>No se registraron movimientos operativos en esta fecha.</td>
                    </tr>
                  ) : (
                    sortedBitacora.map((b, idx) => (
                      <tr key={`${b.timestamp}-${idx}`}>
                        <td className="code-mono">{b.hora}</td>
                        <td>
                          <span className="badge-pill badge-muted">{b.modulo}</span>
                        </td>
                        <td>
                          <strong>{b.accion}</strong>
                        </td>
                        <td>{b.usuario}</td>
                        <td>{b.ubicacion}</td>
                        <td className="code-mono">{b.referencia || "—"}</td>
                        <td>{b.detalle}</td>
                        <td className="num">{b.monto !== null ? <strong>{money(b.monto)}</strong> : "—"}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : null}
    </div>
  )
}
