import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api, downloadAuthorized } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { AccountingPeriodsPanel } from "../components/AccountingPeriodsPanel.tsx"
import { CatalogoReglasPanel } from "../components/CatalogoReglasPanel.tsx"
import { ContabilidadFinancieraPanel } from "../components/ContabilidadFinancieraPanel.tsx"
import { ExportBar } from "../components/ExportBar.tsx"
import { KardexValorizadoPanel } from "../components/KardexValorizadoPanel.tsx"
import { downloadExcel, downloadPdf, type Hoja } from "../export.ts"
import type { CierreDiario, DocumentoVenta, LibroResumen, Page, ReporteMensual } from "../types.ts"

const moneyFormat = new Intl.NumberFormat("es-HN", { style: "currency", currency: "HNL" })

function lempiras(value: string) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return value
  return moneyFormat.format(amount)
}

function dinero(value: string) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return value
  return amount.toLocaleString("es-HN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function matriz(nombre: string, months: string[], rows: { nombre: string; meses: string[]; total: string }[]): Hoja {
  return {
    nombre,
    columnasMonto: [...months.map((_, index) => index + 1), months.length + 1],
    filas: [
      ["Nombre", ...months, "Total"],
      ...rows.map((row) => [row.nombre, ...row.meses.map((amount) => Number(amount)), Number(row.total)]),
    ],
  }
}

function fecha(value: string | null) {
  if (!value) return ""
  const [year, month, day] = value.slice(0, 10).split("-")
  return `${day}/${month}/${year}`
}

