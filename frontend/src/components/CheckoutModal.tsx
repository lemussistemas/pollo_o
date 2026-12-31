import { useEffect, useMemo, useState } from "react"
import type { FormEvent } from "react"

import { BANCOS_HONDURAS, TIPOS_PAGO_BANCO } from "../constants/bancos.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"
import type { CuentaBancaria } from "../types.ts"
import {
  DENOMINACIONES,
  emptyDesglose,
  hasAnyDesglose,
  sumDesglose,
  type DesgloseBilletes,
} from "./BillDenominationInputs.tsx"

const QUICK_BILLS = ["500", "200", "100", "50", "20"] as const

export type VoucherExtraRow = {
  forma: string
  banco: string
  cuenta_bancaria_id: string
  numero_cheque: string
  banco_emisor_cheque: string
  monto: string
  referencia: string
}

type CajaAbierta = {
  id: number
  punto_id: number
  punto_nombre: string
  desglose_actual: DesgloseBilletes
  alertas_sencillo: { denominacion: string; etiqueta: string; cantidad_actual: number; cantidad_minima: number }[]
  tiene_alerta_sencillo: boolean
}

type Props = {
  open: boolean
  onClose: () => void
  onSubmit: (e: FormEvent) => void
  saving: boolean
  canOperate: boolean
  selectedPuntoName: string
  selectedClienteNombre: string
  esConsumidorFinal: boolean
  creditoDisponible: boolean
  limiteCredito: number
  creditoRestante: number
  subtotalBase: number
  totalIsv: number
  totalCalculado: number
  llevaCai: boolean
  setLlevaCai: (v: boolean) => void
  condicionVenta: "contado" | "credito"
  onSelectCondicion: (v: "contado" | "credito") => void
  efectivo: string
  setEfectivo: (v: string) => void
  transferencia: string
  setTransferencia: (v: string) => void
  refTransferencia: string
  setRefTransferencia: (v: string) => void
  cuentasBancarias?: CuentaBancaria[]
  cuentaBancariaTransferId?: string
  setCuentaBancariaTransferId?: (v: string) => void
  vouchersExtra?: VoucherExtraRow[]
  setVouchersExtra?: (rows: VoucherExtraRow[]) => void
  onPagoExacto: () => void
  cajaAbierta: CajaAbierta | null
  desgloseEntrada: DesgloseBilletes
  setDesgloseEntrada: (next: DesgloseBilletes | ((prev: DesgloseBilletes) => DesgloseBilletes)) => void
  desgloseSalida: DesgloseBilletes
  setDesgloseSalida: (next: DesgloseBilletes | ((prev: DesgloseBilletes) => DesgloseBilletes)) => void
  error: string
}

