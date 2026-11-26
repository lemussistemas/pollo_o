import { useState } from "react"

import { downloadExcel, downloadPdf, type Hoja } from "../export.ts"
import { ExportBar } from "./ExportBar.tsx"

export type Parte = { nombre: string; documentos?: number; total: string }
export type Mes = { mes: number; etiqueta: string; total: string; documentos: number }
export type Libro = {
  anio: number | null
  hasta: string | null
  anios: number[]
  razon_social: string
  ventas_netas: string
  exentas: string
  isv: string
  descuentos: string
  documentos: number
  anulados: number
  ticket: string
  clientes: number
  variacion: { mes: string; contra: string; porcentaje: string } | null
  meses: Mes[]
  condiciones: Parte[]
  cajas: Parte[]
  top_clientes: Parte[]
  vendedores: Parte[]
  compras: Parte[]
}
export type Reporte = {
  alcance: string
  operacion: {
    facturas: number
    vendido: string
    cobrado: string
    notas: string
    saldo: string
    canales: { canal: string; documentos: number; total: string }[]
  }
  libro?: Libro
}

const CANAL: Record<string, string> = { pdv: "Punto de venta", ruta: "Ruta" }
const COLORES = ["#1b4f9c", "#c4121a", "#e0a400", "#3d7ad6", "#7a1f28", "#f0c94d"]
const MESES = [
  "enero",
  "febrero",
  "marzo",
  "abril",
  "mayo",
  "junio",
  "julio",
  "agosto",
  "septiembre",
  "octubre",
  "noviembre",
  "diciembre",
]

export function fechaCorta(iso: string) {
  const [, month, day] = iso.split("-")
  return `${Number(day)} de ${MESES[Number(month) - 1]}`
}

export function lempiras(value: string | number) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return String(value)
  return amount.toLocaleString("es-HN", { style: "currency", currency: "HNL", maximumFractionDigits: 0 })
}

function dinero(value: string | number) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return String(value)
  return amount.toLocaleString("es-HN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function hojasEmpresa(reporte: Reporte): Hoja[] {
  const hojas: Hoja[] = []
  const libro = reporte.libro
  if (libro) {
    hojas.push({
      nombre: "Resumen",
      filas: [
        ["Concepto", "Valor"],
        ["Razón social", libro.razon_social],
        ["Año", libro.anio ?? ""],
        ["Al", libro.hasta ? fechaCorta(libro.hasta) : ""],
        ["Ventas netas", dinero(libro.ventas_netas)],
        ["Exentas", dinero(libro.exentas)],
        ["ISV", dinero(libro.isv)],
        ["Descuentos", dinero(libro.descuentos)],
        ["Documentos vigentes", libro.documentos],
        ["Anulados", libro.anulados],
        ["Ticket promedio", dinero(libro.ticket)],
        ["Clientes", libro.clientes],
        [
          "Variación",
          libro.variacion ? `${libro.variacion.porcentaje}% contra ${libro.variacion.contra}` : "",
        ],
      ],
    })
    hojas.push({
      nombre: "Ventas por mes",
      columnasMonto: [2],
      filas: [
        ["Mes", "Documentos", "Total"],
        ...libro.meses.map((item) => [item.etiqueta, item.documentos, Number(item.total)]),
      ],
    })
    hojas.push({
      nombre: "Condición",
      columnasMonto: [2],
      filas: [
        ["Condición", "Documentos", "Total"],
        ...libro.condiciones.map((item) => [item.nombre, item.documentos ?? "", Number(item.total)]),
      ],
    })
    hojas.push({
      nombre: "Cajas",
      columnasMonto: [2],
      filas: [
        ["Caja", "Documentos", "Total"],
        ...libro.cajas.map((item) => [item.nombre, item.documentos ?? "", Number(item.total)]),
      ],
    })
    hojas.push({
      nombre: "Clientes",
      columnasMonto: [2],
      filas: [
        ["Cliente", "Documentos", "Total"],
        ...libro.top_clientes.map((item) => [item.nombre, item.documentos ?? "", Number(item.total)]),
      ],
    })
    hojas.push({
      nombre: "Canales",
      columnasMonto: [2],
      filas: [
        ["Canal", "Documentos", "Total"],
        ...libro.vendedores.map((item) => [item.nombre, item.documentos ?? "", Number(item.total)]),
      ],
    })
    hojas.push({
      nombre: "Compras",
      columnasMonto: [1],
      filas: [
        ["Proveedor", "Total"],
        ...libro.compras.map((item) => [item.nombre, Number(item.total)]),
      ],
    })
  }
  const operacion = reporte.operacion
  hojas.push({
    nombre: "Facturación",
    filas: [
      ["Concepto", "Valor"],
      ["Vendido", dinero(operacion.vendido)],
      ["Cobrado", dinero(operacion.cobrado)],
      ["Notas", dinero(operacion.notas)],
      ["Por cobrar", dinero(operacion.saldo)],
      ["Facturas", operacion.facturas],
    ],
  })
  if (operacion.canales.length > 0) {
    hojas.push({
      nombre: "Canales de factura",
      columnasMonto: [2],
      filas: [
        ["Canal", "Documentos", "Total"],
        ...operacion.canales.map((item) => [CANAL[item.canal] ?? item.canal, item.documentos, Number(item.total)]),
      ],
    })
  }
  return hojas
}

