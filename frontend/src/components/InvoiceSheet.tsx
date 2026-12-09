import { useRef, useState } from "react"
import type { FormEvent } from "react"

import { useAuth } from "../auth/useAuth.ts"

export type Documento = {
  id: number
  codigo: string
  origen?: string
  estado_sincronizacion?: string
  es_documento_fiscal?: boolean
  lleva_cai?: boolean
  mobile_uuid?: string | null
  emitida_local_en?: string | null
  secuencia_local?: number | null
  vehiculo_nombre?: string
  vendedor_nombre?: string
  ruta_label?: string
  fecha: string
  estado: string
  rtn: string
  tipo_fiscal: string
  serie: string
  numero: string
  cai: string
  fecha_limite: string | null
  condicion: string
  forma_pago: string
  exenta: string
  descuento: string
  gravada_15: string
  isv_15: string
  gravada_18: string
  isv_18: string
  total_documento: string
  motivo_anulacion: string
  anulado_en: string | null
  cliente: { id: number; nombre: string; rtn: string; codigo: string }
  punto: { id: number; name: string }
  total: string
  pagado: string
  saldo: string
  lineas: {
    id: number
    codigo_articulo?: string
    producto_nombre: string
    categoria_nombre?: string
    lote: string
    unidad: string
    unidad_medida?: string
    cantidad: string
    unidades?: string
    libras?: string
    acreditado: string
    precio: string
    importe: string
  }[]
  pagos: { id: number; forma: string; monto: string; referencia: string; creado_en: string }[]
  notas: {
    id: number
    codigo: string
    fecha: string
    motivo: string
    total: string
    lineas: { factura_linea_id: number; cantidad: string; importe: string }[]
  }[]
}

const FORMAS: Record<string, string> = {
  efectivo: "Efectivo",
  transferencia: "Transferencia",
  mixto: "Mixto",
  credito: "Crédito",
}

const CONDICIONES: Record<string, string> = {
  contado: "Contado",
  credito: "Crédito",
}

function fecha(value: string | null) {
  if (!value) return ""
  const [year, month, day] = value.slice(0, 10).split("-")
  return `${day}/${month}/${year}`
}

function lempiras(value: string | number) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return String(value)
  return amount.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function cantidad(value: string, unidad: string) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return value
  return `${amount.toLocaleString("es-HN", { maximumFractionDigits: 3 })} ${unidad === "libra" ? "lb" : "und"}`
}

