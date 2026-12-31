import { Fragment, useCallback, useEffect, useMemo, useState } from "react"
import { ApiError, api } from "../api.ts"

export type SnapshotInicioDia = {
  fecha: string
  total_productos_skus: number
  total_unidades_iniciales: string
  costo_total_inventario: string
  valor_venta_esperado: string
  ganancia_esperada_sin_descuento: string
}

export type CierreBitacoraItem = {
  id: number
  fecha: string
  concepto: string
  estado: string
  estado_label?: string
  ventas_totales_netas: string
  costo_de_lo_vendido: string
  ganancia_bruta: string
  margen_bruto_porcentaje: string
  total_descuentos_otorgados: string
  inicio_dia: SnapshotInicioDia | null
}

function toNumber(val: string | number | null | undefined): number {
  const n = Number(val ?? 0)
  return Number.isFinite(n) ? n : 0
}

export function formatLempiras(val: string | number | null | undefined): string {
  const num = toNumber(val)
  return `L. ${num.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function formatUnidades(val: string | number | null | undefined): string {
  const num = toNumber(val)
  return num.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  })
}

export function InicioDelDiaCards({
  inicioDia,
}: {
  inicioDia?: SnapshotInicioDia | null
}) {
  const tieneSnapshot = Boolean(inicioDia)
  const skus = inicioDia?.total_productos_skus ?? 0
  const unidades = inicioDia?.total_unidades_iniciales
  const costoTotal = inicioDia?.costo_total_inventario
  const valorVenta = inicioDia?.valor_venta_esperado
  const gananciaEsperada = inicioDia?.ganancia_esperada_sin_descuento

  return (
    <section className="panel stack" style={{ gap: "0.85rem" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          flexWrap: "wrap",
          gap: "0.5rem",
        }}
      >
        <h2 style={{ margin: 0 }}>Inicio del Día</h2>
        <span style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
          {tieneSnapshot
            ? `Foto inmutable del ${inicioDia?.fecha ?? "-"}`
            : "Sin snapshot capturado aún para hoy"}
        </span>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: "1rem",
        }}
      >
        <div
          style={{
            padding: "1rem 1.15rem",
            borderRadius: 10,
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-card-subtle)",
          }}
        >
          <div style={{ fontSize: "0.82rem", color: "var(--text-muted)", fontWeight: 600 }}>
            Inventario Inicial
          </div>
          <div
            style={{
              fontSize: "1.75rem",
              fontWeight: 700,
              color: "var(--text-primary)",
              marginTop: "0.35rem",
              lineHeight: 1.15,
            }}
          >
            {tieneSnapshot ? formatUnidades(unidades) : "-"}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--text-muted)", marginTop: "0.35rem" }}>
            {tieneSnapshot ? `${skus} producto(s) / SKUs con existencia` : "Sin datos"}
          </div>
        </div>

        <div
          style={{
            padding: "1rem 1.15rem",
            borderRadius: 10,
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-card-subtle)",
          }}
        >
          <div style={{ fontSize: "0.82rem", color: "var(--text-muted)", fontWeight: 600 }}>
            Costo Total del Inventario
          </div>
          <div
            style={{
              fontSize: "1.75rem",
              fontWeight: 700,
              color: "var(--text-primary)",
              marginTop: "0.35rem",
              lineHeight: 1.15,
            }}
          >
            {formatLempiras(costoTotal)}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--text-muted)", marginTop: "0.35rem" }}>
            Capital invertido al arranque
          </div>
        </div>

        <div
          style={{
            padding: "1rem 1.15rem",
            borderRadius: 10,
            border: "1px solid var(--alert-success-border)",
            background: "var(--alert-success-bg)",
          }}
        >
          <div style={{ fontSize: "0.82rem", color: "var(--alert-success-text)", fontWeight: 600 }}>
            Ganancia Esperada (sin descuento)
          </div>
          <div
            style={{
              fontSize: "1.75rem",
              fontWeight: 700,
              color: "var(--alert-success-amount)",
              marginTop: "0.35rem",
              lineHeight: 1.15,
            }}
          >
            {formatLempiras(gananciaEsperada)}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--alert-success-sub)", marginTop: "0.35rem" }}>
            Venta esperada: {formatLempiras(valorVenta)}
          </div>
        </div>
      </div>
    </section>
  )
}

function margenBadgeStyle(margen: number) {
  if (margen >= 20) {
    return { bg: "var(--badge-success-bg)", color: "var(--badge-success-text)", label: "Saludable" }
  }
  if (margen >= 10) {
    return { bg: "var(--badge-warning-bg)", color: "var(--badge-warning-text)", label: "Moderado" }
  }
  return { bg: "var(--badge-danger-pill-bg)", color: "var(--badge-danger-text)", label: "Bajo" }
}

export function BitacoraGananciasBrutas() {
  const [dias, setDias] = useState<7 | 15 | 30>(7)
  const [cierres, setCierres] = useState<CierreBitacoraItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null)
  const [expandedId, setExpandedId] = useState<number | null>(null)

  const cargarCierres = useCallback(async (rango: 7 | 15 | 30) => {
    setLoading(true)
    setError(null)
    try {
      const res = await api<{ total: string; cierres: CierreBitacoraItem[] }>(
        `/api/libros/cierres/?dias=${rango}`,
      )
      setCierres(res.cierres ?? [])
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "No se pudo cargar el historial de ganancias brutas.",
      )
      setCierres([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void cargarCierres(dias)
  }, [dias, cargarCierres])

  const resumen = useMemo(() => {
    if (cierres.length === 0) {
      return {
        acumulada: 0,
        promedio: 0,
        mejorDia: null as CierreBitacoraItem | null,
      }
    }
    let acumulada = 0
    let mejorDia = cierres[0]
    for (const c of cierres) {
      const g = toNumber(c.ganancia_bruta)
      acumulada += g
      if (g > toNumber(mejorDia.ganancia_bruta)) {
        mejorDia = c
      }
    }
    return {
      acumulada,
      promedio: acumulada / cierres.length,
      mejorDia,
    }
  }, [cierres])

  const maxGanancia = useMemo(() => {
    const maxVal = Math.max(...cierres.map((c) => toNumber(c.ganancia_bruta)), 0)
    return maxVal > 0 ? maxVal : 1
  }, [cierres])

  const hoveredItem = hoveredIdx !== null ? cierres[hoveredIdx] ?? null : null

  return (
    <section className="panel stack" style={{ gap: "1rem" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "0.75rem",
        }}
      >
        <div>
          <h2 style={{ margin: 0 }}>Ganancias Brutas de Cierres Anteriores</h2>
          <p className="perm-help" style={{ marginBottom: 0 }}>
            Evolución diaria de ganancia bruta y margen sobre ventas netas.
          </p>
        </div>

        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          {([7, 15, 30] as const).map((rango) => {
            const active = dias === rango
            return (
              <button
                key={rango}
                type="button"
                className={active ? "btn" : "btn btn-secondary"}
                onClick={() => setDias(rango)}
                style={{ padding: "0.35rem 0.7rem", fontSize: "0.85rem" }}
              >
                Últimos {rango} días
              </button>
            )
          })}
        </div>
      </div>

      {/* Resumen compacto */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
          gap: "0.75rem",
        }}
      >
        <div
          style={{
            padding: "0.75rem 0.9rem",
            borderRadius: 8,
            background: "var(--bg-card-subtle)",
            border: "1px solid var(--border-subtle)",
          }}
        >
          <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>
            Ganancia Bruta Acumulada
          </div>
          <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text-primary)", marginTop: "0.2rem" }}>
            {formatLempiras(resumen.acumulada)}
          </div>
        </div>

        <div
          style={{
            padding: "0.75rem 0.9rem",
            borderRadius: 8,
            background: "var(--bg-card-subtle)",
            border: "1px solid var(--border-subtle)",
          }}
        >
          <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", fontWeight: 600 }}>
            Promedio Diario
          </div>
          <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text-primary)", marginTop: "0.2rem" }}>
            {formatLempiras(resumen.promedio)}
          </div>
        </div>

        <div
          style={{
            padding: "0.75rem 0.9rem",
            borderRadius: 8,
            background: "var(--alert-success-bg)",
            border: "1px solid var(--alert-success-border)",
          }}
        >
          <div style={{ fontSize: "0.78rem", color: "var(--alert-success-text)", fontWeight: 600 }}>
            Mejor Día
          </div>
          <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--alert-success-amount)", marginTop: "0.2rem" }}>
            {resumen.mejorDia ? formatLempiras(resumen.mejorDia.ganancia_bruta) : "-"}
          </div>
          <div style={{ fontSize: "0.75rem", color: "var(--alert-success-sub)" }}>
            {resumen.mejorDia ? resumen.mejorDia.fecha : "Sin cierres"}
          </div>
        </div>
      </div>

      {error ? (
        <div
          style={{
            padding: "0.75rem 1rem",
            borderRadius: 8,
            background: "var(--alert-danger-bg)",
            border: "1px solid var(--alert-danger-border)",
            color: "var(--alert-danger-text)",
            fontSize: "0.9rem",
          }}
        >
          {error}
        </div>
      ) : loading ? (
        <p style={{ color: "var(--text-muted)", margin: 0 }}>Cargando cierres...</p>
      ) : cierres.length === 0 ? (
        <p style={{ color: "var(--text-muted)", margin: 0 }}>
          No hay cierres registrados en los últimos {dias} días.
        </p>
      ) : (
        <>
          {/* Gráfico de barras SVG con tooltip en español */}
          <div
            style={{
              position: "relative",
              padding: "0.75rem",
              borderRadius: 10,
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-card)",
            }}
          >
            {hoveredItem && (
              <div
                style={{
                  marginBottom: "0.6rem",
                  padding: "0.55rem 0.75rem",
                  borderRadius: 8,
                  background: "#0f172a",
                  color: "#f8fafc",
                  fontSize: "0.82rem",
                  display: "flex",
                  flexWrap: "wrap",
                  gap: "0.9rem",
                  alignItems: "center",
                }}
              >
                <strong>Fecha: {hoveredItem.fecha}</strong>
                <span>Ventas Netas: {formatLempiras(hoveredItem.ventas_totales_netas)}</span>
                <span>Costo (COGS): {formatLempiras(hoveredItem.costo_de_lo_vendido)}</span>
                <span style={{ color: "#4ade80", fontWeight: 700 }}>
                  Ganancia Bruta: {formatLempiras(hoveredItem.ganancia_bruta)}
                </span>
                <span>Margen: {toNumber(hoveredItem.margen_bruto_porcentaje).toFixed(2)}%</span>
              </div>
            )}

            <div style={{ overflowX: "auto" }}>
              <svg
                viewBox={`0 0 ${Math.max(cierres.length * 44, 320)} 180`}
                style={{ width: "100%", minWidth: 320, height: 180, display: "block" }}
                role="img"
                aria-label="Gráfico de ganancia bruta por día"
              >
                {cierres.map((c, idx) => {
                  const val = Math.max(toNumber(c.ganancia_bruta), 0)
                  const barHeight = Math.max((val / maxGanancia) * 125, val > 0 ? 4 : 1)
                  const x = idx * 44 + 10
                  const y = 145 - barHeight
                  const isHovered = hoveredIdx === idx
                  return (
                    <g
                      key={c.id}
                      onMouseEnter={() => setHoveredIdx(idx)}
                      onMouseLeave={() => setHoveredIdx(null)}
                      style={{ cursor: "pointer" }}
                    >
                      <rect
                        x={x}
                        y={y}
                        width={26}
                        height={barHeight}
                        rx={4}
                        fill={isHovered ? "#15803d" : "#22c55e"}
                        opacity={hoveredIdx === null || isHovered ? 1 : 0.6}
                      />
                      <text
                        x={x + 13}
                        y={164}
                        textAnchor="middle"
                        fontSize="10"
                        fill="#64748b"
                      >
                        {c.fecha.slice(5)}
                      </text>
                    </g>
                  )
                })}
              </svg>
            </div>
          </div>

          {/* Lista minimalista de cierres con semáforo de margen y detalle desplegable */}
          <div style={{ overflowX: "auto" }}>
            <table className="table" style={{ fontSize: "0.88rem" }}>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Ventas Netas</th>
                  <th>Costo (COGS)</th>
                  <th>Ganancia Bruta</th>
                  <th>Margen</th>
                </tr>
              </thead>
              <tbody>
                {[...cierres].reverse().map((c) => {
                  const margen = toNumber(c.margen_bruto_porcentaje)
                  const badge = margenBadgeStyle(margen)
                  const isExpanded = expandedId === c.id
                  return (
                    <Fragment key={c.id}>
                      <tr
                        onClick={() => setExpandedId(isExpanded ? null : c.id)}
                        style={{ cursor: "pointer" }}
                        title="Haz clic para ver descuentos e inicio del día"
                      >
                        <td style={{ fontWeight: 600 }}>{c.fecha}</td>
                        <td>{formatLempiras(c.ventas_totales_netas)}</td>
                        <td>{formatLempiras(c.costo_de_lo_vendido)}</td>
                        <td style={{ fontWeight: 700, color: "var(--alert-success-amount)" }}>
                          {formatLempiras(c.ganancia_bruta)}
                        </td>
                        <td>
                          <span
                            style={{
                              display: "inline-block",
                              padding: "0.15rem 0.5rem",
                              borderRadius: 999,
                              fontSize: "0.78rem",
                              fontWeight: 600,
                              background: badge.bg,
                              color: badge.color,
                            }}
                          >
                            {margen.toFixed(2)}% · {badge.label}
                          </span>
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr key={`${c.id}-detail`}>
                          <td
                            colSpan={5}
                            style={{
                              background: "var(--bg-card-subtle)",
                              padding: "0.75rem 1rem",
                              fontSize: "0.83rem",
                              color: "var(--text-secondary)",
                            }}
                          >
                            <div
                              style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "1.25rem",
                              }}
                            >
                              <div>
                                <strong>Descuentos otorgados:</strong>{" "}
                                {formatLempiras(c.total_descuentos_otorgados)}
                              </div>
                              {c.inicio_dia ? (
                                <>
                                  <div>
                                    <strong>Inventario inicial:</strong>{" "}
                                    {formatUnidades(c.inicio_dia.total_unidades_iniciales)} ({c.inicio_dia.total_productos_skus} SKUs)
                                  </div>
                                  <div>
                                    <strong>Costo inventario inicial:</strong>{" "}
                                    {formatLempiras(c.inicio_dia.costo_total_inventario)}
                                  </div>
                                  <div>
                                    <strong>Ganancia esperada:</strong>{" "}
                                    {formatLempiras(c.inicio_dia.ganancia_esperada_sin_descuento)}
                                  </div>
                                </>
                              ) : (
                                <div style={{ color: "var(--text-muted)" }}>
                                  Sin snapshot de inicio del día para esta fecha.
                                </div>
                              )}
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
