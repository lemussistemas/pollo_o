import { useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"

import { DEFAULT_EMISOR_FISCAL_SAR, fetchCuentasBancarias, type EmisorFiscalSAR } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { BANCOS_HONDURAS, TIPOS_PAGO_BANCO, nombreBanco } from "../constants/bancos.ts"
import { numeroALetrasLempiras } from "../money.ts"
import type { CuentaBancaria } from "../types.ts"
import { AnularCompensarModal, type AnularCompensarPayload } from "./AnularCompensarModal.tsx"

export type AbonoPayload = {
  forma: string
  monto: string
  referencia: string
  banco?: string
  cuenta_bancaria_id?: number | null
  numero_cheque?: string
  banco_emisor_cheque?: string
}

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
  no_constancia_exonerada?: string
  nro_orden_exenta?: string
  registro_sag?: string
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
  pagos: {
    id: number
    forma: string
    banco?: string
    cuenta_bancaria_id?: number | null
    cuenta_bancaria_nombre?: string
    numero_recibo?: string
    numero_cheque?: string
    banco_emisor_cheque?: string
    monto: string
    referencia: string
    creado_en: string
  }[]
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
  efectivo: "EFECTIVO",
  transferencia: "TRANSFERENCIA",
  deposito: "DEPÓSITO",
  voucher: "VOUCHER (POS)",
  cheque: "CHEQUE",
  mixto: "MIXTO",
  credito: "CRÉDITO",
}

const CONDICIONES: Record<string, string> = {
  contado: "CONTADO",
  credito: "CRÉDITO",
}

function fecha(value: string | null | undefined) {
  if (!value) return "—"
  const [year, month, day] = value.slice(0, 10).split("-")
  return `${day}/${month}/${year}`
}