function MonthTable({
  caption,
  rows,
  months,
}: {
  caption: string
  rows: { id: number; nombre: string; meses: string[]; total: string }[]
  months: string[]
}) {
  return (
    <div className="table-wrap">
      <table>
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th>Nombre</th>
            {months.map((month) => (
              <th key={month} className="money">
                {month}
              </th>
            ))}
            <th className="money">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>{row.nombre}</td>
              {row.meses.map((amount, index) => (
                <td key={`${row.id}-${months[index]}`} className="money">
                  {lempiras(amount)}
                </td>
              ))}
              <td className="money">{lempiras(row.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function BooksPage() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code || ""
  const canSeeKardex = roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador" || roleCode === "chequeo"
  const [resumen, setResumen] = useState<LibroResumen | null>(null)
  const [page, setPage] = useState<Page<DocumentoVenta> | null>(null)
  const [pageNumber, setPageNumber] = useState(1)
  const [query, setQuery] = useState("")
  const [caja, setCaja] = useState("")
  const [condicion, setCondicion] = useState("")
  const [estado, setEstado] = useState("")
  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [orden, setOrden] = useState<"reciente" | "antigua">("reciente")
  const [proveedores, setProveedores] = useState<ReporteMensual | null>(null)
  const [vendedores, setVendedores] = useState<ReporteMensual | null>(null)
  const [cierres, setCierres] = useState<{ total: string; cierres: CierreDiario[] } | null>(null)
  const [section, setSection] = useState<
    | "ventas"
    | "compras"
    | "canales"
    | "cierres"
    | "kardex"
    | "periodos"
    | "bitacora"
    | "catalogo"
    | "reglas"
    | "diario"
    | "mayor"
    | "balanza"
    | "resultados"
    | "balance"
    | "ventas_sar"
    | "compras_sar"
  >("ventas")
  const [error, setError] = useState("")
  const [aviso, setAviso] = useState("")
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!can("contabilidad.libros")) return
    let cancel = false
    Promise.all([
      api<LibroResumen>("/api/libros/resumen/"),
      api<ReporteMensual>("/api/libros/proveedores/"),
      api<ReporteMensual>("/api/libros/vendedores/"),
      api<{ total: string; cierres: CierreDiario[] }>("/api/libros/cierres/"),
    ])
      .then(([summary, suppliers, sellers, closings]) => {
        if (cancel) return
        setResumen(summary)
        setProveedores(suppliers)
        setVendedores(sellers)
        setCierres(closings)
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudieron abrir los libros.")
      })
    return () => {
      cancel = true
    }
  }, [can])

  useEffect(() => {
    if (!can("contabilidad.libros")) return
    let cancel = false
    const params = new URLSearchParams({ page: String(pageNumber) })
    if (query.trim()) params.set("q", query.trim())
    if (caja) params.set("caja", caja)
    if (condicion) params.set("condicion", condicion)
    if (estado) params.set("estado", estado)
    if (desde) params.set("desde", desde)
    if (hasta) params.set("hasta", hasta)
    if (orden) params.set("orden", orden)
    api<Page<DocumentoVenta>>(`/api/libros/documentos/?${params.toString()}`)
      .then((next) => {
        if (!cancel) setPage(next)
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudo leer el libro de ventas.")
      })
    return () => {
      cancel = true
    }
  }, [can, pageNumber, query, caja, condicion, estado, desde, hasta, orden])

  if (!can("contabilidad.libros")) return <Navigate to="/" replace />

  function hojasActivas(): Hoja[] {
    if (section === "ventas" && resumen) {
      return [
        {
          nombre: "Resumen",
          filas: [
            ["Concepto", "Valor"],
            ["Razón social", resumen.razon_social],
            ["Desde", fecha(resumen.desde)],
            ["Hasta", fecha(resumen.hasta)],
            ["Ventas netas", dinero(resumen.ventas_netas)],
            ["Vigentes", resumen.vigentes],
            ["Anulados", resumen.anulados],
            ["Exentas", dinero(resumen.exentas)],
            ["ISV 15%", dinero(resumen.isv_15)],
            ["Contado", dinero(resumen.contado.total)],
            ["Crédito", dinero(resumen.credito.total)],
            ["Nota", "Cada documento del libro va en el Excel."],
          ],
        },
      ]
    }
    if (section === "compras" && proveedores?.proveedores) return [matriz("Compras", proveedores.meses, proveedores.proveedores)]
    if (section === "canales" && vendedores?.vendedores) return [matriz("Canales", vendedores.meses, vendedores.vendedores)]
    if (section === "cierres" && cierres) {
      return [
        {
          nombre: "Cierres",
          columnasMonto: [3, 4, 5, 6],
          filas: [
            ["Fecha", "Cierre", "Facturas", "Libre", "Gravada", "Impuesto", "Total"],
            ...cierres.cierres.map((closing) => [
              fecha(closing.fecha),
              closing.numero ?? closing.concepto,
              `${closing.factura_desde}–${closing.factura_hasta}`,
              Number(closing.venta_libre),
              Number(closing.venta_gravada),
              Number(closing.impuesto),
              Number(closing.total),
            ]),
            ["", "", "", "", "", "Total de cierres", Number(cierres.total)],
          ],
        },
      ]
    }
    return []
  }

  const titulos: Record<string, string> = {
    ventas: "Libro de ventas",
    compras: "Compras por proveedor",
    canales: "Ventas por canal",
    cierres: "Cierres diarios",
    kardex: "Kárdex valorizado",
    periodos: "Cierres de períodos",
    bitacora: "Trazabilidad y auditoría",
    catalogo: "Catálogo de cuentas",
    reglas: "Reglas de contabilización",
    diario: "Libro Diario",
    mayor: "Libro Mayor",
    balanza: "Balanza de Comprobación",
    resultados: "Estado de Resultados",
    balance: "Balance General",
    ventas_sar: "Libro de Ventas Fiscal (SAR)",
    compras_sar: "Libro de Compras Fiscal (SAR)",
  }

  async function excel() {
    setAviso("")
    if (section === "ventas") {
      setBusy(true)
      const params = new URLSearchParams()
      if (query.trim()) params.set("q", query.trim())
      if (caja) params.set("caja", caja)
      if (condicion) params.set("condicion", condicion)
      if (estado) params.set("estado", estado)
      if (desde) params.set("desde", desde)
      if (hasta) params.set("hasta", hasta)
      if (orden) params.set("orden", orden)
      const suffix = params.toString() ? `?${params.toString()}` : ""
      try {
        await downloadAuthorized(`/api/libros/documentos/excel/${suffix}`, "libro-ventas.xlsx")
      } catch (cause) {
        setError(cause instanceof ApiError ? cause.message : "No se pudo exportar el libro.")
      } finally {
        setBusy(false)
      }
      return
    }
    const hojas = hojasActivas()
    if (hojas.length === 0) return
    const archivo = section === "compras" ? "compras" : section === "canales" ? "canales" : "cierres"
    void downloadExcel(archivo, hojas, {
      titulo: titulos[section],
      subtitulo: resumen
        ? `${resumen.razon_social}${resumen.desde && resumen.hasta ? ` · ${fecha(resumen.desde)} al ${fecha(resumen.hasta)}` : ""}.`
        : "Depósito Olanchito",
    }).catch(() => setAviso("No se pudo crear el Excel."))
  }

  function pdf() {
    const hojas = hojasActivas()
    if (hojas.length === 0) return
    const abierto = downloadPdf(
      `${section}.pdf`,
      titulos[section],
      resumen ? `${resumen.razon_social}${resumen.desde && resumen.hasta ? ` · ${fecha(resumen.desde)} al ${fecha(resumen.hasta)}` : ""}.` : "Depósito Olanchito",
      hojas,
    )
    setAviso(abierto ? "" : "El navegador bloqueó la ventana del PDF. Permite ventanas emergentes e inténtalo de nuevo.")
  }

  function search(event: FormEvent) {
    event.preventDefault()
    const form = new FormData(event.currentTarget as HTMLFormElement)
    setQuery(String(form.get("q") ?? ""))
    setCaja(String(form.get("caja") ?? ""))
    setCondicion(String(form.get("condicion") ?? ""))
    setEstado(String(form.get("estado") ?? ""))
    setDesde(String(form.get("desde") ?? ""))
    setHasta(String(form.get("hasta") ?? ""))
    setOrden((String(form.get("orden") ?? "reciente") as "reciente" | "antigua"))
    setPageNumber(1)
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Contabilidad</p>
          <h1>Contabilidad</h1>
          <p className="lede">
            {resumen?.razon_social || "Depósito"}
            {resumen?.desde && resumen.hasta ? ` · ${fecha(resumen.desde)} al ${fecha(resumen.hasta)}` : ""}.
          </p>
        </div>
      </header>
      <nav className="account-tabs" aria-label="Libros contables">
        <button type="button" className={section === "ventas" ? "active" : ""} onClick={() => setSection("ventas")}>
          Libro de ventas
        </button>
        <button type="button" className={section === "compras" ? "active" : ""} onClick={() => setSection("compras")}>
          Compras
        </button>
        <button type="button" className={section === "canales" ? "active" : ""} onClick={() => setSection("canales")}>
          Canales
        </button>
        <button type="button" className={section === "cierres" ? "active" : ""} onClick={() => setSection("cierres")}>
          Cierres diarios
        </button>
        {canSeeKardex ? (
          <button type="button" className={section === "kardex" ? "active" : ""} onClick={() => setSection("kardex")}>
            Kárdex Valorizado
          </button>
        ) : null}
        <button type="button" className={section === "periodos" ? "active" : ""} onClick={() => setSection("periodos")}>
          Cierres de períodos
        </button>
        <button type="button" className={section === "bitacora" ? "active" : ""} onClick={() => setSection("bitacora")}>
          Trazabilidad / Auditoría
        </button>
        {canSeeKardex ? (
          <>
            <button type="button" className={section === "catalogo" ? "active" : ""} onClick={() => setSection("catalogo")}>
              Catálogo de Cuentas
            </button>
            <button type="button" className={section === "reglas" ? "active" : ""} onClick={() => setSection("reglas")}>
              Reglas Contables
            </button>
            <button type="button" className={section === "diario" ? "active" : ""} onClick={() => setSection("diario")}>
              Libro Diario
            </button>
            <button type="button" className={section === "mayor" ? "active" : ""} onClick={() => setSection("mayor")}>
              Libro Mayor
            </button>
            <button type="button" className={section === "balanza" ? "active" : ""} onClick={() => setSection("balanza")}>
              Balanza
            </button>
            <button type="button" className={section === "resultados" ? "active" : ""} onClick={() => setSection("resultados")}>
              Estado de Resultados
            </button>
            <button type="button" className={section === "balance" ? "active" : ""} onClick={() => setSection("balance")}>
              Balance General
            </button>
            <button type="button" className={section === "ventas_sar" ? "active" : ""} onClick={() => setSection("ventas_sar")}>
              Ventas SAR
            </button>
            <button type="button" className={section === "compras_sar" ? "active" : ""} onClick={() => setSection("compras_sar")}>
              Compras SAR
            </button>
          </>
        ) : null}
      </nav>
      {section === "kardex" && canSeeKardex ? (
        <KardexValorizadoPanel />
      ) : section === "periodos" ? (
        <AccountingPeriodsPanel mode="periodos" />
      ) : section === "bitacora" ? (
        <AccountingPeriodsPanel mode="bitacora" />
      ) : section === "catalogo" && canSeeKardex ? (
        <CatalogoReglasPanel mode="catalogo" />
      ) : section === "reglas" && canSeeKardex ? (
        <CatalogoReglasPanel mode="reglas" />
      ) : (section === "diario" ||
          section === "mayor" ||
          section === "balanza" ||
          section === "resultados" ||
          section === "balance" ||
          section === "ventas_sar" ||
          section === "compras_sar") &&
        canSeeKardex ? (
        <ContabilidadFinancieraPanel mode={section} razonSocial={resumen?.razon_social || "Depósito Olanchito"} />
      ) : null}
      {section === "ventas" || section === "compras" || section === "canales" || section === "cierres" ? (
        <div className="report-tools">
          <ExportBar excel={() => void excel()} pdf={pdf} busy={busy} />
        </div>
      ) : null}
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
      {section === "ventas" && resumen ? (
        <section className="stats">
          <article className="stat">
            <span>Ventas netas</span>
            <strong>{lempiras(resumen.ventas_netas)}</strong>
          </article>
          <article className="stat">
            <span>Vigentes</span>
            <strong>{resumen.vigentes.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Anulados</span>
            <strong>{resumen.anulados.toLocaleString("es-HN")}</strong>
          </article>
          <article className="stat">
            <span>Exentas</span>
            <strong>{lempiras(resumen.exentas)}</strong>
          </article>
          <article className="stat">
            <span>ISV 15%</span>
            <strong>{lempiras(resumen.isv_15)}</strong>
          </article>
          <article className="stat">
            <span>A crédito</span>
            <strong>{lempiras(resumen.credito.total)}</strong>
          </article>
        </section>
      ) : null}
      {section === "ventas" ? (
      <>
      <form className="filters" onSubmit={search}>
        <label>
          Buscar
          <input name="q" placeholder="Cliente, RTN o número" defaultValue={query} />
        </label>
        <label>
          Caja
          <select name="caja" defaultValue={caja}>
            <option value="">Todas</option>
            {(resumen?.cajas ?? []).map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <label>
          Condición
          <select name="condicion" defaultValue={condicion}>
            <option value="">Todas</option>
            <option value="CONTADO">Contado</option>
            <option value="CREDITO">Crédito</option>
          </select>
        </label>
        <label>
          Estado
          <select name="estado" defaultValue={estado}>
            <option value="">Todos</option>
            <option value="VIGENTE">Vigente</option>
            <option value="ANULADO">Anulado</option>
          </select>
        </label>
        <label>
          Desde
          <input type="date" name="desde" defaultValue={desde} />
        </label>
        <label>
          Hasta
          <input type="date" name="hasta" defaultValue={hasta} />
        </label>
        <label>
          Orden
          <select name="orden" defaultValue={orden}>
            <option value="reciente">Fecha más reciente</option>
            <option value="antigua">Fecha más antigua</option>
          </select>
        </label>
        <button type="submit" className="button">
          Buscar
        </button>
      </form>
      <div className="table-wrap">
        <table>
          <caption>{page ? `${page.count.toLocaleString("es-HN")} documentos` : "Documentos"}</caption>
          <thead>
            <tr>
              <th>Fecha</th>
              <th>Documento</th>
              <th>Cliente</th>
              <th>Condición</th>
              <th className="money">Total</th>
              <th>Estado</th>
            </tr>
          </thead>
          <tbody>
            {(page?.results ?? []).map((document) => (
              <tr key={document.id} className={document.estado === "ANULADO" ? "void" : undefined}>
                <td>{fecha(document.fecha)}</td>
                <td>
                  <strong>
                    {document.tipo} {document.numero}
                  </strong>
                  <span className="perm-help">
                    {document.caja} · {document.serie}
                  </span>
                </td>
                <td>
                  {document.cliente}
                  {document.rtn ? <span className="perm-help">RTN {document.rtn}</span> : null}
                </td>
                <td>{document.condicion === "CREDITO" ? "Crédito" : "Contado"}</td>
                <td className="money">{lempiras(document.total)}</td>
                <td>{document.estado === "ANULADO" ? "Anulado" : "Vigente"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {page && page.count > 25 ? (
        <div className="toolbar">
          <button
            type="button"
            className="button button-quiet"
            disabled={!page.previous}
            onClick={() => setPageNumber((current) => Math.max(1, current - 1))}
          >
            Anterior
          </button>
          <button
            type="button"
            className="button button-quiet"
            disabled={!page.next}
            onClick={() => setPageNumber((current) => current + 1)}
          >
            Siguiente
          </button>
        </div>
      ) : null}
      </>
      ) : null}
      {section === "compras" && proveedores?.proveedores && proveedores.proveedores.length > 0 ? (
        <MonthTable caption="Compras por proveedor" rows={proveedores.proveedores} months={proveedores.meses} />
      ) : null}
      {section === "canales" && vendedores?.vendedores && vendedores.vendedores.length > 0 ? (
        <MonthTable caption="Ventas por canal" rows={vendedores.vendedores} months={vendedores.meses} />
      ) : null}
      {section === "cierres" && cierres && cierres.cierres.length > 0 ? (
        <>
          <p className="section-note">Total de cierres {lempiras(cierres.total)}</p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Cierre</th>
                  <th>Facturas</th>
                  <th className="money">Libre</th>
                  <th className="money">Gravada</th>
                  <th className="money">Impuesto</th>
                  <th className="money">Total</th>
                </tr>
              </thead>
              <tbody>
                {cierres.cierres.map((closing) => (
                  <tr key={closing.id}>
                    <td>{fecha(closing.fecha)}</td>
                    <td>{closing.numero ?? closing.concepto}</td>
                    <td>
                      {closing.factura_desde}–{closing.factura_hasta}
                    </td>
                    <td className="money">{lempiras(closing.venta_libre)}</td>
                    <td className="money">{lempiras(closing.venta_gravada)}</td>
                    <td className="money">{lempiras(closing.impuesto)}</td>
                    <td className="money">{lempiras(closing.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </div>
  )
}
