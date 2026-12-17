import { Fragment, useEffect, useMemo, useRef, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api, resolveError } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { ErrorAlert } from "../components/ErrorAlert.tsx"
import type { ErrorAlertValue } from "../components/ErrorAlert.tsx"
import { EquipoMap, type Marca } from "../components/EquipoMap.tsx"
import { ExportBar } from "../components/ExportBar.tsx"
import { Modal } from "../components/Modal.tsx"
import { SortableTh, compareValues, useSortableData, type SortConfig } from "../components/SortableTable.tsx"
import { TableFullscreenContainer } from "../components/TableFullscreenContainer.tsx"
import { downloadExcel, downloadPdf, type Hoja } from "../export.ts"
import type { Cliente } from "../types.ts"

type Pieza = {
  id: number
  cliente_id?: number | null
  cliente_nombre?: string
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

type ClienteResumen = {
  id: number
  codigo: string
  nombre: string
  telefono: string
  rtn: string
  zona: string
  ruta: string
  direccion: string
  punto_nombre: string
  vendedor_nombre: string
  categoria_precio: number
  credito_habilitado: boolean
  limite_credito: string | null
  activo: boolean
}

type ClientePerfil = Cliente & {
  saldo_pendiente: string
  facturas_recientes: {
    id: number
    numero: string
    fecha: string | null
    total: string
    saldo: string
    estado: string
    estado_label: string
    condicion: string
    condicion_label: string
  }[]
  historial: {
    id: number
    tipo: string
    tipo_label: string
    motivo: string
    detalle: string
    creado_en: string
  }[]
}

type Grupo = {
  cliente: string
  cliente_id?: number | null
  cliente_resumen?: ClienteResumen | null
  equipos: Pieza[]
}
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
  return grupos.flatMap((group) =>
    group.equipos.map((item) => ({
      cliente: group.cliente,
      cliente_id: item.cliente_id ?? group.cliente_id ?? null,
      item,
    })),
  )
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
  const [error, setError] = useState<ErrorAlertValue>(null)
  const [aviso, setAviso] = useState("")
  const [perfilClienteId, setPerfilClienteId] = useState<number | null>(null)
  const [perfilData, setPerfilData] = useState<ClientePerfil | null>(null)
  const [perfilLoading, setPerfilLoading] = useState(false)
  const [perfilError, setPerfilError] = useState("")
  const [invSort, setInvSort] = useState<SortConfig<string> | null>(null)
  const mapaRef = useRef<HTMLElement>(null)

  function openClientProfile(clienteId: number) {
    setPerfilClienteId(clienteId)
    setPerfilData(null)
    setPerfilError("")
    setPerfilLoading(true)
    api<ClientePerfil>(`/api/clientes/${clienteId}/perfil/`)
      .then((data) => setPerfilData(data))
      .catch((cause: unknown) =>
        setPerfilError(cause instanceof ApiError ? cause.message : "No se pudo cargar el perfil del cliente."),
      )
      .finally(() => setPerfilLoading(false))
  }

  function requestInvSort(key: string) {
    setInvSort((prev) => {
      if (!prev || prev.key !== key) return { key, direction: "asc" }
      if (prev.direction === "asc") return { key, direction: "desc" }
      return null
    })
  }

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
        if (!cancel) setError(resolveError(cause, "No se pudo leer el equipo."))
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
  const sinCoordenadas = useMemo(
    () => piezas.filter(({ item }) => item.ubicacion === "Sin coordenadas"),
    [piezas],
  )
  const { sortedItems: sortedSinCoordenadas, sortConfig: sinSort, requestSort: sortSin } = useSortableData(
    sinCoordenadas,
    {
      cliente: (row) => row.cliente,
      nombre: (row) => row.item.nombre,
      serie: (row) => row.item.serie || "",
      sku: (row) => row.item.sku,
      toma_label: (row) => row.item.toma_label,
      ubicacion: (row) => row.item.ubicacion,
    },
  )

  const gruposOrdenados = useMemo(() => {
    const grupos = inventario?.grupos ?? []
    if (!invSort) return grupos
    return grupos.map((g) => ({
      ...g,
      equipos: [...g.equipos].sort((a, b) => {
        const va = (a as Record<string, unknown>)[invSort.key]
        const vb = (b as Record<string, unknown>)[invSort.key]
        return compareValues(va, vb, invSort.direction)
      }),
    }))
  }, [inventario, invSort])

  const marcas = useMemo(() => {
    const grouped = new Map<string, Marca>()
    for (const { cliente, cliente_id, item } of piezas) {
      if (!item.latitud || !item.longitud) continue
      const id = `${item.latitud}|${item.longitud}`
      const current = grouped.get(id)
      if (current) {
        current.detalle = `${current.detalle}; ${item.nombre}`
        if (!current.clienteId && cliente_id) current.clienteId = cliente_id
        continue
      }
      grouped.set(id, {
        id,
        lat: Number(item.latitud),
        lon: Number(item.longitud),
        cliente,
        clienteId: cliente_id ?? null,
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
      <ErrorAlert error={error} onDismiss={() => setError(null)} />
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
          <EquipoMap marcas={marcas} foco={foco} onSelectCliente={openClientProfile} />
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
                  <SortableTh label="Cliente" sortKey="cliente" sortConfig={sinSort} onSort={sortSin} />
                  <SortableTh label="Equipo" sortKey="nombre" sortConfig={sinSort} onSort={sortSin} />
                  <SortableTh label="Serie" sortKey="serie" sortConfig={sinSort} onSort={sortSin} />
                  <SortableTh label="SKU" sortKey="sku" sortConfig={sinSort} onSort={sortSin} />
                  <SortableTh label="Toma física" sortKey="toma_label" sortConfig={sinSort} onSort={sortSin} />
                  <SortableTh label="Ubicación" sortKey="ubicacion" sortConfig={sinSort} onSort={sortSin} />
                </tr>
              </thead>
              <tbody>
                {sortedSinCoordenadas.map(({ cliente, cliente_id, item }) => (
                  <tr key={item.id}>
                    <td>
                      {cliente_id ? (
                        <button
                          type="button"
                          className="client-link-btn"
                          onClick={() => openClientProfile(cliente_id)}
                        >
                          {cliente}
                        </button>
                      ) : (
                        cliente
                      )}
                    </td>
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
      <TableFullscreenContainer title="Inventario de Equipo">
        <div className="stack">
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
                <SortableTh label="Equipo" sortKey="nombre" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="Marca" sortKey="marca" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="Modelo" sortKey="modelo" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="Serie" sortKey="serie" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="SKU" sortKey="sku" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="Toma física" sortKey="toma_label" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="Instalación" sortKey="fecha_instalacion" sortConfig={invSort} onSort={requestInvSort} />
                <SortableTh label="Ubicación" sortKey="ubicacion" sortConfig={invSort} onSort={requestInvSort} />
              </tr>
            </thead>
            <tbody>
              {gruposOrdenados.map((group) => (
                <Fragment key={group.cliente}>
                  <tr className="client-band">
                    <td colSpan={8}>
                      {group.cliente_id ? (
                        <button
                          type="button"
                          className="client-link-btn"
                          onClick={() => openClientProfile(group.cliente_id!)}
                        >
                          {group.cliente}
                        </button>
                      ) : (
                        group.cliente
                      )}
                      <span>
                        {group.equipos.length} {group.equipos.length === 1 ? "equipo" : "equipos"}
                      </span>
                      {group.cliente_id ? (
                        <button
                          type="button"
                          className="button button-quiet"
                          style={{ marginLeft: "0.75rem", padding: "0.2rem 0.6rem", fontSize: "0.78rem" }}
                          onClick={() => openClientProfile(group.cliente_id!)}
                        >
                          Ver perfil
                        </button>
                      ) : null}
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
        </div>
      </TableFullscreenContainer>

      <Modal
        open={perfilClienteId !== null}
        onClose={() => setPerfilClienteId(null)}
        title={perfilData ? `Perfil del cliente · ${perfilData.nombre}` : "Perfil del cliente"}
        maxWidthClass="max-w-3xl"
      >
        {perfilLoading ? (
          <p className="muted">Cargando perfil del cliente…</p>
        ) : perfilError ? (
          <p className="notice" role="alert">
            {perfilError}
          </p>
        ) : perfilData ? (
          <div className="stack">
            <div className="stats" style={{ marginBottom: 0 }}>
              <article className="stat">
                <span>Código</span>
                <strong>{perfilData.codigo}</strong>
              </article>
              <article className="stat">
                <span>Saldo pendiente</span>
                <strong>{lempiras(perfilData.saldo_pendiente) || "L 0.00"}</strong>
              </article>
              <article className="stat">
                <span>Crédito</span>
                <strong>
                  {perfilData.credito_habilitado
                    ? `Autorizado (${lempiras(perfilData.limite_credito) || "Sin límite"})`
                    : "Contado"}
                </strong>
              </article>
              <article className="stat">
                <span>Categoría</span>
                <strong>{perfilData.categoria_precio_label || `Cat ${perfilData.categoria_precio ?? 1}`}</strong>
              </article>
            </div>

            <div className="filter-grid" style={{ background: "#f8fafc", padding: "0.75rem", borderRadius: "8px" }}>
              <div>
                <strong>Teléfono:</strong> {perfilData.telefono || "—"}
              </div>
              <div>
                <strong>RTN:</strong> {perfilData.rtn || "—"}
              </div>
              <div>
                <strong>Punto de venta:</strong> {perfilData.punto?.name || "—"}
              </div>
              <div>
                <strong>Zona / Ruta:</strong> {perfilData.zona_label || perfilData.zona || "—"} /{" "}
                {perfilData.ruta_label || perfilData.ruta || "—"}
              </div>
              <div>
                <strong>Día de visita:</strong> {perfilData.dia_ruta_label || "Sin día fijo"}
              </div>
              <div>
                <strong>Vendedor:</strong> {perfilData.vendedor?.full_name || "Sin asignar"}
              </div>
              <div style={{ gridColumn: "1 / -1" }}>
                <strong>Dirección:</strong> {perfilData.direccion || "—"}
                {perfilData.latitud && perfilData.longitud
                  ? ` (${perfilData.latitud}, ${perfilData.longitud})`
                  : ""}
              </div>
              {perfilData.notas ? (
                <div style={{ gridColumn: "1 / -1" }}>
                  <strong>Notas:</strong> {perfilData.notas}
                </div>
              ) : null}
            </div>

            <div>
              <h3 style={{ margin: "0 0 0.4rem", fontSize: "1rem" }}>
                Equipos asignados ({(perfilData.equipos_asignados?.length ?? 0) + (perfilData.equipos?.length ?? 0)})
              </h3>
              {(perfilData.equipos_asignados?.length ?? 0) === 0 && (perfilData.equipos?.length ?? 0) === 0 ? (
                <p className="muted">No hay equipos registrados para este cliente.</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Equipo</th>
                        <th>Tipo</th>
                        <th>Serie</th>
                        <th>SKU</th>
                        <th>Toma física</th>
                        <th>Ubicación</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(perfilData.equipos_asignados ?? []).map((eq) => (
                        <tr key={`asig-${eq.id}`}>
                          <td><strong>{eq.nombre}</strong></td>
                          <td>{eq.tipo_label}</td>
                          <td>{eq.serie || "Sin serie"}</td>
                          <td className="code-mono">{eq.sku}</td>
                          <td>{eq.toma_label}</td>
                          <td>{eq.ubicacion}</td>
                        </tr>
                      ))}
                      {(perfilData.equipos ?? []).map((eq) => (
                        <tr key={`eq-${eq.id}`}>
                          <td><strong>{eq.modelo}</strong></td>
                          <td>Equipo campo</td>
                          <td>{eq.placa || "—"}</td>
                          <td>—</td>
                          <td>{eq.estado}</td>
                          <td>{eq.ubicacion || (eq.latitud && eq.longitud ? `${eq.latitud}, ${eq.longitud}` : "Sin coordenadas")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {perfilData.facturas_recientes && perfilData.facturas_recientes.length > 0 ? (
              <div>
                <h3 style={{ margin: "0 0 0.4rem", fontSize: "1rem" }}>Facturas recientes</h3>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Factura</th>
                        <th>Fecha</th>
                        <th>Condición</th>
                        <th className="num">Total</th>
                        <th className="num">Saldo</th>
                        <th>Estado</th>
                      </tr>
                    </thead>
                    <tbody>
                      {perfilData.facturas_recientes.map((f) => (
                        <tr key={f.id}>
                          <td className="code-mono">{f.numero}</td>
                          <td>{fecha(f.fecha) || "—"}</td>
                          <td>{f.condicion_label}</td>
                          <td className="num">{lempiras(f.total)}</td>
                          <td className="num">{lempiras(f.saldo)}</td>
                          <td>{f.estado_label}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {perfilData.historial && perfilData.historial.length > 0 ? (
              <div>
                <h3 style={{ margin: "0 0 0.4rem", fontSize: "1rem" }}>Historial reciente</h3>
                <ul style={{ margin: 0, paddingLeft: "1.1rem", fontSize: "0.86rem" }}>
                  {perfilData.historial.map((h) => (
                    <li key={h.id}>
                      <strong>{h.tipo_label}:</strong> {h.motivo}
                      {h.detalle ? ` — ${h.detalle}` : ""} ({fecha(h.creado_en.slice(0, 10))})
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        ) : null}
      </Modal>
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