function fechaHoraImpresion() {
  const now = new Date()
  const dd = String(now.getDate()).padStart(2, "0")
  const mm = String(now.getMonth() + 1).padStart(2, "0")
  const yyyy = now.getFullYear()
  const hh = String(now.getHours()).padStart(2, "0")
  const min = String(now.getMinutes()).padStart(2, "0")
  return `${dd}/${mm}/${yyyy} ${hh}:${min}`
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

function cantFmt(value: string | number) {
  const amount = Number(value)
  if (Number.isNaN(amount)) return String(value)
  return amount.toLocaleString("es-HN", { maximumFractionDigits: 3 })
}

export function InvoiceSheet({
  factura,
  empresa,
  emisor,
  cuentasBancarias: cuentasProp,
  canAct,
  onAnular,
  onAbono,
  onNota,
}: {
  factura: Documento
  empresa: string
  emisor?: EmisorFiscalSAR | null
  cuentasBancarias?: CuentaBancaria[]
  canAct: boolean
  onAnular: (id: number, payload: AnularCompensarPayload) => Promise<void>
  onAbono: (id: number, payload: AbonoPayload) => Promise<void>
  onNota: (id: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) => Promise<void>
}) {
  const { user } = useAuth()
  const [showAnularModal, setShowAnularModal] = useState(false)
  const [anularBusy, setAnularBusy] = useState(false)
  const [cuentasLocal, setCuentasLocal] = useState<CuentaBancaria[]>([])
  const [forma, setForma] = useState("efectivo")
  const [cuentaBancariaId, setCuentaBancariaId] = useState("")
  const [banco, setBanco] = useState<string>(BANCOS_HONDURAS[0].code)
  const [numeroCheque, setNumeroCheque] = useState("")
  const [bancoEmisorCheque, setBancoEmisorCheque] = useState("")
  const [monto, setMonto] = useState("")
  const [referencia, setReferencia] = useState("")
  const [notaMotivo, setNotaMotivo] = useState("")
  const [notaQtys, setNotaQtys] = useState<Record<string, string>>({})
  const [impresoEn, setImpresoEn] = useState(() => fechaHoraImpresion())
  const sheet = useRef<HTMLElement>(null)

  const abierta = canAct && factura.estado === "vigente"
  const roleCode = user?.role?.code || ""
  const canAnular =
    factura.estado === "vigente" && (roleCode === "admin" || roleCode === "gerencia" || roleCode === "contador")
  const saldo = Number(factura.saldo)
  const cuentasBancarias = cuentasProp ?? cuentasLocal

  useEffect(() => {
    if (cuentasProp !== undefined || !abierta || saldo <= 0) return
    let active = true
    void fetchCuentasBancarias()
      .then((res) => {
        if (active) setCuentasLocal(res.cuentas || [])
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [cuentasProp, abierta, saldo])

  const esFiscal = Boolean(factura.lleva_cai || (factura.cai && factura.serie && factura.numero))
  const tituloDocumento = esFiscal ? "FACTURA DE VENTA" : "COMPROBANTE INTERNO"
  const correlativoDocumento = esFiscal && factura.numero ? `${factura.serie}-${factura.numero}` : factura.codigo
  const rtnCliente = (factura.rtn || factura.cliente.rtn || "").trim() || "00000000000000"

  const emisorData: EmisorFiscalSAR = {
    ...DEFAULT_EMISOR_FISCAL_SAR,
    ...(emisor || {}),
    nombre_emisor: emisor?.nombre_emisor || empresa || DEFAULT_EMISOR_FISCAL_SAR.nombre_emisor,
  }

  const cajeroNombre = factura.vendedor_nombre || user?.full_name || "Caja"
  const atendioNombre = factura.vendedor_nombre || factura.punto.name || "Sala de Ventas"
  const equipoNombre = factura.vehiculo_nombre || factura.punto.name || "POS"

  const descuentosCalculados = Math.max(
    Number(factura.descuento || 0),
    (factura.lineas ?? []).reduce((acc, line) => {
      const cantNum = Number(line.cantidad)
      const precioNum = Number(line.precio)
      const precioBaseNum = line.precio_base !== undefined ? Number(line.precio_base) : precioNum
      const descExplicit = Number(line.descuento ?? 0)
      const descRebaja =
        precioBaseNum > precioNum ? Math.round((precioBaseNum - precioNum) * cantNum * 100) / 100 : 0
      return Math.round((acc + descExplicit + descRebaja) * 100) / 100
    }, 0)
  )

  const importeExento = Number(factura.exenta || 0)
  const importeExonerado = 0
  const gravado15 = Number(factura.gravada_15 || 0)
  const gravado18 = Number(factura.gravada_18 || 0)
  const isv15 = Number(factura.isv_15 || 0)
  const isv18 = Number(factura.isv_18 || 0)
  const subtotalBruto =
    Math.round((importeExento + importeExonerado + gravado15 + gravado18 + descuentosCalculados) * 100) / 100

  function imprimir() {
    const node = sheet.current
    if (!node) return
    setImpresoEn(fechaHoraImpresion())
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
    const payload: AbonoPayload = {
      forma,
      monto,
      referencia,
      banco: forma === "efectivo" ? "" : banco,
      cuenta_bancaria_id: forma !== "efectivo" && cuentaBancariaId ? Number(cuentaBancariaId) : null,
      numero_cheque: forma === "cheque" ? numeroCheque : "",
      banco_emisor_cheque: forma === "cheque" ? bancoEmisorCheque : "",
    }
    void onAbono(factura.id, payload).then(() => {
      setMonto("")
      setReferencia("")
      setNumeroCheque("")
      setBancoEmisorCheque("")
      setCuentaBancariaId("")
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

  const formaPagoTexto = [
    CONDICIONES[factura.condicion] ?? factura.condicion.toUpperCase(),
    FORMAS[factura.forma_pago] ?? factura.forma_pago.toUpperCase(),
  ]
    .filter(Boolean)
    .join(" · ")

  return (
    <article
      ref={sheet}
      className={factura.estado === "anulada" ? "invoice-sheet ticket-sheet void" : "invoice-sheet ticket-sheet"}
    >
      {/* Barra de acciones dentro del modal (oculta en impresión) */}
      <div className="invoice-print no-print">
        <button type="button" className="button" onClick={imprimir}>
          Imprimir Ticket
        </button>
        {canAnular ? (
          <button
            type="button"
            className="button button-danger"
            onClick={() => setShowAnularModal(true)}
          >
            Anular / Compensar
          </button>
        ) : null}
      </div>

      {/* Ticket térmico oficial SAR 80 mm */}
      <div className="sar-ticket-80mm">
        {/* 1. Encabezado centrado del emisor */}
        <header className="sar-ticket-header">
          <div className="sar-ticket-emisor-main">{emisorData.nombre_emisor}</div>
          {emisorData.nombre_comercial ? (
            <div className="sar-ticket-emisor-sub">{emisorData.nombre_comercial}</div>
          ) : null}
          {emisorData.propietario ? <div className="sar-ticket-line">{emisorData.propietario}</div> : null}
          {emisorData.direccion ? <div className="sar-ticket-line">{emisorData.direccion}</div> : null}
          {emisorData.telefono ? <div className="sar-ticket-line">TEL: {emisorData.telefono}</div> : null}
          <div className="sar-ticket-line">RTN: {emisorData.rtn}</div>
          {emisorData.correo ? <div className="sar-ticket-line">CORREO: {emisorData.correo}</div> : null}
        </header>

        <div className="sar-ticket-sep" />

        {/* 2. Título y metadatos */}
        <div className="sar-ticket-title">{tituloDocumento}</div>
        {factura.estado === "anulada" ? (
          <div className="sar-ticket-void-banner">*** DOCUMENTO ANULADO ***</div>
        ) : null}

        <div className="sar-ticket-meta">
          <div>
            <strong>FACTURA:</strong> {correlativoDocumento}
          </div>
          <div>
            <strong>FECHA:</strong> {fecha(factura.fecha)}
          </div>
          <div>
            <strong>CAJERO:</strong> {cajeroNombre}
          </div>
          <div>
            <strong>ATENDIÓ:</strong> {atendioNombre}
          </div>
          {factura.condicion === "credito" && factura.fecha_vencimiento ? (
            <div>
              <strong>VENCE:</strong> {fecha(factura.fecha_vencimiento)}
            </div>
          ) : null}
          <div>
            <strong>CLIENTE:</strong> {factura.cliente.nombre}
          </div>
          <div>
            <strong>RTN:</strong> {rtnCliente}
          </div>
          <div>
            <strong>DIRECCIÓN:</strong> {factura.cliente.direccion || "OLANCHITO, YORO"}
          </div>
        </div>

        <div className="sar-ticket-sep" />

        {/* 3. Tabla PRODUCTO | DESC | TOTAL (2 líneas por ítem) */}
        <table className="sar-ticket-items">
          <thead>
            <tr>
              <th className="col-prod">PRODUCTO</th>
              <th className="col-desc">DESC</th>
              <th className="col-tot">TOTAL</th>
            </tr>
          </thead>
          <tbody>
            {(factura.lineas ?? []).map((line) => {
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
              const tasaNum =
                line.tasa_impuesto !== undefined
                  ? Number(line.tasa_impuesto)
                  : Math.abs(impTotal - brutoSinIsv) < 0.02
                    ? 0
                    : 15
              const sufijo = tasaNum === 0 ? "E" : "G"
              const codigoPrefijo = line.codigo_articulo ? `${line.codigo_articulo} ` : ""

              return (
                <tr key={line.id}>
                  <td colSpan={3} className="sar-ticket-item-cell">
                    <div className="sar-ticket-item-line1">
                      {codigoPrefijo}
                      {line.producto_nombre}
                    </div>
                    <div className="sar-ticket-item-line2">
                      <span className="sar-ticket-item-qty">
                        {cantFmt(line.cantidad)} x {num2(pUnitMostrar)}
                      </span>
                      <span className="sar-ticket-item-desc">{num2(descMostrar)}</span>
                      <span className="sar-ticket-item-total">
                        {num2(impTotal)} {sufijo}
                      </span>
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>

        <div className="sar-ticket-sep" />

        {/* 4. Totales SAR alineados a la derecha */}
        <table className="sar-ticket-totals">
          <tbody>
            <tr>
              <td>SUBTOTAL</td>
              <td className="num">L {num2(subtotalBruto)}</td>
            </tr>
            <tr>
              <td>IMPORTE EXENTO</td>
              <td className="num">L {num2(importeExento)}</td>
            </tr>
            <tr>
              <td>IMPORTE EXONERADO</td>
              <td className="num">L {num2(importeExonerado)}</td>
            </tr>
            <tr>
              <td>DESCUENTOS Y REBAJAS</td>
              <td className="num">L {num2(descuentosCalculados)}</td>
            </tr>
            <tr>
              <td>IMPORTE GRAVADO 15%</td>
              <td className="num">L {num2(gravado15)}</td>
            </tr>
            <tr>
              <td>IMPORTE GRAVADO 18%</td>
              <td className="num">L {num2(gravado18)}</td>
            </tr>
            <tr>
              <td>ISV 15%</td>
              <td className="num">L {num2(isv15)}</td>
            </tr>
            <tr>
              <td>ISV 18%</td>
              <td className="num">L {num2(isv18)}</td>
            </tr>
            <tr className="sar-ticket-grand-total">
              <td>TOTAL A PAGAR</td>
              <td className="num">L {num2(factura.total_documento)}</td>
            </tr>
          </tbody>
        </table>

        <div className="sar-ticket-son">
          <strong>SON:</strong> {numeroALetrasLempiras(Number(factura.total_documento)).replace(/^SON:\s*/i, "")}
        </div>

        <div className="sar-ticket-pago">
          <div>
            <strong>FORMA DE PAGO:</strong> {formaPagoTexto}
          </div>
          {(factura.pagos ?? []).map((pago) => {
            const cuentaOBanco = pago.cuenta_bancaria_nombre || (pago.banco ? nombreBanco(pago.banco) : "")
            const chequeTxt = pago.numero_cheque
              ? ` · Chq #${pago.numero_cheque}${pago.banco_emisor_cheque ? ` (${pago.banco_emisor_cheque})` : ""}`
              : ""
            return (
              <div key={pago.id}>
                {FORMAS[pago.forma] ?? pago.forma.toUpperCase()}: L {num2(pago.monto)}
                {pago.numero_recibo ? ` · ${pago.numero_recibo}` : ""}
                {cuentaOBanco ? ` · ${cuentaOBanco}` : ""}
                {chequeTxt}
                {pago.referencia ? ` (${pago.referencia})` : ""}
              </div>
            )
          })}
        </div>

        <div className="sar-ticket-sep" />

        {/* 5. Pie legal SAR */}
        <footer className="sar-ticket-footer">
          <div>No Constancia Exonerada: {factura.no_constancia_exonerada || "________________"}</div>
          <div>Nro Orden Exenta: {factura.nro_orden_exenta || "_______________________"}</div>
          <div>Registro del SAG: {factura.registro_sag || "_______________________"}</div>

          {esFiscal ? (
            <>
              <div className="sar-ticket-legal-spacer" />
              <div>
                <strong>FECHA LÍMITE DE EMISIÓN:</strong> {fecha(factura.fecha_limite)}
              </div>
              <div>
                <strong>RANGO AUTORIZADO:</strong>
                <div className="sar-ticket-mono">
                  Desde: {factura.rango_desde || "—"}
                </div>
                <div className="sar-ticket-mono">
                  Hasta: {factura.rango_hasta || "—"}
                </div>
              </div>
              <div className="sar-ticket-cai">
                <strong>CAI:</strong> {factura.cai}
              </div>
            </>
          ) : (
            <div className="sar-ticket-legal-spacer">Documento operativo interno (sin CAI)</div>
          )}

          <div className="sar-ticket-sep" />

          <div className="sar-ticket-center">ORIGINAL: CLIENTE &nbsp; COPIA: EMISOR</div>
          <div>EQUIPO: {equipoNombre}</div>
          <div>IMPRESIÓN: {impresoEn}</div>
          <div className="sar-ticket-closing">Factura es Beneficio de todos. Exíjala.</div>
        </footer>
      </div>

      {/* Información operativa adicional fuera del ticket (oculta en impresión) */}
      <div className="no-print" style={{ marginTop: "0.75rem" }}>
        {(factura.pagos ?? []).length > 0 ? (
          <div
            style={{
              border: "1px solid var(--line, #d5e0ef)",
              borderRadius: 8,
              padding: "0.6rem 0.75rem",
              marginBottom: "0.65rem",
              background: "#f8fafc",
            }}
          >
            <strong style={{ fontSize: "0.86rem", display: "block", marginBottom: "0.35rem" }}>
              Detalle de pagos y recibos ({factura.pagos.length})
            </strong>
            <div style={{ display: "grid", gap: "0.25rem", fontSize: "0.84rem" }}>
              {(factura.pagos ?? []).map((pago) => {
                const cuentaOBanco = pago.cuenta_bancaria_nombre || (pago.banco ? nombreBanco(pago.banco) : "")
                return (
                  <div
                    key={pago.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      gap: "0.5rem",
                      flexWrap: "wrap",
                      borderBottom: "1px dashed #e2e8f0",
                      paddingBottom: "0.2rem",
                    }}
                  >
                    <span>
                      <strong>{FORMAS[pago.forma] ?? pago.forma.toUpperCase()}</strong>
                      {pago.numero_recibo ? (
                        <span className="code-mono" style={{ marginLeft: "0.4rem" }}>
                          {pago.numero_recibo}
                        </span>
                      ) : null}
                      {cuentaOBanco ? ` · ${cuentaOBanco}` : ""}
                      {pago.numero_cheque
                        ? ` · Chq #${pago.numero_cheque}${pago.banco_emisor_cheque ? ` (${pago.banco_emisor_cheque})` : ""}`
                        : ""}
                      {pago.referencia ? ` · Ref: ${pago.referencia}` : ""}
                    </span>
                    <strong>{lempiras(pago.monto)}</strong>
                  </div>
                )
              })}
            </div>
          </div>
        ) : null}

        {(factura.notas ?? []).map((nota) => (
          <p key={nota.id} className="perm-help" style={{ marginTop: "0.35rem" }}>
            Nota de crédito {nota.codigo} · {fecha(nota.fecha)} · {nota.motivo} · {lempiras(nota.total)}
          </p>
        ))}

        {factura.estado === "anulada" ? (
          <p className="notice" style={{ marginTop: "0.5rem" }}>
            Anulada {fecha(factura.anulado_en)}. {factura.motivo_anulacion}
          </p>
        ) : null}

        {abierta && saldo > 0 ? (
          <form className="invoice-actions" noValidate onSubmit={abonar}>
            <h3>Abono (Saldo: {lempiras(factura.saldo)})</h3>
            <label>
              Forma
              <select
                value={forma}
                onChange={(event) => {
                  const nextForma = event.target.value
                  setForma(nextForma)
                  if (nextForma === "efectivo") {
                    setCuentaBancariaId("")
                    setNumeroCheque("")
                    setBancoEmisorCheque("")
                  }
                }}
              >
                <option value="efectivo">Efectivo</option>
                {TIPOS_PAGO_BANCO.map((t) => (
                  <option key={t.code} value={t.code}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
            {forma !== "efectivo" ? (
              <>
                <label>
                  Cuenta bancaria del depósito
                  <select
                    value={cuentaBancariaId}
                    onChange={(event) => {
                      const cbId = event.target.value
                      setCuentaBancariaId(cbId)
                      const cb = cuentasBancarias.find((c) => String(c.id) === cbId)
                      if (cb) setBanco(cb.banco)
                    }}
                  >
                    <option value="">Otra / Solo banco</option>
                    {cuentasBancarias.map((cb) => (
                      <option key={cb.id} value={cb.id}>
                        {cb.nombre} ({cb.banco_label} · {cb.numero_cuenta})
                      </option>
                    ))}
                  </select>
                </label>
                {!cuentaBancariaId ? (
                  <label>
                    Banco
                    <select value={banco} onChange={(event) => setBanco(event.target.value)}>
                      {BANCOS_HONDURAS.map((b) => (
                        <option key={b.code} value={b.code}>
                          {b.label}
                        </option>
                      ))}
                    </select>
                  </label>
                ) : null}
              </>
            ) : null}
            {forma === "cheque" ? (
              <>
                <label>
                  Número de cheque
                  <input
                    value={numeroCheque}
                    onChange={(event) => setNumeroCheque(event.target.value)}
                    placeholder="Ej. CHQ-00123"
                  />
                </label>
                <label>
                  Banco emisor
                  <input
                    value={bancoEmisorCheque}
                    onChange={(event) => setBancoEmisorCheque(event.target.value)}
                    placeholder="Ej. Banco Ficohsa"
                  />
                </label>
              </>
            ) : null}
            <label>
              Monto
              <input
                className="count-input"
                inputMode="decimal"
                value={monto}
                onChange={(event) => setMonto(event.target.value)}
              />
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
          <form className="invoice-actions" noValidate onSubmit={acreditar}>
            <h3>Nota de crédito</h3>
            <p className="perm-help">
              Devuelve cantidad a lo pendiente y baja el saldo. No puede dejar el documento por debajo de lo cobrado.
            </p>
            {(factura.lineas ?? []).map((line) => (
              <label key={line.id}>
                {line.producto_nombre}
                <input
                  className="count-input"
                  inputMode="decimal"
                  aria-label={`Acreditar ${line.producto_nombre}`}
                  value={notaQtys[String(line.id)] ?? ""}
                  onChange={(event) =>
                    setNotaQtys((current) => ({ ...current, [String(line.id)]: event.target.value }))
                  }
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
      </div>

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