function money(val: number) {
  return val.toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

export function sugerirVueltoDesdeGaveta(
  vuelto: number,
  disponible: Partial<DesgloseBilletes> | null | undefined,
): { desglose: DesgloseBilletes; faltante: number } {
  const sugerido = emptyDesglose()
  let restante = Math.round(vuelto * 100) / 100
  if (!disponible || restante <= 0) return { desglose: sugerido, faltante: restante }

  for (const denom of DENOMINACIONES) {
    const valor = Number(denom)
    const disp = Number(disponible[denom] || 0)
    if (disp <= 0 || restante < valor) continue
    const tomar = Math.min(disp, Math.floor((restante + 0.0001) / valor))
    if (tomar > 0) {
      sugerido[denom] = tomar
      restante = Math.round((restante - tomar * valor) * 100) / 100
    }
  }

  const monDisp = Number(disponible.monedas || 0)
  if (restante > 0 && monDisp > 0) {
    const usarMon = Math.min(restante, monDisp)
    sugerido.monedas = usarMon.toFixed(2)
    restante = Math.round((restante - usarMon) * 100) / 100
  }

  return { desglose: sugerido, faltante: restante }
}

export function formatResumenGaveta(d: DesgloseBilletes): string {
  const partes: string[] = []
  for (const denom of DENOMINACIONES) {
    const c = Number(d[denom] || 0)
    if (c > 0) partes.push(`${c}× L ${denom}`)
  }
  const mon = Number(d.monedas || 0)
  if (mon > 0) partes.push(`L ${mon.toFixed(2)} monedas`)
  return partes.length > 0 ? partes.join(", ") : "Sin billetes asignados"
}

function createEmptyExtraRow(forma: string, cuentasBancarias: CuentaBancaria[]): VoucherExtraRow {
  const firstCb = cuentasBancarias[0]
  return {
    forma,
    banco: firstCb ? firstCb.banco : "atlantida",
    cuenta_bancaria_id: firstCb ? String(firstCb.id) : "",
    numero_cheque: "",
    banco_emisor_cheque: "",
    monto: "",
    referencia: "",
  }
}

export function CheckoutModal({
  open,
  onClose,
  onSubmit,
  saving,
  canOperate,
  selectedPuntoName,
  selectedClienteNombre,
  esConsumidorFinal,
  creditoDisponible,
  limiteCredito,
  creditoRestante,
  subtotalBase,
  totalIsv,
  totalCalculado,
  llevaCai,
  setLlevaCai,
  condicionVenta,
  onSelectCondicion,
  efectivo,
  setEfectivo,
  transferencia,
  setTransferencia,
  refTransferencia,
  setRefTransferencia,
  cuentasBancarias = [],
  cuentaBancariaTransferId = "",
  setCuentaBancariaTransferId,
  vouchersExtra = [],
  setVouchersExtra,
  onPagoExacto,
  cajaAbierta,
  desgloseEntrada,
  setDesgloseEntrada,
  desgloseSalida,
  setDesgloseSalida,
  error,
}: Props) {
  const [showManualVuelto, setShowManualVuelto] = useState(false)

  const transferNum = Number(transferencia) || 0
  const extraNum = vouchersExtra.reduce((acc, v) => acc + (Number(v.monto) || 0), 0)
  const noEfectivoTotal = Math.round((transferNum + extraNum) * 100) / 100
  const faltanteEfectivo = Math.max(0, Math.round((totalCalculado - noEfectivoTotal) * 100) / 100)
  const efectivoNum = Number(efectivo) || 0
  const efectivoAplicado = Math.min(efectivoNum, faltanteEfectivo)
  const pagoTotal = Math.round((efectivoAplicado + noEfectivoTotal) * 100) / 100
  const saldoPendiente = Math.max(0, Math.round((totalCalculado - pagoTotal) * 100) / 100)
  const vueltoCalculado = Math.max(0, Math.round((efectivoNum - faltanteEfectivo) * 100) / 100)

  const [vueltoFaltante, setVueltoFaltante] = useState(0)

  // Sugerir automáticamente los billetes de vuelto cuando cambia el vuelto o la caja
  useEffect(() => {
    if (!open) return
    if (vueltoCalculado <= 0 || !cajaAbierta) {
      setDesgloseSalida(emptyDesglose())
      setVueltoFaltante(0)
      return
    }
    const { desglose, faltante } = sugerirVueltoDesdeGaveta(vueltoCalculado, cajaAbierta.desglose_actual)
    setDesgloseSalida(desglose)
    setVueltoFaltante(faltante)
  }, [open, vueltoCalculado, cajaAbierta, setDesgloseSalida])

  const resumenVueltoTexto = useMemo(() => formatResumenGaveta(desgloseSalida), [desgloseSalida])
  const totalVueltoArmado = sumDesglose(desgloseSalida)

  if (!open) return null

  function addQuickBill(denom: (typeof QUICK_BILLS)[number]) {
    const valor = Number(denom)
    const nextEfectivo = Math.round((efectivoNum + valor) * 100) / 100
    setEfectivo(nextEfectivo.toFixed(2))
    setDesgloseEntrada((prev) => ({
      ...prev,
      [denom]: (prev[denom] || 0) + 1,
    }))
  }

  function onManualEfectivoChange(raw: string) {
    const clean = sanitizeMoneyInput(raw)
    setEfectivo(clean)
    if (hasAnyDesglose(desgloseEntrada)) {
      setDesgloseEntrada(emptyDesglose())
    }
  }

  function onTapBillOut(denom: (typeof DENOMINACIONES)[number], delta: number) {
    const disp = Number(cajaAbierta?.desglose_actual?.[denom] || 0)
    setDesgloseSalida((prev) => ({
      ...prev,
      [denom]: Math.min(disp, Math.max(0, (prev[denom] || 0) + delta)),
    }))
  }

  const hayVuelto = vueltoCalculado > 0
  const faltaPorCubrir = condicionVenta === "contado" && saldoPendiente > 0.009

  return (
    <div className="checkout-backdrop" role="dialog" aria-modal="true" aria-labelledby="checkout-modal-title">
      <div className="checkout-window">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
          <button type="button" className="button button-quiet" onClick={onClose}>
            ← Volver a productos
          </button>
          <div style={{ textAlign: "right" }}>
            <strong id="checkout-modal-title" style={{ color: "#0a2540" }}>
              {selectedClienteNombre}
            </strong>
            <div className="perm-help">
              {selectedPuntoName} · Subtotal {money(subtotalBase)} + ISV {money(totalIsv)}
            </div>
          </div>
        </div>

        {/* Cabecera de números gigantes */}
        <div className="checkout-cards">
          <div className="checkout-card">
            <div className="checkout-card-label">TOTAL A COBRAR</div>
            <div className="checkout-card-amount">{money(totalCalculado)}</div>
          </div>
          <div
            className={
              faltaPorCubrir
                ? "checkout-card checkout-card-pending"
                : "checkout-card checkout-card-change"
            }
          >
            <div className="checkout-card-label">
              {faltaPorCubrir
                ? "FALTA POR CUBRIR"
                : condicionVenta === "credito" && saldoPendiente > 0
                  ? "SALDO A CRÉDITO (CXC)"
                  : "CAMBIO / VUELTO A ENTREGAR"}
            </div>
            <div className="checkout-card-amount">
              {faltaPorCubrir
                ? money(saldoPendiente)
                : condicionVenta === "credito" && saldoPendiente > 0
                  ? money(saldoPendiente)
                  : money(vueltoCalculado)}
            </div>
          </div>
        </div>

        {error ? (
          <p className="notice" role="alert" style={{ margin: 0 }}>
            {error}
          </p>
        ) : null}

        <form onSubmit={onSubmit} noValidate className="stack">
          {/* Selector compacto: Tipo de documento y Condición */}
          <div className="filter-grid">
            <div>
              <p style={{ fontWeight: 700, marginBottom: "0.35rem", fontSize: "0.9rem" }}>Tipo de documento</p>
              <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className={!llevaCai ? "button" : "button button-quiet"}
                  onClick={() => setLlevaCai(false)}
                >
                  Comprobante Interno
                </button>
                <button
                  type="button"
                  className={llevaCai ? "button" : "button button-quiet"}
                  onClick={() => setLlevaCai(true)}
                >
                  Factura Fiscal (CAI)
                </button>
              </div>
            </div>

            <div>
              <p style={{ fontWeight: 700, marginBottom: "0.35rem", fontSize: "0.9rem" }}>
                Condición{" "}
                {esConsumidorFinal
                  ? "(Solo contado)"
                  : creditoDisponible
                    ? `(Créd. disp: ${money(creditoRestante)})`
                    : `(Lím: ${money(limiteCredito)})`}
              </p>
              <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className={condicionVenta === "contado" ? "button" : "button button-quiet"}
                  onClick={() => onSelectCondicion("contado")}
                >
                  CONTADO
                </button>
                <button
                  type="button"
                  className={condicionVenta === "credito" ? "button" : "button button-quiet"}
                  disabled={!creditoDisponible}
                  onClick={() => onSelectCondicion("credito")}
                >
                  CRÉDITO
                </button>
              </div>
            </div>
          </div>

          {/* Pago en efectivo + transferencia + cuenta bancaria */}
          <div className="filter-grid">
            <label>
              {condicionVenta === "credito" ? "Abono inicial en efectivo (L)" : "Pago en efectivo (L)"}
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={efectivo}
                onFocus={(e) => e.currentTarget.select()}
                onChange={(e) => onManualEfectivoChange(e.target.value)}
                onBlur={() => setEfectivo(formatMoneyBlur(efectivo))}
              />
            </label>
            <label>
              {condicionVenta === "credito" ? "Abono por transferencia (L)" : "Pago por transferencia (L)"}
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={transferencia}
                onFocus={(e) => e.currentTarget.select()}
                onChange={(e) => setTransferencia(sanitizeMoneyInput(e.target.value))}
                onBlur={() => setTransferencia(formatMoneyBlur(transferencia))}
              />
            </label>
            {setCuentaBancariaTransferId && cuentasBancarias.length > 0 ? (
              <label>
                Cuenta bancaria del depósito
                <select
                  value={cuentaBancariaTransferId}
                  onChange={(e) => setCuentaBancariaTransferId(e.target.value)}
                >
                  <option value="">Sin cuenta específica</option>
                  {cuentasBancarias.map((cb) => (
                    <option key={cb.id} value={cb.id}>
                      {cb.nombre} ({cb.banco_label} · {cb.numero_cuenta})
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            <label>
              Referencia transferencia (opcional)
              <input
                value={refTransferencia}
                onChange={(e) => setRefTransferencia(e.target.value)}
                placeholder="# Comprobante"
              />
            </label>
          </div>

          {setVouchersExtra ? (
            <div style={{ border: "1px solid var(--border, #e5e7eb)", borderRadius: 8, padding: "0.65rem" }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: "0.45rem",
                  gap: "0.5rem",
                  flexWrap: "wrap",
                }}
              >
                <strong style={{ fontSize: "0.88rem" }}>
                  Otros pagos (Voucher POS, Transferencia, Depósito, Cheque)
                </strong>
                <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="button button-quiet"
                    onClick={() => setVouchersExtra([...vouchersExtra, createEmptyExtraRow("voucher", cuentasBancarias)])}
                  >
                    + Agregar banco / POS
                  </button>
                  <button
                    type="button"
                    className="button button-quiet"
                    onClick={() => setVouchersExtra([...vouchersExtra, createEmptyExtraRow("cheque", cuentasBancarias)])}
                  >
                    + Agregar cheque
                  </button>
                </div>
              </div>
              {vouchersExtra.map((v, idx) => (
                <div
                  key={idx}
                  style={{
                    borderTop: idx > 0 ? "1px dashed #e2e8f0" : undefined,
                    paddingTop: idx > 0 ? "0.45rem" : 0,
                    marginBottom: "0.45rem",
                  }}
                >
                  <div className="filter-grid" style={{ alignItems: "end" }}>
                    <label>
                      Medio de pago
                      <select
                        value={v.forma}
                        onChange={(e) => {
                          const next = [...vouchersExtra]
                          next[idx] = { ...v, forma: e.target.value }
                          setVouchersExtra(next)
                        }}
                      >
                        {TIPOS_PAGO_BANCO.map((t) => (
                          <option key={t.code} value={t.code}>
                            {t.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Cuenta bancaria del depósito
                      <select
                        value={v.cuenta_bancaria_id}
                        onChange={(e) => {
                          const cbId = e.target.value
                          const cb = cuentasBancarias.find((c) => String(c.id) === cbId)
                          const next = [...vouchersExtra]
                          next[idx] = {
                            ...v,
                            cuenta_bancaria_id: cbId,
                            banco: cb ? cb.banco : v.banco,
                          }
                          setVouchersExtra(next)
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
                    {!v.cuenta_bancaria_id ? (
                      <label>
                        Banco
                        <select
                          value={v.banco}
                          onChange={(e) => {
                            const next = [...vouchersExtra]
                            next[idx] = { ...v, banco: e.target.value }
                            setVouchersExtra(next)
                          }}
                        >
                          {BANCOS_HONDURAS.map((b) => (
                            <option key={b.code} value={b.code}>
                              {b.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    ) : null}
                    <label>
                      Monto (L)
                      <input
                        inputMode="decimal"
                        placeholder="0.00"
                        value={v.monto}
                        onFocus={(e) => e.currentTarget.select()}
                        onChange={(e) => {
                          const next = [...vouchersExtra]
                          next[idx] = { ...v, monto: sanitizeMoneyInput(e.target.value) }
                          setVouchersExtra(next)
                        }}
                      />
                    </label>
                    <label>
                      Referencia
                      <input
                        placeholder="# Voucher / Ref"
                        value={v.referencia}
                        onChange={(e) => {
                          const next = [...vouchersExtra]
                          next[idx] = { ...v, referencia: e.target.value }
                          setVouchersExtra(next)
                        }}
                      />
                    </label>
                    {v.forma === "cheque" ? (
                      <>
                        <label>
                          Número de cheque
                          <input
                            placeholder="Ej. CHQ-00123"
                            value={v.numero_cheque}
                            onChange={(e) => {
                              const next = [...vouchersExtra]
                              next[idx] = { ...v, numero_cheque: e.target.value }
                              setVouchersExtra(next)
                            }}
                          />
                        </label>
                        <label>
                          Banco emisor
                          <input
                            placeholder="Ej. Banco Ficohsa"
                            value={v.banco_emisor_cheque}
                            onChange={(e) => {
                              const next = [...vouchersExtra]
                              next[idx] = { ...v, banco_emisor_cheque: e.target.value }
                              setVouchersExtra(next)
                            }}
                          />
                        </label>
                      </>
                    ) : null}
                    <div>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => setVouchersExtra(vouchersExtra.filter((_, i) => i !== idx))}
                      >
                        Quitar
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {/* Barra rápida de billetes recibidos */}
          <div>
            <p className="perm-help" style={{ marginBottom: "0.35rem" }}>
              Billetes rápidos recibidos (pulsa para sumar al efectivo):
            </p>
            <div className="quick-bill-row">
              {QUICK_BILLS.map((denom) => {
                const cnt = desgloseEntrada[denom] || 0
                return (
                  <button
                    key={denom}
                    type="button"
                    className="quick-bill-btn"
                    onClick={() => addQuickBill(denom)}
                  >
                    + L {denom} {cnt > 0 ? `(${cnt})` : ""}
                  </button>
                )
              })}
              <button
                type="button"
                className="button button-quiet"
                disabled={totalCalculado <= 0}
                onClick={() => {
                  onPagoExacto()
                  setDesgloseEntrada(emptyDesglose())
                }}
              >
                Pago Exacto
              </button>
              {efectivoNum > 0 ? (
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={() => {
                    setEfectivo("")
                    setDesgloseEntrada(emptyDesglose())
                  }}
                >
                  Limpiar
                </button>
              ) : null}
            </div>
          </div>

          {/* Sugerencia automática de vuelto desde gaveta */}
          {hayVuelto && cajaAbierta ? (
            <div className="drawer-suggest-box">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                <div>
                  <strong>Entregar de gaveta:</strong> {resumenVueltoTexto}
                </div>
                <span className="badge-pill badge-ok">
                  Armado: {money(totalVueltoArmado)}
                </span>
              </div>
              {vueltoFaltante > 0.009 ? (
                <div style={{ color: "#92400e", fontSize: "0.86rem", fontWeight: 700 }}>
                  Faltan {money(vueltoFaltante)} en sencillo dentro de la gaveta para completar el vuelto exacto.
                </div>
              ) : null}
              <div>
                <button
                  type="button"
                  className="button button-quiet"
                  style={{ fontSize: "0.84rem", padding: "0.25rem 0.6rem" }}
                  onClick={() => setShowManualVuelto((v) => !v)}
                >
                  {showManualVuelto ? "Ocultar ajuste manual de vuelto" : "Ajustar billetes del vuelto manualmente"}
                </button>
              </div>

              {showManualVuelto ? (
                <div className="bill-tap-grid" style={{ marginTop: "0.35rem" }}>
                  {DENOMINACIONES.map((denom) => {
                    const count = desgloseSalida[denom] || 0
                    const disp = Number(cajaAbierta.desglose_actual?.[denom] || 0)
                    return (
                      <div key={`out-${denom}`} className="bill-tap-wrap">
                        <button
                          type="button"
                          disabled={disp <= count}
                          className={count > 0 ? "bill-tap-btn bill-tap-out-selected" : "bill-tap-btn"}
                          onClick={() => onTapBillOut(denom, 1)}
                        >
                          <span className="bill-tap-top">
                            <span>L {denom}</span>
                            {count > 0 ? <span className="bill-tap-count bill-tap-count-out">−{count}</span> : null}
                          </span>
                          <span className="bill-tap-avail">Disp: {disp}</span>
                        </button>
                        {count > 0 ? (
                          <button type="button" className="bill-tap-minus" onClick={() => onTapBillOut(denom, -1)}>
                            − Quitar 1
                          </button>
                        ) : null}
                      </div>
                    )
                  })}
                  <div className="bill-card" style={{ margin: 0 }}>
                    <span className="bill-denom">Monedas (L)</span>
                    <input
                      type="text"
                      inputMode="decimal"
                      placeholder="0.00"
                      value={desgloseSalida.monedas === "0.00" ? "" : desgloseSalida.monedas}
                      style={{ width: "100%", textAlign: "right", padding: "0.25rem 0.4rem" }}
                      onFocus={(e) => e.currentTarget.select()}
                      onChange={(e) =>
                        setDesgloseSalida((prev) => ({ ...prev, monedas: sanitizeMoneyInput(e.target.value) }))
                      }
                      onBlur={() =>
                        setDesgloseSalida((prev) => ({
                          ...prev,
                          monedas: formatMoneyBlur(prev.monedas) || "0.00",
                        }))
                      }
                    />
                    <span className="bill-sub">Disp: {money(Number(cajaAbierta.desglose_actual?.monedas || 0))}</span>
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.65rem", marginTop: "0.35rem" }}>
            <button type="button" className="button button-quiet" onClick={onClose}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving || !canOperate}>
              {saving ? "Emitiendo…" : "Emitir factura"}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