function numero(value: string) {
  const amount = Number(value)
  return Number.isNaN(amount) ? 0 : amount
}

function Barras({ meses }: { meses: Mes[] }) {
  const max = Math.max(...meses.map((item) => numero(item.total)), 1)
  const width = meses.length * 56
  return (
    <svg className="chart-svg chart-wide" viewBox={`0 0 ${width} 210`} role="img" aria-label="Ventas por mes">
      {meses.map((item, index) => {
        const height = Math.max((numero(item.total) / max) * 150, numero(item.total) > 0 ? 6 : 2)
        const x = index * 56 + 14
        return (
          <g key={item.mes}>
            <rect x={x} y={168 - height} width="28" height={height} rx="7" fill={numero(item.total) > 0 ? "#1b4f9c" : "#d5e0ef"} />
            <text x={x + 14} y="188" textAnchor="middle" className="chart-label">
              {item.etiqueta}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function Dona({ partes }: { partes: Parte[] }) {
  const total = partes.reduce((sum, item) => sum + numero(item.total), 0)
  if (total <= 0) return <p className="perm-help">Sin ventas en este año.</p>
  const radius = 46
  const turn = 2 * Math.PI * radius
  let cursor = 0
  return (
    <svg className="chart-donut" viewBox="0 0 140 140" role="img" aria-label="Contado y crédito">
      <circle cx="70" cy="70" r={radius} fill="none" stroke="#e7eef9" strokeWidth="16" />
      {partes.map((item, index) => {
        const length = (numero(item.total) / total) * turn
        const dash = `${length} ${turn - length}`
        const offset = turn * 0.25 - cursor
        cursor += length
        return (
          <circle
            key={item.nombre}
            cx="70"
            cy="70"
            r={radius}
            fill="none"
            stroke={COLORES[index % COLORES.length]}
            strokeWidth="16"
            strokeDasharray={dash}
            strokeDashoffset={offset}
            strokeLinecap="butt"
          />
        )
      })}
      <text x="70" y="74" textAnchor="middle" className="chart-donut-label">
        {lempiras(total)}
      </text>
    </svg>
  )
}

function Filas({ partes }: { partes: Parte[] }) {
  if (partes.length === 0) return <p className="perm-help">Sin movimiento en este año.</p>
  const max = Math.max(...partes.map((item) => numero(item.total)), 1)
  const height = partes.length * 38
  return (
    <svg className="chart-svg" viewBox={`0 0 420 ${height}`} role="img">
      {partes.map((item, index) => {
        const width = Math.max((numero(item.total) / max) * 180, 4)
        const y = index * 38
        return (
          <g key={item.nombre} transform={`translate(0 ${y})`}>
            <text y="16" className="chart-label">
              <title>{item.nombre}</title>
              {item.nombre.length > 22 ? `${item.nombre.slice(0, 21)}…` : item.nombre}
            </text>
            <rect x="168" y="4" width={width} height="14" rx="7" fill={COLORES[index % COLORES.length]} />
            <text x="416" y="16" textAnchor="end" className="chart-value">
              {lempiras(item.total)}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

export function CompanyBoard({ reporte }: { reporte: Reporte }) {
  const libro = reporte.libro
  const operacion = reporte.operacion
  const cambio = libro?.variacion ? Number(libro.variacion.porcentaje) : null
  const [aviso, setAviso] = useState("")
  const titulo = libro?.razon_social || "Facturación"
  const subtitulo = libro
    ? `Ventas vigentes de ${libro.anio}${libro.hasta ? `, al ${fechaCorta(libro.hasta)}` : ""}.`
    : "Facturas vigentes, lo cobrado y lo que sigue pendiente."

  function pdf() {
    const abierto = downloadPdf("reporte-empresa.pdf", titulo, subtitulo, hojasEmpresa(reporte))
    setAviso(abierto ? "" : "El navegador bloqueó la ventana del PDF. Permite ventanas emergentes e inténtalo de nuevo.")
  }

  return (
    <>
      <div className="report-tools">
        <ExportBar
          excel={() => {
            void downloadExcel("reporte-empresa", hojasEmpresa(reporte), { titulo, subtitulo }).catch(() =>
              setAviso("No se pudo crear el Excel."),
            )
          }}
          pdf={pdf}
        />
      </div>
      {aviso ? (
        <p className="notice" role="alert">
          {aviso}
        </p>
      ) : null}
      {libro ? (
        <>
          <section className="report-kpis">
            <article>
              <p>Ventas netas</p>
              <strong>{lempiras(libro.ventas_netas)}</strong>
              {cambio !== null && libro.variacion ? (
                <span className={cambio >= 0 ? "up" : "down"}>
                  {cambio >= 0 ? "+" : "−"}
                  {Math.abs(cambio).toLocaleString("es-HN")}% contra {libro.variacion.contra}
                </span>
              ) : (
                <span>Exentas {lempiras(libro.exentas)}</span>
              )}
            </article>
            <article>
              <p>Documentos vigentes</p>
              <strong>{libro.documentos.toLocaleString("es-HN")}</strong>
              <span>{libro.anulados.toLocaleString("es-HN")} anulados</span>
            </article>
            <article>
              <p>Ticket promedio</p>
              <strong>{lempiras(libro.ticket)}</strong>
              <span>{libro.clientes.toLocaleString("es-HN")} clientes</span>
            </article>
            <article>
              <p>ISV cobrado</p>
              <strong>{lempiras(libro.isv)}</strong>
              <span>Descuentos {lempiras(libro.descuentos)}</span>
            </article>
          </section>
          <section className="chart-card">
            <h2>Ventas por mes</h2>
            <Barras meses={libro.meses} />
          </section>
          <div className="report-grid">
            <section className="chart-card">
              <h2>Contado y crédito</h2>
              <div className="donut-layout">
                <Dona partes={libro.condiciones} />
                <ul className="legend">
                  {libro.condiciones.map((item, index) => (
                    <li key={item.nombre}>
                      <i className={`swatch swatch-${index % COLORES.length}`} />
                      {item.nombre} · {lempiras(item.total)}
                    </li>
                  ))}
                </ul>
              </div>
            </section>
            <section className="chart-card">
              <h2>Por caja</h2>
              <Filas partes={libro.cajas} />
            </section>
            <section className="chart-card">
              <h2>Clientes que más compran</h2>
              <Filas partes={libro.top_clientes} />
            </section>
            <section className="chart-card">
              <h2>Canales</h2>
              <Filas partes={libro.vendedores} />
            </section>
            <section className="chart-card">
              <h2>Compras a proveedores</h2>
              <Filas partes={libro.compras} />
            </section>
          </div>
        </>
      ) : null}
      <section className="chart-card">
        <h2>{reporte.alcance === "propio" ? "Tu facturación" : "Facturas de este sistema"}</h2>
        <div className="report-kpis">
          <article>
            <p>Vendido</p>
            <strong>{lempiras(operacion.vendido)}</strong>
          </article>
          <article>
            <p>Cobrado</p>
            <strong>{lempiras(operacion.cobrado)}</strong>
          </article>
          <article>
            <p>Por cobrar</p>
            <strong>{lempiras(operacion.saldo)}</strong>
          </article>
          <article>
            <p>Facturas</p>
            <strong>{operacion.facturas.toLocaleString("es-HN")}</strong>
          </article>
        </div>
        {operacion.canales.length > 0 ? (
          <ul className="legend">
            {operacion.canales.map((item) => (
              <li key={item.canal}>
                {CANAL[item.canal] ?? item.canal}: {lempiras(item.total)} en {item.documentos}{" "}
                {item.documentos === 1 ? "factura" : "facturas"}
              </li>
            ))}
          </ul>
        ) : (
          <p className="perm-help">Todavía no hay facturas vigentes en el sistema.</p>
        )}
      </section>
    </>
  )
}