export function InvoiceSheet({
  factura,
  empresa,
  canAct,
  onAnular,
  onAbono,
  onNota,
}: {
  factura: Documento
  empresa: string
  canAct: boolean
  onAnular: (id: number, motivo: string) => Promise<void>
  onAbono: (id: number, forma: string, monto: string, referencia: string) => Promise<void>
  onNota: (id: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) => Promise<void>
}) {
  const { user } = useAuth()
  const [motivo, setMotivo] = useState("")
  const [forma, setForma] = useState("efectivo")
  const [monto, setMonto] = useState("")
  const [referencia, setReferencia] = useState("")
  const [notaMotivo, setNotaMotivo] = useState("")
  const [notaQtys, setNotaQtys] = useState<Record<string, string>>({})
  const sheet = useRef<HTMLElement>(null)
  const abierta = canAct && factura.estado === "vigente"
  const roleCode = user?.role?.code || ""
  const canAnular = factura.estado === "vigente" && (roleCode === "gerencia" || roleCode === "contador")
  const saldo = Number(factura.saldo)

  function imprimir() {
    const node = sheet.current
    if (!node) return
    document.body.classList.add("printing-invoice")
    node.classList.add("is-printing")
    const finish = () => {
      document.body.classList.remove("printing-invoice")
      node.classList.remove("is-printing")
      window.removeEventListener("afterprint", finish)
    }
    window.addEventListener("afterprint", finish)
    window.print()
  }

  function anular(event: FormEvent) {
    event.preventDefault()
    void onAnular(factura.id, motivo)
  }

  function abonar(event: FormEvent) {
    event.preventDefault()
    void onAbono(factura.id, forma, monto, referencia).then(() => {
      setMonto("")
      setReferencia("")
    })
  }

  function acreditar(event: FormEvent) {
    event.preventDefault()
    const lineas = factura.lineas
      .filter((line) => Number(notaQtys[String(line.id)] || "0") > 0)
      .map((line) => ({ factura_linea_id: line.id, cantidad: notaQtys[String(line.id)] }))
    void onNota(factura.id, notaMotivo, lineas).then(() => {
      setNotaMotivo("")
      setNotaQtys({})
    })
  }

  return (
    <article ref={sheet} className={factura.estado === "anulada" ? "invoice-sheet void" : "invoice-sheet"}>
      <p className="invoice-print">
        <button type="button" className="button button-quiet" onClick={imprimir}>
          Imprimir
        </button>
      </p>
      <div className="invoice-brand-bar">
        <img src="/logos/deposito-olanchito.jpg" alt="Depósito Olanchito" className="invoice-logo-main" />
        <div className="invoice-brand-partners">
          <img src="/logos/pollo-rey.jpg" alt="Pollo Rey" />
          <img src="/logos/toledo.jpg" alt="Toledo" />
        </div>
      </div>
      <header className="invoice-top">
        <div>
          <p className="invoice-brand">{empresa}</p>
          <p>{factura.punto.name}</p>
          <p>
            {factura.cliente.codigo} · {factura.cliente.nombre}
          </p>
          <p>RTN {factura.rtn || factura.cliente.rtn || "consumidor final"}</p>
        </div>
        <div className="invoice-meta">
          <p className="invoice-code">{factura.numero ? `${factura.serie}-${factura.numero}` : factura.codigo}</p>
          <p>{fecha(factura.fecha)}</p>
          <p>
            {CONDICIONES[factura.condicion] ?? factura.condicion} · {FORMAS[factura.forma_pago] ?? factura.forma_pago}
          </p>
          <p>{factura.estado === "anulada" ? "Anulada" : "Vigente"}</p>
        </div>
      </header>
      {factura.origen === "android" ? (
        <div className="actions" style={{ marginBottom: "0.6rem" }}>
          <span className="badge-pill badge-info">Origen: Android (Ruta)</span>
          <span
            className={
              factura.estado_sincronizacion === "sincronizada"
                ? "badge-pill badge-ok"
                : "badge-pill badge-warn"
            }
          >
            Sync: {factura.estado_sincronizacion || "sincronizada"}
          </span>
          {factura.vehiculo_nombre ? <span className="badge-pill badge-muted">{factura.vehiculo_nombre}</span> : null}
          {factura.vendedor_nombre ? <span className="badge-pill badge-muted">Vendedor: {factura.vendedor_nombre}</span> : null}
          {factura.ruta_label ? <span className="badge-pill badge-muted">Ruta: {factura.ruta_label}</span> : null}
          {factura.secuencia_local ? <span className="badge-pill badge-muted">Seq #{factura.secuencia_local}</span> : null}
        </div>
      ) : null}
      {factura.serie || factura.lleva_cai ? (
        <p className="perm-help">
          <span className="badge-pill badge-ok" style={{ marginRight: "0.4rem" }}>Factura fiscal con CAI</span>
          {factura.tipo_fiscal || "FACTURA"} · CAI {factura.cai} · emitir hasta {fecha(factura.fecha_limite)} · control interno{" "}
          {factura.codigo}
        </p>
      ) : (
        <p className="perm-help">
          <span className="badge-pill badge-muted" style={{ marginRight: "0.4rem" }}>Comprobante interno (sin CAI)</span>
          Documento operativo {factura.codigo}. Emitido sin correlativo fiscal CAI.
        </p>
      )}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Código</th>
              <th className="money">Cantidad</th>
              <th>UM</th>
              <th className="money">Libras</th>
              <th>Descripción</th>
              <th className="money">Precio unit.</th>
              <th className="money">Importe</th>
            </tr>
          </thead>
          <tbody>
            {factura.lineas.map((line) => {
              const um = line.unidad_medida || (line.unidad === "libra" ? "LB" : "UN")
              const librasNum = Number(line.libras ?? (line.unidad === "libra" ? line.cantidad : 0))
              return (
                <tr key={line.id}>
                  <td className="code-mono">{line.codigo_articulo || ""}</td>
                  <td className="money">{Number(line.cantidad).toLocaleString("es-HN", { maximumFractionDigits: 3 })}</td>
                  <td>{um}</td>
                  <td className="money">
                    {librasNum > 0 ? librasNum.toLocaleString("es-HN", { maximumFractionDigits: 3 }) : ""}
                  </td>
                  <td>
                    {line.producto_nombre}
                    {line.categoria_nombre ? <span className="perm-help"> · {line.categoria_nombre}</span> : null}
                    {line.lote ? <span className="perm-help"> · Lote {line.lote}</span> : null}
                    {Number(line.acreditado) > 0 ? (
                      <span className="perm-help">Acreditado {cantidad(line.acreditado, line.unidad)}</span>
                    ) : null}
                  </td>
                  <td className="money">{lempiras(line.precio)}</td>
                  <td className="money">{lempiras(line.importe)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <dl className="tax-grid">
        <div>
          <dt>Exenta</dt>
          <dd>{lempiras(factura.exenta)}</dd>
        </div>
        <div>
          <dt>Descuento</dt>
          <dd>{lempiras(factura.descuento)}</dd>
        </div>
        <div>
          <dt>Gravada 15%</dt>
          <dd>{lempiras(factura.gravada_15)}</dd>
        </div>
        <div>
          <dt>ISV 15%</dt>
          <dd>{lempiras(factura.isv_15)}</dd>
        </div>
        <div>
          <dt>Gravada 18%</dt>
          <dd>{lempiras(factura.gravada_18)}</dd>
        </div>
        <div>
          <dt>ISV 18%</dt>
          <dd>{lempiras(factura.isv_18)}</dd>
        </div>
      </dl>
      <p className="invoice-total">Total {lempiras(factura.total_documento)}</p>
      {factura.notas.map((nota) => (
        <p key={nota.id} className="perm-help">
          {nota.codigo} · {fecha(nota.fecha)} · {nota.motivo} · {lempiras(nota.total)}
        </p>
      ))}
      {factura.pagos.map((pago) => (
        <p key={pago.id}>
          {FORMAS[pago.forma] ?? pago.forma} {lempiras(pago.monto)}
          {pago.referencia ? ` · ${pago.referencia}` : ""} · {fecha(pago.creado_en)}
        </p>
      ))}
      <p className="invoice-total">Cobrado {lempiras(factura.pagado)} · Saldo {lempiras(factura.saldo)}</p>
      {factura.estado === "anulada" ? (
        <p className="notice">
          Anulada {fecha(factura.anulado_en)}. {factura.motivo_anulacion}
        </p>
      ) : null}
      {abierta && saldo > 0 ? (
        <form className="invoice-actions" onSubmit={abonar}>
          <h3>Abono</h3>
          <label>
            Forma
            <select value={forma} onChange={(event) => setForma(event.target.value)}>
              <option value="efectivo">Efectivo</option>
              <option value="transferencia">Transferencia</option>
            </select>
          </label>
          <label>
            Monto
            <input className="count-input" inputMode="decimal" value={monto} onChange={(event) => setMonto(event.target.value)} />
          </label>
          <label>
            Referencia
            <input value={referencia} onChange={(event) => setReferencia(event.target.value)} />
          </label>
          <button type="submit" className="button">
            Abonar
          </button>
        </form>
      ) : null}
      {abierta && saldo > 0 ? (
        <form className="invoice-actions" onSubmit={acreditar}>
          <h3>Nota de crédito</h3>
          <p className="perm-help">Devuelve cantidad a lo pendiente y baja el saldo. No puede dejar la factura por debajo de lo cobrado.</p>
          {factura.lineas.map((line) => (
            <label key={line.id}>
              {line.producto_nombre}
              <input
                className="count-input"
                inputMode="decimal"
                aria-label={`Acreditar ${line.producto_nombre}`}
                value={notaQtys[String(line.id)] ?? ""}
                onChange={(event) => setNotaQtys((current) => ({ ...current, [String(line.id)]: event.target.value }))}
              />
            </label>
          ))}
          <label>
            Motivo
            <input value={notaMotivo} onChange={(event) => setNotaMotivo(event.target.value)} />
          </label>
          <button type="submit" className="button button-quiet">
            Emitir nota
          </button>
        </form>
      ) : null}
      {canAnular ? (
        <form className="invoice-actions" onSubmit={anular}>
          <h3>Anular factura (solo Gerencia / Contabilidad)</h3>
          <label>
            Motivo obligatorio *
            <input
              value={motivo}
              onChange={(event) => setMotivo(event.target.value)}
              placeholder="Indica el motivo de la anulación (mínimo 5 caracteres)…"
              minLength={5}
              required
            />
          </label>
          <button type="submit" className="button button-quiet" disabled={motivo.trim().length < 5}>
            Anular factura
          </button>
        </form>
      ) : null}
    </article>
  )
}
