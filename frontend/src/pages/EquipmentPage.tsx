import { Fragment, useEffect, useMemo, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { EquipoMap, type Marca } from "../components/EquipoMap.tsx"
import { ExportBar } from "../components/ExportBar.tsx"
import { downloadExcel, downloadPdf, type Hoja } from "../export.ts"

type Pieza = {
  id: number
  nombre: string
  descripcion: string
  tipo: string
  tipo_label: string
  marca: string
  modelo: string
  serie: string
  sku: string
  toma: string
  toma_label: string
  fecha_entrega: string | null
  fecha_instalacion: string | null
  nota_instalacion: string
  fecha_venta: string | null
  venta: string | null
  municipio: string
  supervisor: string
  latitud: string | null
  longitud: string | null
  ubicacion: string
}

type Grupo = { cliente: string; equipos: Pieza[] }
type TipoResumen = { tipo: string; etiqueta: string; equipos: number; en_mapa: number; sin_coordenadas: number }
type Inventario = {
  deposito: string
  municipio: string
  supervisor: string
  resumen: {
    equipos: number
    confirmados: number
    pendientes: number
    sin_toma: number
    lugares: number
    georreferenciados: number
    sin_coordenadas: number
    por_tipo: TipoResumen[]
  }
  grupos: Grupo[]
}

const TOMAS = [
  { value: "", label: "Todas" },
  { value: "confirmado", label: "En toma física" },
  { value: "pendiente", label: "Pendiente" },
  { value: "sin_toma", label: "Sin toma" },
]

const TIPOS = [
  { value: "", label: "Todos" },
  { value: "congelador", label: "Congelador" },
  { value: "camara", label: "Cámara" },
  { value: "dual", label: "Equipo dual" },
  { value: "vitrina", label: "Vitrina" },
  { value: "freidora", label: "Freidora" },
]

const UBICACIONES = [
  { value: "", label: "Todas" },
  { value: "con", label: "Con coordenadas" },
  { value: "sin", label: "Sin coordenadas" },
]

function fecha(iso: string | null) {
  if (!iso) return ""
  const [year, month, day] = iso.split("-")
  return `${day}/${month}/${year}`
}

function lempiras(value: string | null) {
  if (!value) return ""
  return Number(value).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function piezasDe(grupos: Grupo[]) {
  return grupos.flatMap((group) => group.equipos.map((item) => ({ cliente: group.cliente, item })))
}

const EQUIPO_COLUMNAS = [
  "Cliente",
  "Equipo",
  "Descripción",
  "Tipo",
  "Marca",
  "Modelo",
  "Serie",
  "SKU",
  "Toma física",
  "Entrega",
  "Instalación",
  "Nota",
  "Venta registrada",
  "Fecha de venta",
  "Supervisor",
  "Municipio",
  "Latitud",
  "Longitud",
  "Ubicación",
]

function filaEquipo(cliente: string, item: Pieza): (string | number | null)[] {
  return [
    cliente,
    item.nombre,
    item.descripcion,
    item.tipo_label,
    item.marca,
    item.modelo,
    item.serie || "Sin serie",
    item.sku,
    item.toma_label,
    fecha(item.fecha_entrega),
    fecha(item.fecha_instalacion),
    item.nota_instalacion,
    item.venta ? Number(item.venta) : null,
    fecha(item.fecha_venta),
    item.supervisor,
    item.municipio,
    item.latitud,
    item.longitud,
    item.ubicacion,
  ]
}

function hojasEquipo(inventario: Inventario): Hoja[] {
  const resumen = inventario.resumen
  const piezas = piezasDe(inventario.grupos)
  const detalle = [EQUIPO_COLUMNAS, ...piezas.map(({ cliente, item }) => filaEquipo(cliente, item))]
  const sin = piezas.filter(({ item }) => item.ubicacion === "Sin coordenadas")
  return [
    {
      nombre: "Resumen",
      filas: [
        ["Concepto", "Valor"],
        ["Depósito", inventario.deposito],
        ["Municipio", inventario.municipio],
        ["Supervisor", inventario.supervisor],
        ["Equipos", resumen.equipos],
        ["En toma física", resumen.confirmados],
        ["Pendientes", resumen.pendientes],
        ["Sin toma", resumen.sin_toma],
        ["Lugares", resumen.lugares],
        ["En el mapa", resumen.georreferenciados],
        ["Sin coordenadas", resumen.sin_coordenadas],
        ["Piezas en este informe", piezas.length],
        ["Nota", "La pieza sin coordenadas sigue en el inventario. La venta registrada es la del cliente y no se totaliza."],
      ],
    },
    {
      nombre: "Por tipo",
      filas: [
        ["Tipo", "Piezas", "En el mapa", "Sin coordenadas"],
        ...resumen.por_tipo.map((item) => [item.etiqueta, item.equipos, item.en_mapa, item.sin_coordenadas]),
      ],
    },
    { nombre: "Inventario", columnasMonto: [12], filas: detalle },
    {
      nombre: "Sin coordenadas",
      columnasMonto: [12],
      filas: [EQUIPO_COLUMNAS, ...sin.map(({ cliente, item }) => filaEquipo(cliente, item))],
    },
  ]
}

export function EquipmentBoard() {
  const [query, setQuery] = useState("")
  const [toma, setToma] = useState("")
  const [tipo, setTipo] = useState("")
  const [ubicacion, setUbicacion] = useState("")
  const [inventario, setInventario] = useState<Inventario | null>(null)
  const [foco, setFoco] = useState<string | null>(null)
  const [error, setError] = useState("")
  const [aviso, setAviso] = useState("")
  const mapaRef = useRef<HTMLElement>(null)

  useEffect(() => {
    let cancel = false
    const params = new URLSearchParams()
    if (query) params.set("q", query)
    if (toma) params.set("toma", toma)
    if (tipo) params.set("tipo", tipo)
    if (ubicacion) params.set("ubicacion", ubicacion)
    const suffix = params.toString() ? `?${params.toString()}` : ""
    api<Inventario>(`/api/equipo/${suffix}`)
      .then((data) => {
        if (!cancel) setInventario(data)
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo leer el equipo.")
      })
    return () => {
      cancel = true
    }
  }, [query, toma, tipo, ubicacion])

  function search(event: FormEvent) {
    event.preventDefault()
    const form = new FormData(event.currentTarget as HTMLFormElement)
    setQuery(String(form.get("q") ?? "").trim())
    setToma(String(form.get("toma") ?? ""))
    setTipo(String(form.get("tipo") ?? ""))
    setUbicacion(String(form.get("ubicacion") ?? ""))
  }

  const resumen = inventario?.resumen
  const piezas = useMemo(() => piezasDe(inventario?.grupos ?? []), [inventario])
  const sinCoordenadas = piezas.filter(({ item }) => item.ubicacion === "Sin coordenadas")
  const marcas = useMemo(() => {
    const grouped = new Map<string, Marca>()
    for (const { cliente, item } of piezas) {
      if (!item.latitud || !item.longitud) continue
      const id = `${item.latitud}|${item.longitud}`
      const current = grouped.get(id)
      if (current) {
        current.detalle = `${current.detalle}; ${item.nombre}`
        continue
      }
      grouped.set(id, {
        id,
        lat: Number(item.latitud),
        lon: Number(item.longitud),
        cliente,
        detalle: item.nombre,
      })
    }
    return [...grouped.values()]
  }, [piezas])

  function pdf() {
    if (!inventario) return
    const abierto = downloadPdf(
      "reporte-equipo.pdf",
      "Reporte de equipo asignado",
      `${inventario.deposito || "Depósito Olanchito"}${inventario.municipio ? ` · ${inventario.municipio}` : ""}. Las piezas sin coordenadas permanecen en el inventario.`,
      hojasEquipo(inventario),
    )
    setAviso(abierto ? "" : "El navegador bloqueó la ventana del PDF. Permite ventanas emergentes e inténtalo de nuevo.")
  }

  return (
    <>
      <header className="page-head">
        <div>
          <p className="eyebrow">Equipo</p>
          <h1>Equipo asignado</h1>
          <p className="lede">
            {inventario?.deposito || "Depósito Olanchito"}
            {inventario?.municipio ? ` · ${inventario.municipio}` : ""}
            {inventario?.supervisor ? ` · ${inventario.supervisor}` : ""}. Congeladores, cámaras, vitrinas y freidoras
            de cada cliente.
          </p>
        </div>
        {inventario ? (
          <ExportBar
            excel={() => {
              void downloadExcel("reporte-equipo", hojasEquipo(inventario), {
                titulo: "Reporte de equipo asignado",
                subtitulo: `${inventario.deposito || "Depósito Olanchito"}${inventario.municipio ? ` · ${inventario.municipio}` : ""}. La venta registrada es la del cliente y no se totaliza. Las piezas sin coordenadas siguen en el inventario.`,
              }).catch(() => setAviso("No se pudo crear el Excel."))
            }}
            pdf={pdf}
          />
        ) : null}
      </header>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {aviso ? (
        <p className="notice" role="alert">
          {aviso}
        </p>
      ) : null}
      {resumen ? (
        <section className="stats">
          <article className="stat">
            <span>Equipos</span>
            <strong>{resumen.equipos.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>En toma física</span>
            <strong>{resumen.confirmados.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Pendientes</span>
            <strong>{resumen.pendientes.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Sin toma</span>
            <strong>{resumen.sin_toma.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Lugares</span>
            <strong>{resumen.lugares.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>En el mapa</span>
            <strong>{resumen.georreferenciados.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Sin coordenadas</span>
            <strong>{resumen.sin_coordenadas.toLocaleString("es-HN")}</strong>
          </article>
        </section>
      ) : null}
      <div className="equipo-split">
        <section className="chart-card">
          <h2>Composición</h2>
          <ul className="tipo-list">
            {(resumen?.por_tipo ?? []).map((item) => (
              <li key={item.tipo}>
                <div>
                  <strong>{item.etiqueta}</strong>
                  <span>
                    {item.en_mapa.toLocaleString("es-HN")} en el mapa · {item.sin_coordenadas.toLocaleString("es-HN")} sin
                    coordenadas
                  </span>
                </div>
                <b>{item.equipos.toLocaleString("es-HN")}</b>
              </li>
            ))}
          </ul>
        </section>
        <section className="chart-card mapa-ancla" ref={mapaRef} id="mapa-equipo">
          <h2>Ubicación</h2>
          <EquipoMap marcas={marcas} foco={foco} />
          <p className="section-note">
            {marcas.length.toLocaleString("es-HN")} {marcas.length === 1 ? "punto" : "puntos"} en el mapa.{" "}
            {sinCoordenadas.length.toLocaleString("es-HN")}{" "}
            {sinCoordenadas.length === 1 ? "equipo sigue" : "equipos siguen"} en el inventario sin coordenadas.
          </p>
        </section>
      </div>
      {sinCoordenadas.length > 0 ? (
        <section className="chart-card">
          <h2>Sin coordenadas</h2>
          <p className="section-note">
            Estas piezas no salen del inventario. En el archivo no hay una latitud y longitud utilizables, y aquí quedan
            reportadas.
          </p>
          <div className="table-wrap equipo-table">
            <table>
              <thead>
                <tr>
                  <th>Cliente</th>
                  <th>Equipo</th>
                  <th>Serie</th>
                  <th>SKU</th>
                  <th>Toma física</th>
                  <th>Ubicación</th>
                </tr>
              </thead>
              <tbody>
                {sinCoordenadas.map(({ cliente, item }) => (
                  <tr key={item.id}>
                    <td>{cliente}</td>
                    <td>{item.nombre}</td>
                    <td>{item.serie || "Sin serie"}</td>
                    <td>{item.sku}</td>
                    <td>{item.toma_label}</td>
                    <td className="sin-coordenadas">Sin coordenadas</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
      <form className="filters" onSubmit={search}>
        <label>
          Buscar
          <input name="q" defaultValue={query} placeholder="Cliente, serie o SKU" />
        </label>
        <label>
          Toma física
          <select name="toma" defaultValue={toma}>
            {TOMAS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Tipo
          <select name="tipo" defaultValue={tipo}>
            {TIPOS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Ubicación
          <select name="ubicacion" defaultValue={ubicacion}>
            {UBICACIONES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <button className="button" type="submit">
          Buscar
        </button>
      </form>
      <section className="chart-card">
        <h2>Inventario</h2>
        <p className="section-note">
          {piezas.length.toLocaleString("es-HN")} {piezas.length === 1 ? "equipo" : "equipos"} en{" "}
          {(inventario?.grupos.length ?? 0).toLocaleString("es-HN")}{" "}
          {(inventario?.grupos.length ?? 0) === 1 ? "lugar" : "lugares"}. La venta registrada es la del cliente y se
          repite en sus piezas; no se suma.
        </p>
        <div className="table-wrap equipo-table">
          <table>
            <thead>
              <tr>
                <th>Equipo</th>
                <th>Marca</th>
                <th>Modelo</th>
                <th>Serie</th>
                <th>SKU</th>
                <th>Toma física</th>
                <th>Instalación</th>
                <th>Ubicación</th>
              </tr>
            </thead>
            <tbody>
              {inventario?.grupos.map((group) => (
                <Fragment key={group.cliente}>
                  <tr className="client-band">
                    <td colSpan={8}>
                      {group.cliente}
                      <span>
                        {group.equipos.length} {group.equipos.length === 1 ? "equipo" : "equipos"}
                      </span>
                    </td>
                  </tr>
                  {group.equipos.map((item) => (
                    <tr key={item.id} className={item.ubicacion === "Sin coordenadas" ? "row-gap" : undefined}>
                      <td>
                        <strong>{item.nombre}</strong>
                        {item.supervisor ? <span className="perm-help">{item.supervisor}</span> : null}
                      </td>
                      <td>{item.marca}</td>
                      <td>{item.modelo}</td>
                      <td>{item.serie || "Sin serie"}</td>
                      <td>{item.sku}</td>
                      <td>
                        <span className={item.toma === "confirmado" ? "pill pill-ok" : item.toma === "pendiente" ? "pill pill-wait" : "pill"}>
                          {item.toma_label}
                        </span>
                      </td>
                      <td>
                        {fecha(item.fecha_instalacion) || "Sin fecha"}
                        {item.nota_instalacion ? <span className="perm-help">{item.nota_instalacion}</span> : null}
                        {item.fecha_venta ? (
                          <span className="perm-help">
                            Venta {fecha(item.fecha_venta)}
                            {item.venta ? ` · ${lempiras(item.venta)}` : ""}
                          </span>
                        ) : null}
                      </td>
                      <td>
                        {item.ubicacion === "Sin coordenadas" ? (
                          <span className="sin-coordenadas">Sin coordenadas</span>
                        ) : (
                          <>
                            <span>{item.ubicacion}</span>
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => {
                                setFoco(`${item.latitud}|${item.longitud}`)
                                mapaRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
                              }}
                            >
                              Ver en el mapa
                            </button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

export function EquipmentPage() {
  const { can } = useAuth()
  if (!can("clientes.ver") && !can("inventario.ingreso")) return <Navigate to="/" replace />
  return (
    <div className="page report-page">
      <EquipmentBoard />
    </div>
  )
}
