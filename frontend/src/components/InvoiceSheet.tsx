import { useRef, useState } from "react"
import type { FormEvent } from "react"

import { useAuth } from "../auth/useAuth.ts"
import { numeroALetrasLempiras } from "../money.ts"
import { AnularCompensarModal, type AnularCompensarPayload } from "./AnularCompensarModal.tsx"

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
  fecha_vencimiento?: string | null
  estado: string
  rtn: string
  tipo_fiscal: string
  serie: string
  numero: string
  cai: string
  fecha_limite: string | null
  rango_desde?: string
  rango_hasta?: string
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
  cliente: {
    id: number
    nombre: string
    rtn: string
    codigo: string
    direccion?: string
    telefono?: string
    zona?: string
  }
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
    precio_base?: string
    descuento?: string
    tasa_impuesto?: string
    base_imponible?: string
    impuesto_monto?: string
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

function fecha(value: string | null | undefined) {
  if (!value) return "—"
  const [year, month, day] = value.slice(0, 10).split("-")
  return `${day}/${month}/${year}`
}

function lempiras(value: string | number | null | undefined) {
  const amount = Number(value ?? 0)
  if (Number.isNaN(amount)) return String(value ?? "0.00")
  return amount.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function num2(value: string | number | null | undefined) {
  const amount = Number(value ?? 0)
  if (Number.isNaN(amount)) return "0.00"
  return amount.toLocaleString("es-HN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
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
  onAnular: (id: number, payload: AnularCompensarPayload) => Promise<void>
  onAbono: (id: number, forma: string, monto: string, referencia: string) => Promise<void>
  onNota: (id: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) => Promise<void>
}) {
  const { user } = useAuth()
  const [showAnularModal, setShowAnularModal] = useState(false)
  const [anularBusy, setAnularBusy] = useState(false)
  const [forma, setForma] = useState("efectivo")
  const [monto, setMonto] = useState("")
  const [referencia, setReferencia] = useState("")
  const [notaMotivo, setNotaMotivo] = useState("")
  const [notaQtys, setNotaQtys] = useState<Record<string, string>>({})
  const sheet = useRef<HTMLElement>(null)

  const abierta = canAct && factura.estado === "vigente"
  const roleCode = user?.role?.code || ""
  const canAnular = factura.estado === "vigente" && (roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador")
  const saldo = Number(factura.saldo)

  // Separación estricta entre Factura Fiscal (con CAI) y Comprobante Interno (sin CAI)
  const esFiscal = Boolean(factura.lleva_cai || (factura.cai && factura.serie && factura.numero))
  const tituloDocumento = esFiscal ? "FACTURA" : "NOTA DE VENTA / COMPROBANTE INTERNO"
  const correlativoDocumento = esFiscal && factura.numero ? `${factura.serie}-${factura.numero}` : factura.codigo
  const rtnCliente = (factura.rtn || factura.cliente.rtn || "").trim() || "00000000000000 (Consumidor Final)"
  const emisorNombre = empresa || "Depósito Olanchito · Distribuidora Pollo Rey"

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

  async function handleAnularConfirm(payload: AnularCompensarPayload) {
    setAnularBusy(true)
    try {
      await onAnular(factura.id, payload)
      setShowAnularModal(false)
    } finally {
      setAnularBusy(false)
    }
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
          Imprimir ({esFiscal ? "Factura" : "Comprobante"})
        </button>
      </p>

      {/* Cabecera en 2 columnas */}
      <header className="doc-sheet-header">
        <div className="doc-issuer-box">
          <div className="doc-issuer-top">
            <img src="/logos/deposito-olanchito.jpg" alt="Depósito Olanchito" className="doc-logo" />
            <div>
              <strong style={{ fontSize: "1.05rem", color: "#10284a" }}>{emisorNombre}</strong>
              {esFiscal ? (
                <div style={{ fontSize: "0.8rem", color: "#475569" }}>
                  <div>RTN Emisor: 0801-9000-000000 · Olanchito, Yoro, Honduras</div>
                  <div>Tel: +504 2446-0000 · Correo: facturacion@depositoolanchito.hn</div>
                </div>
              ) : (
                <div style={{ fontSize: "0.8rem", color: "#475569" }}>
                  Punto de venta: {factura.punto.name} · Documento operativo interno
                </div>
              )}
            </div>
          </div>

          <div className="doc-client-box">
            <div>
              <strong>Cliente:</strong> {factura.cliente.codigo} · {factura.cliente.nombre}
            </div>
            <div>
              <strong>RTN:</strong> {esFiscal ? rtnCliente : factura.cliente.rtn || "Consumidor Final"}
            </div>
            <div>
              <strong>Dirección:</strong> {factura.cliente.direccion || "Olanchito, Yoro"}
              {factura.cliente.zona ? ` (${factura.cliente.zona})` : ""}
            </div>
            <div>
              <strong>Punto / Ruta:</strong> {factura.punto.name}
              {factura.ruta_label ? ` · ${factura.ruta_label}` : ""}
              {factura.cliente.telefono ? ` · Tel: ${factura.cliente.telefono}` : ""}
            </div>
          </div>
        </div>

        <div className="doc-meta-box">
          <div>
            <div className="doc-title-badge">{tituloDocumento}</div>
            <div className="doc-correlativo">N° {correlativoDocumento}</div>
          </div>
          {esFiscal ? (
            <div style={{ fontSize: "0.78rem", wordBreak: "break-all" }}>
              <strong>CAI:</strong> {factura.cai}
            </div>
          ) : null}
          <div>
            <div>
              <strong>Fecha de emisión:</strong> {fecha(factura.fecha)}
            </div>
            {factura.condicion === "credito" && factura.fecha_vencimiento ? (
              <div>
                <strong>Fecha de vencimiento:</strong> {fecha(factura.fecha_vencimiento)}
              </div>
            ) : null}
            <div>
              <strong>Condición:</strong> {CONDICIONES[factura.condicion] ?? factura.condicion} ·{" "}
              {FORMAS[factura.forma_pago] ?? factura.forma_pago}
            </div>
            <div>
              <strong>Estado:</strong>{" "}
              <span className={factura.estado === "anulada" ? "badge-pill badge-danger" : "badge-pill badge-ok"}>
                {factura.estado === "anulada" ? "Anulada" : "Vigente"}
              </span>
            </div>
          </div>
        </div>
      </header>

      {/* Franja normativa SAR únicamente si es Factura Fiscal con CAI */}
      {esFiscal ? (
        <div className="doc-sar-strip">
          <span>
            <strong>Punto de emisión:</strong> {factura.punto.name} ({factura.serie})
          </span>
          <span>
            <strong>Fecha límite de emisión:</strong> {fecha(factura.fecha_limite)}
          </span>
          {factura.rango_desde && factura.rango_hasta ? (
            <span>
              <strong>Rango autorizado:</strong> Del {factura.rango_desde} al {factura.rango_hasta}
            </span>
          ) : null}
          <span>
            <strong>Ref. interna:</strong> {factura.codigo}
          </span>
        </div>
      ) : null}

      {factura.origen === "android" ? (
        <div className="actions invoice-actions" style={{ marginBottom: "0.6rem" }}>
          <span className="badge-pill badge-info">Origen: Android (Ruta)</span>
          {factura.vehiculo_nombre ? <span className="badge-pill badge-muted">{factura.vehiculo_nombre}</span> : null}
          {factura.vendedor_nombre ? <span className="badge-pill badge-muted">Vendedor: {factura.vendedor_nombre}</span> : null}
        </div>
      ) : null}

      {/* Tabla de detalle con columnas netas */}
      <div className="table-wrap">
        <table className="doc-detail-table">
          <thead>
            <tr>
              <th>Código</th>
              <th className="money">Cant.</th>
              <th>UM</th>
              <th className="money">Libras</th>
              <th>Descripción</th>
              <th className="money">P. Unit.</th>
              <th className="money">V. Exentas</th>
              <th className="money">Descuento</th>
              <th className="money">V. Exonerada</th>
              <th className="money">V. Gravadas</th>
            </tr>
          </thead>
          <tbody>
            {(factura.lineas ?? []).map((line) => {
              const um = line.unidad_medida || (line.unidad === "libra" ? "LB" : "UN")
              const librasNum = Number(line.libras ?? (line.unidad === "libra" ? line.cantidad : 0))
              const cantNum = Number(line.cantidad)
              const precioNum = Number(line.precio)
              const precioBaseNum = line.precio_base !== undefined ? Number(line.precio_base) : precioNum
              const tieneRebajaNivel = precioBaseNum > precioNum
              const pUnitMostrar = tieneRebajaNivel ? precioBaseNum : precioNum
              const descExplicit = Number(line.descuento ?? 0)
              const descRebaja = tieneRebajaNivel
                ? Math.round((precioBaseNum - precioNum) * cantNum * 100) / 100
                : 0
              const descMostrar = Math.round((descExplicit + descRebaja) * 100) / 100
              const impTotal = Number(line.importe)
              const brutoSinIsv = Math.round((cantNum * precioNum - descExplicit) * 100) / 100
              const baseNeto =
                line.base_imponible !== undefined && Number(line.base_imponible) > 0
                  ? Number(line.base_imponible)
                  : brutoSinIsv
              const tasaNum =
                line.tasa_impuesto !== undefined
                  ? Number(line.tasa_impuesto)
                  : Math.abs(impTotal - brutoSinIsv) < 0.02
                    ? 0
                    : 15
              const esExenta = tasaNum === 0

              return (
                <tr key={line.id}>
                  <td className="code-mono">{line.codigo_articulo || "—"}</td>
                  <td className="money">{cantNum.toLocaleString("es-HN", { maximumFractionDigits: 3 })}</td>
                  <td>{um}</td>
                  <td className="money">
                    {librasNum > 0 ? librasNum.toLocaleString("es-HN", { maximumFractionDigits: 3 }) : "—"}
                  </td>
                  <td>
                    {line.producto_nombre}
                    {line.lote ? <span className="perm-help"> · Lote {line.lote}</span> : null}
                    {Number(line.acreditado) > 0 ? (
                      <div className="perm-help">Acreditado: {cantidad(line.acreditado, line.unidad)}</div>
                    ) : null}
                  </td>
                  <td className="money">{num2(pUnitMostrar)}</td>
                  <td className="money">{esExenta ? num2(baseNeto) : "0.00"}</td>
                  <td className="money">{num2(descMostrar)}</td>
                  <td className="money">0.00</td>
                  <td className="money">{!esExenta ? num2(baseNeto) : "0.00"}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Bloque inferior en 2 zonas */}
      <div className="doc-bottom-grid">
        <div className="doc-left-zone">
          <div className="doc-amount-words">{numeroALetrasLempiras(Number(factura.total_documento))}</div>

          {esFiscal ? (
            <div className="doc-sar-boxes">
              <div>
                <strong>N° Correlativo Orden de Compra Exenta:</strong> ____________________________
              </div>
              <div>
                <strong>N° Correlativo Constancia Registro de Exonerados:</strong> _______________________
              </div>
              <div>
                <strong>N° Identificativo Registro SAG:</strong> ____________________________________
              </div>
            </div>
          ) : null}

          <div className="doc-signature-line">Recibido Conforme Cliente</div>

          {esFiscal ? (
            <div style={{ fontSize: "0.78rem", color: "#334155" }}>
              <div>
                <strong>Original:</strong> Cliente · <strong>Copia:</strong> Obligado Tributario Emisor
              </div>
              <div style={{ fontWeight: 800, marginTop: "0.15rem" }}>
                LA FACTURA ES EN BENEFICIO DE TODOS EXÍJALA
              </div>
            </div>
          ) : null}
        </div>

        <div>
          <table className="doc-totals-table">
            <tbody>
              <tr>
                <td>Sub Total Exento</td>
                <td className="money">{lempiras(factura.exenta)}</td>
              </tr>
              <tr>
                <td>Sub Total 15%</td>
                <td className="money">{lempiras(factura.gravada_15)}</td>
              </tr>
              <tr>
                <td>Sub Total 18%</td>
                <td className="money">{lempiras(factura.gravada_18)}</td>
              </tr>
              <tr>
                <td>Descuento</td>
                <td className="money">
                  {lempiras(
                    Math.max(
                      Number(factura.descuento || 0),
                      factura.lineas.reduce((acc, line) => {
                        const cantNum = Number(line.cantidad)
                        const precioNum = Number(line.precio)
                        const precioBaseNum = line.precio_base !== undefined ? Number(line.precio_base) : precioNum
                        const descExplicit = Number(line.descuento ?? 0)
                        const descRebaja =
                          precioBaseNum > precioNum
                            ? Math.round((precioBaseNum - precioNum) * cantNum * 100) / 100
                            : 0
                        return Math.round((acc + descExplicit + descRebaja) * 100) / 100
                      }, 0),
                    ),
                  )}
                </td>
              </tr>
              <tr>
                <td>Rebajas</td>
                <td className="money">{lempiras(0)}</td>
              </tr>
              <tr>
                <td>Tasa 0%</td>
                <td className="money">{lempiras(0)}</td>
              </tr>
              <tr>
                <td>I.S.V. Tasa 15%</td>
                <td className="money">{lempiras(factura.isv_15)}</td>
              </tr>
              <tr>
                <td>I.S.V. Tasa 18%</td>
                <td className="money">{lempiras(factura.isv_18)}</td>
              </tr>
              <tr className="doc-grand-total">
                <td>{esFiscal ? "Total Factura" : "Total Comprobante"}</td>
                <td className="money">{lempiras(factura.total_documento)}</td>
              </tr>
            </tbody>
          </table>

          <div style={{ marginTop: "0.55rem", fontSize: "0.84rem" }}>
            {(factura.pagos ?? []).map((pago) => (
              <div key={pago.id}>
                {FORMAS[pago.forma] ?? pago.forma}: <strong>{lempiras(pago.monto)}</strong>
                {pago.referencia ? ` · ${pago.referencia}` : ""} ({fecha(pago.creado_en)})
              </div>
            ))}
            <div style={{ marginTop: "0.25rem", fontWeight: 700 }}>
              Cobrado: {lempiras(factura.pagado)} · Saldo: {lempiras(factura.saldo)}
            </div>
          </div>
        </div>
      </div>

      {(factura.notas ?? []).map((nota) => (
        <p key={nota.id} className="perm-help" style={{ marginTop: "0.45rem" }}>
          Nota de crédito {nota.codigo} · {fecha(nota.fecha)} · {nota.motivo} · {lempiras(nota.total)}
        </p>
      ))}

      {factura.estado === "anulada" ? (
        <p className="notice" style={{ marginTop: "0.6rem" }}>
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
          <p className="perm-help">Devuelve cantidad a lo pendiente y baja el saldo. No puede dejar el documento por debajo de lo cobrado.</p>
          {(factura.lineas ?? []).map((line) => (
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
        <div className="invoice-actions">
          <h3>Anulación y Compensación (Gerencia / Contabilidad)</h3>
          <button
            type="button"
            className="button button-danger"
            onClick={() => setShowAnularModal(true)}
          >
            Anular / Compensar factura
          </button>
        </div>
      ) : null}

      <AnularCompensarModal
        open={showAnularModal}
        facturaCodigo={correlativoDocumento}
        facturaFecha={factura.fecha}
        esFiscal={esFiscal}
        busy={anularBusy}
        onClose={() => setShowAnularModal(false)}
        onConfirm={handleAnularConfirm}
      />
    </article>
  )
}
