import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"
import { useSearchParams } from "react-router-dom"

import { ApiError, api, fetchCuentasBancarias } from "../api.ts"
import { QuickGuideButton } from "../components/QuickGuideButton.tsx"
import { useAuth } from "../auth/useAuth.ts"
import { CajaChicaPanel } from "../components/CajaChicaPanel.tsx"
import { ConciliacionBancariaPanel } from "../components/ConciliacionBancariaPanel.tsx"
import { CuentasBancariasPanel } from "../components/CuentasBancariasPanel.tsx"
import { EstadoCuentaClienteModal } from "../components/EstadoCuentaClienteModal.tsx"
import { Modal } from "../components/Modal.tsx"
import { VouchersBancosPanel } from "../components/VouchersBancosPanel.tsx"
import { BANCOS_HONDURAS, TIPOS_PAGO_BANCO, nombreBanco } from "../constants/bancos.ts"
import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"
import { SmartNumberInput } from "../components/SmartNumberInput.tsx"
import type { CuentaBancaria, DesgloseMedios, IngresoPorCuenta } from "../types.ts"
import {
  BillDenominationInputs,
  DENOMINACIONES,
  emptyDesglose,
  hasAnyDesglose,
  sumDesglose,
  type DesgloseBilletes,
} from "../components/BillDenominationInputs.tsx"

type AlertaSencillo = {
  denominacion: string
  etiqueta: string
  cantidad_actual: number
  cantidad_minima: number
  faltante: number
}

type AlertaGlobal = {
  turno_id: number
  punto_id: number
  punto_nombre: string
  total_alertas: number
  alertas: AlertaSencillo[]
}

type TurnoCaja = {
  id: number
  punto_id: number
  punto_nombre: string
  estado: "abierta" | "cerrada" | "cierre_auto_pendiente"
  estado_label: string
  mantener_abierto_siguiente_dia?: boolean
  cierre_automatico?: boolean
  usuario_apertura: string
  fecha_apertura: string
  monto_inicial: string
  desglose_inicial: DesgloseBilletes
  desglose_actual: DesgloseBilletes
  desglose_actual_total: string
  desglose_cierre: DesgloseBilletes | null
  umbrales: Record<string, number>
  alertas_sencillo: AlertaSencillo[]
  tiene_alerta_sencillo: boolean
  ingresos_efectivo: string
  egresos_efectivo: string
  efectivo_esperado: string
  efectivo_contado: string | null
  transferencias_verificadas: string
  desglose_medios?: DesgloseMedios
  ingresos_por_cuenta?: IngresoPorCuenta[]
  diferencia_efectivo: string
  usuario_cierre: string
  fecha_cierre: string | null
  notas_cierre: string
}

type CajaPayload = {
  denominaciones: string[]
  umbrales_globales: Record<string, number>
  alertas_globales: AlertaGlobal[]
  puntos: { id: number; code: string; name: string }[]
  turnos: TurnoCaja[]
}

type CuentaCxC = {
  factura_id: number
  codigo: string
  numero_fiscal: string
  fecha: string
  fecha_vencimiento: string | null
  vencida: boolean
  dias_mora: number
  punto_nombre: string
  cliente_id: number
  cliente_codigo?: string
  cliente_nombre: string
  cliente_telefono: string
  total: string
  pagado: string
  saldo: string
}

type CxCPayload = {
  total_cartera: string
  total_vencido: string
  cuentas: CuentaCxC[]
}

function money(val: string | number | null | undefined) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

function fmtDate(val: string | null | undefined) {
  if (!val) return "—"
  const [y, m, d] = val.slice(0, 10).split("-")
  return `${d}/${m}/${y}`
}

function fmtDateTime(val: string | null | undefined) {
  if (!val) return "—"
  return new Date(val).toLocaleString("es-HN", { dateStyle: "short", timeStyle: "short" })
}

function DesgloseMediosYCuentas({
  desgloseMedios,
  ingresosPorCuenta,
  compact = false,
}: {
  desgloseMedios?: DesgloseMedios
  ingresosPorCuenta?: IngresoPorCuenta[]
  compact?: boolean
}) {
  if (!desgloseMedios && (!ingresosPorCuenta || ingresosPorCuenta.length === 0)) return null
  const mediosList = [
    { key: "efectivo", label: "Efectivo" },
    { key: "transferencia", label: "Transferencias" },
    { key: "deposito", label: "Depósitos" },
    { key: "voucher", label: "Vouchers (POS)" },
    { key: "cheque", label: "Cheques" },
  ]
  const cuentas = ingresosPorCuenta ?? []

  return (
    <div className="stack" style={{ marginTop: compact ? "0.65rem" : 0, gap: "0.65rem" }}>
      {desgloseMedios ? (
        <div>
          <p className="perm-help" style={{ margin: "0 0 0.35rem", fontWeight: 700 }}>
            Ingresos por medio de pago
          </p>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))",
              gap: "0.45rem",
            }}
          >
            {mediosList.map((m) => (
              <div
                key={m.key}
                style={{
                  padding: "0.45rem 0.65rem",
                  borderRadius: 8,
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-card-subtle)",
                }}
              >
                <div style={{ fontSize: "0.76rem", color: "var(--text-muted)" }}>{m.label}</div>
                <div style={{ fontWeight: 800, fontSize: "0.95rem", color: "var(--text-primary)" }}>
                  {money(desgloseMedios[m.key] ?? 0)}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {cuentas.length > 0 ? (
        <div>
          <p className="perm-help" style={{ margin: "0 0 0.35rem", fontWeight: 700 }}>
            Ingresos por cuenta bancaria del depósito
          </p>
          <div className="table-scroll">
            <table className="table-compact">
              <thead>
                <tr>
                  <th>Cuenta bancaria</th>
                  <th>Banco / N° Cuenta</th>
                  <th className="num">Pagos</th>
                  <th className="num">Total ingresado</th>
                </tr>
              </thead>
              <tbody>
                {cuentas.map((c, idx) => (
                  <tr key={`${c.cuenta_bancaria_id ?? "sin"}-${c.banco}-${idx}`}>
                    <td>
                      <strong>{c.nombre}</strong>
                    </td>
                    <td>
                      {c.banco ? nombreBanco(c.banco) : "—"}
                      {c.numero_cuenta ? <span className="code-mono"> · {c.numero_cuenta}</span> : null}
                    </td>
                    <td className="num">{c.cantidad_pagos}</td>
                    <td className="num">
                      <strong>{money(c.total)}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  )
}

export function CashPage() {
  const { user, can } = useAuth()
  const roleCode = user?.role?.code || ""
  const isAdminOrGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")
  const canViewCaja = can("caja.ver") || isAdminOrGerencia || roleCode === "facturacion" || roleCode === "contador"
  const canOperateCaja = can("caja.operar", "operate") || isAdminOrGerencia || roleCode === "facturacion"
  const isGerenciaOrContabilidad = isAdminOrGerencia || roleCode === "contador"

  const [searchParams] = useSearchParams()
  const initialTabParam = searchParams.get("tab")
  const [tab, setTab] = useState<"caja" | "cxc" | "caja_chica" | "conciliacion" | "cuentas_bancarias">(
    initialTabParam === "cxc" ||
      initialTabParam === "caja_chica" ||
      initialTabParam === "conciliacion" ||
      initialTabParam === "cuentas_bancarias"
      ? initialTabParam
      : "caja",
  )
  const [caja, setCaja] = useState<CajaPayload | null>(null)
  const [cxc, setCxc] = useState<CxCPayload | null>(null)
  const [cuentasBancarias, setCuentasBancarias] = useState<CuentaBancaria[]>([])
  const [estadoCuentaTarget, setEstadoCuentaTarget] = useState<{ id: number; nombre: string } | null>(null)
  const [desgloseTurnoTarget, setDesgloseTurnoTarget] = useState<TurnoCaja | null>(null)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")
  const [saving, setSaving] = useState(false)

  // Modal abrir caja (con desglose de billetes)
  const [showOpenModal, setShowOpenModal] = useState(false)
  const [puntoId, setPuntoId] = useState("")
  const [montoInicial, setMontoInicial] = useState("")
  const [desgloseInicial, setDesgloseInicial] = useState<DesgloseBilletes>(() => emptyDesglose())

  // Modal cerrar caja / arqueo (con desglose de billetes)
  const [closeTarget, setCloseTarget] = useState<TurnoCaja | null>(null)
  const [efectivoContado, setEfectivoContado] = useState("")
  const [desgloseCierre, setDesgloseCierre] = useState<DesgloseBilletes>(() => emptyDesglose())
  const [notasCierre, setNotasCierre] = useState("")

  // Modal egreso de caja
  const [egresoTarget, setEgresoTarget] = useState<TurnoCaja | null>(null)
  const [egresoMonto, setEgresoMonto] = useState("")
  const [egresoNota, setEgresoNota] = useState("")
  const [egresoDesglose, setEgresoDesglose] = useState<DesgloseBilletes>(() => emptyDesglose())

  // Modal cambio / reposición de sencillo
  const [cambioTarget, setCambioTarget] = useState<TurnoCaja | null>(null)
  const [cambioEnt, setCambioEnt] = useState<DesgloseBilletes>(() => emptyDesglose())
  const [cambioSal, setCambioSal] = useState<DesgloseBilletes>(() => emptyDesglose())
  const [cambioNota, setCambioNota] = useState("Reposición / cambio de sencillo")

  // Modal umbrales de sencillo bajo (Gerencia / Contabilidad)
  const [showUmbralesModal, setShowUmbralesModal] = useState(false)
  const [umbralPuntoId, setUmbralPuntoId] = useState("")
  const [umbralDraft, setUmbralDraft] = useState<Record<string, number>>({})

  // Modal abono CxC
  const [abonoTarget, setAbonoTarget] = useState<CuentaCxC | null>(null)
  const [abonoBanco, setAbonoBanco] = useState("atlantida")
  const [abonoCuentaBancariaId, setAbonoCuentaBancariaId] = useState("")
  const [abonoNumeroCheque, setAbonoNumeroCheque] = useState("")
  const [abonoBancoEmisorCheque, setAbonoBancoEmisorCheque] = useState("")
  const [abonoPagosExtra, setAbonoPagosExtra] = useState<
    {
      forma: string
      banco: string
      cuenta_bancaria_id: string
      numero_cheque: string
      banco_emisor_cheque: string
      monto: string
      referencia: string
    }[]
  >([])
  const [abonoMonto, setAbonoMonto] = useState("")
  const [abonoForma, setAbonoForma] = useState("efectivo")
  const [abonoRef, setAbonoRef] = useState("")

  const loadCuentasBancarias = useCallback(async () => {
    try {
      const res = await fetchCuentasBancarias()
      setCuentasBancarias(res.cuentas || [])
    } catch {
      setCuentasBancarias([])
    }
  }, [])

  const loadAll = useCallback(async () => {
    const [cRes, cxcRes] = await Promise.all([
      api<CajaPayload>("/api/caja/turnos/"),
      api<CxCPayload>("/api/cxc/"),
    ])
    setCaja(cRes)
    setCxc(cxcRes)
    if (!puntoId && cRes.puntos.length > 0) {
      setPuntoId(String(cRes.puntos[0].id))
    }
  }, [puntoId])

  useEffect(() => {
    void loadAll().catch((e: unknown) =>
      setError(e instanceof ApiError ? e.message : "No se pudo cargar Caja y Cuentas por Cobrar."),
    )
    void loadCuentasBancarias()
  }, [loadAll, loadCuentasBancarias])

  async function onOpenCaja(e: FormEvent) {
    e.preventDefault()
    if (!puntoId) {
      setError("Selecciona un punto de venta.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const payload: Record<string, unknown> = {
        punto_id: Number(puntoId),
        monto_inicial: hasAnyDesglose(desgloseInicial) ? sumDesglose(desgloseInicial).toFixed(2) : montoInicial,
        desglose_inicial: desgloseInicial,
      }
      await api("/api/caja/turnos/", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      setSuccess("Turno de caja abierto con inventario de billetes registrado.")
      setShowOpenModal(false)
      setMontoInicial("")
      setDesgloseInicial(emptyDesglose())
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo abrir la caja.")
    } finally {
      setSaving(false)
    }
  }

  async function onCloseCaja(e: FormEvent) {
    e.preventDefault()
    if (!closeTarget) return
    const usaDesgloseCheck = hasAnyDesglose(desgloseCierre)
    if (!usaDesgloseCheck && (!efectivoContado.trim() || !Number.isFinite(Number(efectivoContado)) || Number(efectivoContado) < 0)) {
      setError("Ingresa el efectivo físico contado total.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const usaDesglose = hasAnyDesglose(desgloseCierre)
      const contadoFinal = usaDesglose ? sumDesglose(desgloseCierre).toFixed(2) : efectivoContado
      const endpoint =
        closeTarget.estado === "cierre_auto_pendiente"
          ? `/api/caja/turnos/${closeTarget.id}/conciliar/`
          : `/api/caja/turnos/${closeTarget.id}/cerrar/`
      await api(endpoint, {
        method: "POST",
        body: JSON.stringify({
          efectivo_contado: contadoFinal,
          desglose_cierre: usaDesglose ? desgloseCierre : undefined,
          notas_cierre: notasCierre,
        }),
      })
      setSuccess(
        closeTarget.estado === "cierre_auto_pendiente"
          ? `Arqueo conciliado para ${closeTarget.punto_nombre}.`
          : `Arqueo y cierre de caja completado para ${closeTarget.punto_nombre}.`
      )
      setCloseTarget(null)
      setEfectivoContado("")
      setDesgloseCierre(emptyDesglose())
      setNotasCierre("")
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cerrar la caja.")
    } finally {
      setSaving(false)
    }
  }

  async function onToggleMantenerCajaAbierta(turno: TurnoCaja) {
    setSaving(true)
    setError("")
    setSuccess("")
    const nuevoValor = !turno.mantener_abierto_siguiente_dia
    try {
      await api(`/api/caja/turnos/${turno.id}/mantener-abierto/`, {
        method: "POST",
        body: JSON.stringify({ mantener_abierto_siguiente_dia: nuevoValor }),
      })
      setSuccess(
        nuevoValor
          ? `Caja ${turno.punto_nombre} marcada para mantenerse abierta al siguiente día.`
          : `Caja ${turno.punto_nombre} sujeta nuevamente a cierre automático.`
      )
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar la excepción de caja.")
    } finally {
      setSaving(false)
    }
  }

  async function onEgresoCaja(e: FormEvent) {
    e.preventDefault()
    if (!egresoTarget) return
    if (!egresoNota.trim()) {
      setError("Ingresa el motivo del egreso.")
      return
    }
    const usaDesgloseCheck = hasAnyDesglose(egresoDesglose)
    if (!usaDesgloseCheck && (!egresoMonto.trim() || !Number.isFinite(Number(egresoMonto)) || Number(egresoMonto) <= 0)) {
      setError("Ingresa un monto en efectivo mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const usaDesglose = hasAnyDesglose(egresoDesglose)
      await api(`/api/caja/turnos/${egresoTarget.id}/egresos/`, {
        method: "POST",
        body: JSON.stringify({
          monto: usaDesglose ? sumDesglose(egresoDesglose).toFixed(2) : egresoMonto,
          desglose_salida: usaDesglose ? egresoDesglose : undefined,
          nota: egresoNota,
        }),
      })
      setSuccess(`Egreso registrado en ${egresoTarget.punto_nombre}.`)
      setEgresoTarget(null)
      setEgresoMonto("")
      setEgresoNota("")
      setEgresoDesglose(emptyDesglose())
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el egreso.")
    } finally {
      setSaving(false)
    }
  }

  async function onCambioSencillo(e: FormEvent) {
    e.preventDefault()
    if (!cambioTarget) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/caja/turnos/${cambioTarget.id}/cambio/`, {
        method: "POST",
        body: JSON.stringify({
          desglose_entrada: cambioEnt,
          desglose_salida: cambioSal,
          nota: cambioNota,
        }),
      })
      setSuccess(`Cambio de sencillo actualizado en ${cambioTarget.punto_nombre}.`)
      setCambioTarget(null)
      setCambioEnt(emptyDesglose())
      setCambioSal(emptyDesglose())
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el cambio de sencillo.")
    } finally {
      setSaving(false)
    }
  }

  async function openUmbralesModal(selectedPunto = "") {
    setUmbralPuntoId(selectedPunto)
    setShowUmbralesModal(true)
    try {
      const qs = selectedPunto ? `?punto_id=${selectedPunto}` : ""
      const res = await api<{ umbrales: Record<string, number> }>(`/api/caja/umbrales/${qs}`)
      setUmbralDraft(res.umbrales)
    } catch {
      setUmbralDraft(caja?.umbrales_globales ?? {})
    }
  }

  async function onSaveUmbrales(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api("/api/caja/umbrales/", {
        method: "POST",
        body: JSON.stringify({
          punto_id: umbralPuntoId ? Number(umbralPuntoId) : null,
          umbrales: umbralDraft,
        }),
      })
      setSuccess("Umbrales mínimos de sencillo guardados correctamente.")
      setShowUmbralesModal(false)
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron guardar los umbrales.")
    } finally {
      setSaving(false)
    }
  }

  async function onAbonoCxC(e: FormEvent) {
    e.preventDefault()
    if (!abonoTarget) return
    const totalExtra = abonoPagosExtra.reduce((acc, p) => acc + (Number(p.monto) || 0), 0)
    if ((Number(abonoMonto) || 0) <= 0 && totalExtra <= 0) {
      setError("Ingresa un monto recibido mayor a cero.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const pagos: {
        forma: string
        monto: string
        referencia: string
        banco?: string
        cuenta_bancaria_id?: number
        numero_cheque?: string
        banco_emisor_cheque?: string
      }[] = []
      if (Number(abonoMonto) > 0) {
        pagos.push({
          forma: abonoForma,
          monto: abonoMonto,
          referencia: abonoRef,
          banco: abonoForma === "efectivo" ? "" : abonoBanco,
          cuenta_bancaria_id:
            abonoForma !== "efectivo" && abonoCuentaBancariaId ? Number(abonoCuentaBancariaId) : undefined,
          numero_cheque: abonoForma === "cheque" ? abonoNumeroCheque : undefined,
          banco_emisor_cheque: abonoForma === "cheque" ? abonoBancoEmisorCheque : undefined,
        })
      }
      for (const p of abonoPagosExtra) {
        if (Number(p.monto) > 0) {
          pagos.push({
            forma: p.forma,
            monto: p.monto,
            referencia: p.referencia,
            banco: p.banco,
            cuenta_bancaria_id: p.cuenta_bancaria_id ? Number(p.cuenta_bancaria_id) : undefined,
            numero_cheque: p.forma === "cheque" ? p.numero_cheque : undefined,
            banco_emisor_cheque: p.forma === "cheque" ? p.banco_emisor_cheque : undefined,
          })
        }
      }
      await api(`/api/facturacion/facturas/${abonoTarget.factura_id}/abonos/`, {
        method: "POST",
        body: JSON.stringify(
          pagos.length > 0
            ? { pagos }
            : {
                forma: abonoForma,
                monto: abonoMonto,
                referencia: abonoRef,
                banco: abonoForma === "efectivo" ? "" : abonoBanco,
                cuenta_bancaria_id:
                  abonoForma !== "efectivo" && abonoCuentaBancariaId ? Number(abonoCuentaBancariaId) : undefined,
                numero_cheque: abonoForma === "cheque" ? abonoNumeroCheque : undefined,
                banco_emisor_cheque: abonoForma === "cheque" ? abonoBancoEmisorCheque : undefined,
              },
        ),
      })
      setSuccess(`Abono registrado a factura ${abonoTarget.codigo} (${abonoTarget.cliente_nombre}).`)
      setAbonoTarget(null)
      setAbonoMonto("")
      setAbonoRef("")
      setAbonoCuentaBancariaId("")
      setAbonoNumeroCheque("")
      setAbonoBancoEmisorCheque("")
      setAbonoPagosExtra([])
      await loadAll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo registrar el abono.")
    } finally {
      setSaving(false)
    }
  }

  const cajasAbiertas = (caja?.turnos ?? []).filter((t) => t.estado === "abierta")
  const alertasGlobales = caja?.alertas_globales ?? []

  if (!canViewCaja) {
    return (
      <div className="page">
        <p className="notice" role="alert">
          No tienes permiso para acceder al módulo de Caja y Cuentas por Cobrar.
        </p>
      </div>
    )
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Tesorería y control de efectivo por denominación</p>
          <h1>Caja Operativa y Cuentas por Cobrar</h1>
          <p className="lede">
            Controla la apertura, inventario físico de billetes en tiempo real, alertas de sencillo bajo y arqueo de cierre por punto de venta.
          </p>
        </div>
        <div className="actions">
          <QuickGuideButton screen="caja" />
          {isGerenciaOrContabilidad ? (
            <button type="button" className="button button-quiet" onClick={() => void openUmbralesModal("")}>
              Umbrales de sencillo bajo
            </button>
          ) : null}
          {canOperateCaja ? (
            <button type="button" className="button" onClick={() => setShowOpenModal(true)}>
              + Abrir turno de caja
            </button>
          ) : null}
        </div>
      </header>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {alertasGlobales.length > 0 ? (
        <div className="low-change-banner" role="status" style={{ marginBottom: "1rem" }}>
          <strong>Alerta de Sencillo / Cambio Bajo ({alertasGlobales.length} {alertasGlobales.length === 1 ? "caja" : "cajas"})</strong>
          <div style={{ display: "grid", gap: "0.4rem" }}>
            {alertasGlobales.map((item) => (
              <div key={item.turno_id} style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                <strong>{item.punto_nombre}:</strong>
                <div className="low-change-chips">
                  {(item.alertas ?? []).map((al) => (
                    <span key={al.denominacion} className="low-change-chip">
                      {al.etiqueta}: {al.cantidad_actual} (mín. {al.cantidad_minima})
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <section className="kpi-strip" style={{ marginBottom: "1rem" }}>
        <div className="kpi-box">
          <p className="kpi-label">Cajas abiertas ahora</p>
          <p className="kpi-value">{cajasAbiertas.length}</p>
        </div>
        <div className="kpi-box">
          <p className="kpi-label">Alertas de sencillo bajo</p>
          <p className="kpi-value" style={{ color: alertasGlobales.length > 0 ? "#b45309" : "#15803d" }}>
            {alertasGlobales.reduce((acc, a) => acc + a.total_alertas, 0)}
          </p>
        </div>
        <div className="kpi-box kpi-gold">
          <p className="kpi-label">Total por cobrar (CxC)</p>
          <p className="kpi-value">{money(cxc?.total_cartera ?? 0)}</p>
        </div>
        <div className="kpi-box kpi-red">
          <p className="kpi-label">Cartera vencida</p>
          <p className="kpi-value">{money(cxc?.total_vencido ?? 0)}</p>
        </div>
      </section>

      <div className="tabs-bar" style={{ marginBottom: "1rem", flexWrap: "wrap" }}>
        <button type="button" className={tab === "caja" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("caja")}>
          Caja y Billetes ({caja?.turnos.length ?? 0})
        </button>
        <button type="button" className={tab === "cxc" ? "tab-btn tab-active" : "tab-btn"} onClick={() => setTab("cxc")}>
          Cuentas por Cobrar ({cxc?.cuentas.length ?? 0})
        </button>
        <button
          type="button"
          className={tab === "caja_chica" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("caja_chica")}
        >
          Caja Chica
        </button>
        <button
          type="button"
          className={tab === "conciliacion" ? "tab-btn tab-active" : "tab-btn"}
          onClick={() => setTab("conciliacion")}
        >
          Conciliación Bancaria
        </button>
        {isAdminOrGerencia ? (
          <button
            type="button"
            className={tab === "cuentas_bancarias" ? "tab-btn tab-active" : "tab-btn"}
            onClick={() => setTab("cuentas_bancarias")}
          >
            Cuentas Bancarias ({cuentasBancarias.length})
          </button>
        ) : null}
      </div>

      {tab === "caja" ? (
        <div className="stack">
          {cajasAbiertas.length > 0 ? (
            <section className="panel">
              <div className="page-head" style={{ marginBottom: "0.75rem" }}>
                <div>
                  <h2>Inventario físico de billetes en tiempo real</h2>
                  <p className="perm-help">
                    Unidades disponibles actualmente en cada caja abierta por punto de venta.
                  </p>
                </div>
              </div>
              <div className="stack">
                {cajasAbiertas.map((t) => (
                  <div
                    key={t.id}
                    style={{
                      padding: "0.9rem 1rem",
                      borderRadius: "10px",
                      border: t.tiene_alerta_sencillo ? "1px solid var(--alert-warning-border)" : "1px solid var(--border-subtle)",
                      background: "var(--bg-card)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "0.75rem",
                        flexWrap: "wrap",
                        marginBottom: "0.65rem",
                      }}
                    >
                      <div>
                        <strong style={{ fontSize: "1.05rem" }}>{t.punto_nombre}</strong>{" "}
                        <span className="badge-pill badge-ok">Abierta</span>{" "}
                        {t.tiene_alerta_sencillo ? (
                          <span className="badge-pill badge-warn">Sencillo bajo ({t.alertas_sencillo.length})</span>
                        ) : (
                          <span className="badge-pill badge-info">Cambio saludable</span>
                        )}
                        <div className="perm-help">
                          Abierta por {t.usuario_apertura} · Efectivo esperado: <strong>{money(t.efectivo_esperado)}</strong> ·
                          Contado en billetes: <strong>{money(t.desglose_actual_total)}</strong>
                        </div>
                      </div>
                      <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="button button-quiet"
                          onClick={() => {
                            setCambioTarget(t)
                            setCambioEnt(emptyDesglose())
                            setCambioSal(emptyDesglose())
                          }}
                        >
                          Cambiar sencillo
                        </button>
                        <button
                          type="button"
                          className="button button-quiet"
                          onClick={() => {
                            setEgresoTarget(t)
                            setEgresoMonto("")
                            setEgresoNota("")
                            setEgresoDesglose(emptyDesglose())
                          }}
                        >
                          Registrar egreso
                        </button>
                        <button
                          type="button"
                          className="button"
                          onClick={() => {
                            setCloseTarget(t)
                            setEfectivoContado(t.efectivo_esperado)
                            setDesgloseCierre({ ...t.desglose_actual })
                          }}
                        >
                          Cerrar y arquear
                        </button>
                      </div>
                    </div>

                    <div className="bill-grid">
                      {DENOMINACIONES.map((denom) => {
                        const qty = Number(t.desglose_actual?.[denom] || 0)
                        const min = Number(t.umbrales?.[denom] || 0)
                        const isLow = min > 0 && qty < min
                        const isZero = min > 0 && qty === 0
                        return (
                          <div
                            key={denom}
                            className={
                              isZero ? "bill-card bill-critical" : isLow ? "bill-card bill-low" : "bill-card"
                            }
                          >
                            <div className="bill-denom">
                              <span>L {denom}</span>
                              {min > 0 ? <span className="bill-sub">mín {min}</span> : null}
                            </div>
                            <div className="bill-qty">{qty} u.</div>
                            <div className="bill-sub">{money(qty * Number(denom))}</div>
                          </div>
                        )
                      })}
                      <div className="bill-card">
                        <div className="bill-denom">
                          <span>Monedas</span>
                        </div>
                        <div className="bill-qty">{money(t.desglose_actual?.monedas || 0)}</div>
                        <div className="bill-sub">Fraccionario</div>
                      </div>
                    </div>

                    <DesgloseMediosYCuentas
                      desgloseMedios={t.desglose_medios}
                      ingresosPorCuenta={t.ingresos_por_cuenta}
                      compact
                    />
                  </div>
                ))}
              </div>
            </section>
          ) : null}

          <section className="panel">
            <h2>Historial de turnos de caja</h2>
            <div className="table-scroll">
              <table className="table-compact">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Punto de venta</th>
                    <th>Apertura</th>
                    <th className="num">Fondo inicial</th>
                    <th className="num">Efectivo esperado</th>
                    <th className="num">Transferencias</th>
                    <th className="num">Diferencia</th>
                    <th>Estado</th>
                    <th>Acción</th>
                  </tr>
                </thead>
                <tbody>
                  {!caja || caja.turnos.length === 0 ? (
                    <tr>
                      <td colSpan={9}>No hay turnos de caja registrados. Pulsa "+ Abrir turno de caja" para iniciar.</td>
                    </tr>
                  ) : (
                    (caja.turnos ?? []).map((t, idx) => (
                      <tr key={t.id}>
                        <td className="muted">{idx + 1}</td>
                        <td>
                          <strong>{t.punto_nombre}</strong>
                        </td>
                        <td>
                          <div>{fmtDateTime(t.fecha_apertura)}</div>
                          <div className="perm-help">{t.usuario_apertura}</div>
                        </td>
                        <td className="num">{money(t.monto_inicial)}</td>
                        <td className="num">
                          <strong>{money(t.efectivo_esperado)}</strong>
                        </td>
                        <td className="num">
                          <span className="badge-pill badge-info">{money(t.transferencias_verificadas)}</span>
                        </td>
                        <td className="num">
                          {t.estado === "cerrada" || t.estado === "cierre_auto_pendiente" ? (
                            <strong style={{ color: Number(t.diferencia_efectivo) < 0 ? "#b91c1c" : "#15803d" }}>
                              {money(t.diferencia_efectivo)}
                            </strong>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>
                          <span
                            className={
                              t.estado === "abierta"
                                ? "badge-pill badge-ok"
                                : t.estado === "cierre_auto_pendiente"
                                  ? "badge-pill badge-warn"
                                  : "badge-pill badge-muted"
                            }
                          >
                            {t.estado_label}
                          </span>
                        </td>
                        <td>
                          {t.estado === "abierta" ? (
                            canOperateCaja || isGerenciaOrContabilidad ? (
                              <div className="table-actions">
                                {canOperateCaja ? (
                                  <button
                                    type="button"
                                    className="button button-sm"
                                    onClick={() => {
                                      setCloseTarget(t)
                                      setEfectivoContado(t.efectivo_esperado)
                                      setDesgloseCierre({ ...t.desglose_actual })
                                    }}
                                  >
                                    Cerrar y arquear
                                  </button>
                                ) : null}
                                <button
                                  type="button"
                                  className={t.mantener_abierto_siguiente_dia ? "button button-sm" : "button button-quiet button-sm"}
                                  disabled={saving}
                                  onClick={() => void onToggleMantenerCajaAbierta(t)}
                                >
                                  {t.mantener_abierto_siguiente_dia ? "Excepción: Mantener abierto" : "Mantener abierto mañana"}
                                </button>
                                <button
                                  type="button"
                                  className="button button-quiet button-sm"
                                  onClick={() => setDesgloseTurnoTarget(t)}
                                >
                                  Desglose
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                className="button button-quiet button-sm"
                                onClick={() => setDesgloseTurnoTarget(t)}
                              >
                                Desglose
                              </button>
                            )
                          ) : t.estado === "cierre_auto_pendiente" ? (
                            canOperateCaja || isGerenciaOrContabilidad ? (
                              <div className="table-actions">
                                <button
                                  type="button"
                                  className="button button-sm"
                                  onClick={() => {
                                    setCloseTarget(t)
                                    setEfectivoContado(t.efectivo_esperado)
                                    setDesgloseCierre({ ...t.desglose_actual })
                                  }}
                                >
                                  Conciliar / Arquear
                                </button>
                                <button
                                  type="button"
                                  className="button button-quiet button-sm"
                                  onClick={() => setDesgloseTurnoTarget(t)}
                                >
                                  Desglose
                                </button>
                                <span className="perm-help">{fmtDateTime(t.fecha_cierre)}</span>
                              </div>
                            ) : (
                              <div className="table-actions">
                                <button
                                  type="button"
                                  className="button button-quiet button-sm"
                                  onClick={() => setDesgloseTurnoTarget(t)}
                                >
                                  Desglose
                                </button>
                                <span className="perm-help">{fmtDateTime(t.fecha_cierre)}</span>
                              </div>
                            )
                          ) : (
                            <div className="table-actions">
                              <button
                                type="button"
                                className="button button-quiet button-sm"
                                onClick={() => setDesgloseTurnoTarget(t)}
                              >
                                Desglose
                              </button>
                              <span className="perm-help">{fmtDateTime(t.fecha_cierre)}</span>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : null}

      {tab === "cxc" ? (
        <section className="panel">
          <h2>Cartera de Cuentas por Cobrar (Clientes)</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Cliente</th>
                  <th>Factura</th>
                  <th>Fecha / Vencimiento</th>
                  <th className="num">Total</th>
                  <th className="num">Pagado</th>
                  <th className="num">Saldo pendiente</th>
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {!cxc || cxc.cuentas.length === 0 ? (
                  <tr>
                    <td colSpan={8}>No hay facturas al crédito pendientes de cobro.</td>
                  </tr>
                ) : (
                  (cxc.cuentas ?? []).map((c, idx) => (
                    <tr key={c.factura_id}>
                      <td className="muted">{idx + 1}</td>
                      <td>
                        <strong>{c.cliente_nombre}</strong>
                        <div className="perm-help">
                          {c.cliente_telefono || "Sin teléfono"} · {c.punto_nombre}
                        </div>
                      </td>
                      <td className="code-mono">{c.numero_fiscal}</td>
                      <td>
                        <div>{fmtDate(c.fecha)}</div>
                        <div className="perm-help">
                          Vence: {fmtDate(c.fecha_vencimiento)}{" "}
                          {c.vencida ? <span className="badge-pill badge-danger">Mora {c.dias_mora}d</span> : null}
                        </div>
                      </td>
                      <td className="num">{money(c.total)}</td>
                      <td className="num">{money(c.pagado)}</td>
                      <td className="num">
                        <strong>{money(c.saldo)}</strong>
                      </td>
                      <td>
                        <div className="table-actions">
                          <button
                            type="button"
                            className="button"
                            onClick={() => {
                              setAbonoTarget(c)
                              setAbonoMonto(c.saldo)
                              setAbonoForma("efectivo")
                              setAbonoCuentaBancariaId("")
                              setAbonoBanco("atlantida")
                              setAbonoNumeroCheque("")
                              setAbonoBancoEmisorCheque("")
                              setAbonoRef("")
                              setAbonoPagosExtra([])
                            }}
                          >
                            Cobrar abono
                          </button>
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() =>
                              setEstadoCuentaTarget({ id: c.cliente_id, nombre: c.cliente_nombre })
                            }
                          >
                            Estado de cuenta
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {tab === "caja_chica" ? <CajaChicaPanel /> : null}

      {tab === "conciliacion" ? <ConciliacionBancariaPanel /> : null}

      {tab === "cuentas_bancarias" && isAdminOrGerencia ? (
        <CuentasBancariasPanel onChanged={() => void loadCuentasBancarias()} />
      ) : null}

      {/* Modal bloqueante: Abrir turno de caja con desglose de billetes */}
      {showOpenModal && caja ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Caja operativa · Conteo inicial</p>
                <h2>Abrir turno de caja</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowOpenModal(false)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onOpenCaja} noValidate>
                <div className="filter-grid">
                  <label>
                    Punto de venta *
                    <select value={puntoId} onChange={(e) => setPuntoId(e.target.value)} required>
                      {(caja.puntos ?? []).map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Fondo inicial total (L)
                    <input
                      type="text"
                      inputMode="decimal"
                      placeholder="0.00"
                      value={hasAnyDesglose(desgloseInicial) ? sumDesglose(desgloseInicial).toFixed(2) : montoInicial}
                      readOnly={hasAnyDesglose(desgloseInicial)}
                      onChange={(e) => setMontoInicial(sanitizeMoneyInput(e.target.value))}
                      onBlur={() => setMontoInicial((v) => formatMoneyBlur(v))}
                    />
                  </label>
                </div>

                <BillDenominationInputs
                  label="Conteo físico de billetes y monedas al abrir"
                  value={desgloseInicial}
                  onChange={setDesgloseInicial}
                />

                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowOpenModal(false)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Abriendo…" : "Abrir caja"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal bloqueante: Cierre y arqueo de caja por denominación */}
      {closeTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Arqueo y cierre de turno</p>
                <h2>Cerrar caja · {closeTarget.punto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setCloseTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <div className="kpi-strip" style={{ marginBottom: "0.75rem" }}>
                <div className="kpi-box">
                  <p className="kpi-label">Efectivo esperado</p>
                  <p className="kpi-value">{money(closeTarget.efectivo_esperado)}</p>
                </div>
                <div className="kpi-box kpi-gold">
                  <p className="kpi-label">Transferencias bancarias</p>
                  <p className="kpi-value">{money(closeTarget.transferencias_verificadas)}</p>
                </div>
              </div>
              <DesgloseMediosYCuentas
                desgloseMedios={closeTarget.desglose_medios}
                ingresosPorCuenta={closeTarget.ingresos_por_cuenta}
              />
              <form className="stack" style={{ marginTop: "0.75rem" }} onSubmit={onCloseCaja} noValidate>
                <BillDenominationInputs
                  label="Conteo físico de billetes al cierre"
                  value={desgloseCierre}
                  onChange={(next) => {
                    setDesgloseCierre(next)
                    if (hasAnyDesglose(next)) {
                      setEfectivoContado(sumDesglose(next).toFixed(2))
                    }
                  }}
                />
                <label>
                  Efectivo físico contado total (L) *
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={hasAnyDesglose(desgloseCierre) ? sumDesglose(desgloseCierre).toFixed(2) : efectivoContado}
                    readOnly={hasAnyDesglose(desgloseCierre)}
                    onChange={(e) => setEfectivoContado(sanitizeMoneyInput(e.target.value))}
                    onBlur={() => setEfectivoContado((v) => formatMoneyBlur(v))}
                    required
                  />
                </label>
                <p className="perm-help">
                  Diferencia estimada:{" "}
                  <strong>
                    {money(
                      (hasAnyDesglose(desgloseCierre) ? sumDesglose(desgloseCierre) : Number(efectivoContado) || 0) -
                        Number(closeTarget.efectivo_esperado),
                    )}
                  </strong>
                </p>
                <label>
                  Observaciones de cierre
                  <input
                    value={notasCierre}
                    onChange={(e) => setNotasCierre(e.target.value)}
                    placeholder="Detalle de billetes o diferencias"
                  />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setCloseTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Cerrando…" : "Confirmar cierre de caja"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal: Egreso de caja */}
      {egresoTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 640 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Salida de efectivo</p>
                <h2>Registrar egreso · {egresoTarget.punto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setEgresoTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onEgresoCaja} noValidate>
                <label>
                  Motivo del egreso *
                  <input
                    value={egresoNota}
                    onChange={(e) => setEgresoNota(e.target.value)}
                    placeholder="Ej. Compra de bolsas, combustible, pago menor…"
                    required
                  />
                </label>
                <label>
                  Monto en efectivo (L) *
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={hasAnyDesglose(egresoDesglose) ? sumDesglose(egresoDesglose).toFixed(2) : egresoMonto}
                    readOnly={hasAnyDesglose(egresoDesglose)}
                    onChange={(e) => setEgresoMonto(sanitizeMoneyInput(e.target.value))}
                    onBlur={() => setEgresoMonto((v) => formatMoneyBlur(v))}
                    required
                  />
                </label>
                <BillDenominationInputs
                  label="Billetes entregados en el egreso (opcional)"
                  value={egresoDesglose}
                  onChange={setEgresoDesglose}
                  available={egresoTarget.desglose_actual}
                  compact
                />
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setEgresoTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Registrar egreso"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal: Cambio / reposición de sencillo */}
      {cambioTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 680 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Control de sencillo</p>
                <h2>Cambiar billetes · {cambioTarget.punto_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setCambioTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onCambioSencillo} noValidate>
                <p className="perm-help" style={{ margin: 0 }}>
                  Registra un intercambio de billetes (ej. sacar 1 billete de L 500 e ingresar 25 billetes de L 20). Los totales deben ser iguales.
                </p>
                <BillDenominationInputs label="Billetes que ENTRAN a caja (sencillo)" value={cambioEnt} onChange={setCambioEnt} compact />
                <BillDenominationInputs
                  label="Billetes que SALEN de caja"
                  value={cambioSal}
                  onChange={setCambioSal}
                  available={cambioTarget.desglose_actual}
                  compact
                />
                <label>
                  Nota
                  <input value={cambioNota} onChange={(e) => setCambioNota(e.target.value)} />
                </label>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setCambioTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Aplicando…" : "Aplicar cambio de billetes"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal: Configurar umbrales de sencillo bajo */}
      {showUmbralesModal && caja ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 620 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Gerencia y Contabilidad</p>
                <h2>Umbrales mínimos de sencillo bajo</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setShowUmbralesModal(false)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <form className="stack" onSubmit={onSaveUmbrales} noValidate>
                <label>
                  Alcance de la regla
                  <select
                    value={umbralPuntoId}
                    onChange={(e) => {
                      void openUmbralesModal(e.target.value)
                    }}
                  >
                    <option value="">Global (todos los puntos de venta)</option>
                    {(caja.puntos ?? []).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="bill-grid">
                  {DENOMINACIONES.map((denom) => (
                    <label key={denom} className="bill-card" style={{ margin: 0 }}>
                      <span className="bill-denom">L {denom}</span>
                      <SmartNumberInput
                        decimals={0}
                        min={0}
                        style={{ width: "100%", textAlign: "right" }}
                        value={umbralDraft[denom] || ""}
                        placeholder="0"
                        onChange={(val) =>
                          setUmbralDraft((prev) => ({
                            ...prev,
                            [denom]: Math.max(0, Math.floor(Number(val) || 0)),
                          }))
                        }
                      />
                      <span className="bill-sub">mín. billetes</span>
                    </label>
                  ))}
                </div>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setShowUmbralesModal(false)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Guardando…" : "Guardar umbrales"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      {/* Modal bloqueante: Cobrar abono CxC */}
      <VouchersBancosPanel mode="clientes" title="Recepción de Vouchers y Transferencias de Clientes" />
      {can("compras.ver") || isAdminOrGerencia ? (
        <VouchersBancosPanel mode="proveedores" title="Vouchers y Transferencias de Pagos a Proveedores" />
      ) : null}

      {abonoTarget ? (
        <div className="modal-backdrop-blocking" role="dialog" aria-modal="true">
          <div className="modal-window-blocking" style={{ maxWidth: 500 }}>
            <div className="modal-header-blocking">
              <div>
                <p className="eyebrow">Cuentas por cobrar</p>
                <h2>Cobrar abono · {abonoTarget.cliente_nombre}</h2>
              </div>
              <button type="button" className="button button-quiet" onClick={() => setAbonoTarget(null)}>
                Cancelar
              </button>
            </div>
            <div className="modal-body-blocking">
              <p className="perm-help" style={{ marginBottom: "0.75rem" }}>
                Factura <strong>{abonoTarget.numero_fiscal}</strong> · Saldo pendiente: <strong>{money(abonoTarget.saldo)}</strong>
              </p>
              <form className="stack" onSubmit={onAbonoCxC} noValidate>
                <label>
                  Monto recibido (L) *
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="0.00"
                    value={abonoMonto}
                    onChange={(e) => setAbonoMonto(sanitizeMoneyInput(e.target.value))}
                    onBlur={() => setAbonoMonto((v) => formatMoneyBlur(v))}
                    required
                  />
                </label>
                <label>
                  Forma de cobro
                  <select
                    value={abonoForma}
                    onChange={(e) => {
                      const nextForma = e.target.value
                      setAbonoForma(nextForma)
                      if (nextForma === "efectivo") {
                        setAbonoCuentaBancariaId("")
                        setAbonoNumeroCheque("")
                        setAbonoBancoEmisorCheque("")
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
                {abonoForma !== "efectivo" ? (
                  <>
                    <label>
                      Cuenta bancaria del depósito
                      <select
                        value={abonoCuentaBancariaId}
                        onChange={(e) => {
                          const cbId = e.target.value
                          setAbonoCuentaBancariaId(cbId)
                          const cb = cuentasBancarias.find((c) => String(c.id) === cbId)
                          if (cb) setAbonoBanco(cb.banco)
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
                    {!abonoCuentaBancariaId ? (
                      <label>
                        Banco
                        <select value={abonoBanco} onChange={(e) => setAbonoBanco(e.target.value)}>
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
                {abonoForma === "cheque" ? (
                  <div className="filter-grid">
                    <label>
                      Número de cheque
                      <input
                        value={abonoNumeroCheque}
                        onChange={(e) => setAbonoNumeroCheque(e.target.value)}
                        placeholder="Ej. CHQ-00123"
                      />
                    </label>
                    <label>
                      Banco emisor
                      <input
                        value={abonoBancoEmisorCheque}
                        onChange={(e) => setAbonoBancoEmisorCheque(e.target.value)}
                        placeholder="Ej. Banco Ficohsa"
                      />
                    </label>
                  </div>
                ) : null}
                <label>
                  Referencia (opcional)
                  <input value={abonoRef} onChange={(e) => setAbonoRef(e.target.value)} placeholder="# Comprobante" />
                </label>
                <div style={{ border: "1px solid var(--border, #e5e7eb)", borderRadius: 8, padding: "0.6rem" }}>
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      marginBottom: "0.4rem",
                      gap: "0.4rem",
                      flexWrap: "wrap",
                    }}
                  >
                    <strong style={{ fontSize: "0.85rem" }}>
                      Desglose adicional (Vouchers / Transferencias / Cheques)
                    </strong>
                    <div style={{ display: "flex", gap: "0.35rem" }}>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => {
                          const firstCb = cuentasBancarias[0]
                          setAbonoPagosExtra([
                            ...abonoPagosExtra,
                            {
                              forma: "voucher",
                              banco: firstCb ? firstCb.banco : "atlantida",
                              cuenta_bancaria_id: firstCb ? String(firstCb.id) : "",
                              numero_cheque: "",
                              banco_emisor_cheque: "",
                              monto: "",
                              referencia: "",
                            },
                          ])
                        }}
                      >
                        + Agregar banco
                      </button>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => {
                          const firstCb = cuentasBancarias[0]
                          setAbonoPagosExtra([
                            ...abonoPagosExtra,
                            {
                              forma: "cheque",
                              banco: firstCb ? firstCb.banco : "atlantida",
                              cuenta_bancaria_id: firstCb ? String(firstCb.id) : "",
                              numero_cheque: "",
                              banco_emisor_cheque: "",
                              monto: "",
                              referencia: "",
                            },
                          ])
                        }}
                      >
                        + Agregar cheque
                      </button>
                    </div>
                  </div>
                  {abonoPagosExtra.map((p, idx) => (
                    <div
                      key={idx}
                      className="filter-grid"
                      style={{
                        marginBottom: "0.45rem",
                        paddingTop: idx > 0 ? "0.45rem" : 0,
                        borderTop: idx > 0 ? "1px dashed #e2e8f0" : undefined,
                        alignItems: "end",
                      }}
                    >
                      <label>
                        Tipo
                        <select
                          value={p.forma}
                          onChange={(e) => {
                            const next = [...abonoPagosExtra]
                            next[idx] = { ...p, forma: e.target.value }
                            setAbonoPagosExtra(next)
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
                          value={p.cuenta_bancaria_id}
                          onChange={(e) => {
                            const cbId = e.target.value
                            const cb = cuentasBancarias.find((c) => String(c.id) === cbId)
                            const next = [...abonoPagosExtra]
                            next[idx] = {
                              ...p,
                              cuenta_bancaria_id: cbId,
                              banco: cb ? cb.banco : p.banco,
                            }
                            setAbonoPagosExtra(next)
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
                      {!p.cuenta_bancaria_id ? (
                        <label>
                          Banco
                          <select
                            value={p.banco}
                            onChange={(e) => {
                              const next = [...abonoPagosExtra]
                              next[idx] = { ...p, banco: e.target.value }
                              setAbonoPagosExtra(next)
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
                      {p.forma === "cheque" ? (
                        <>
                          <label>
                            Número de cheque
                            <input
                              placeholder="Ej. CHQ-00123"
                              value={p.numero_cheque}
                              onChange={(e) => {
                                const next = [...abonoPagosExtra]
                                next[idx] = { ...p, numero_cheque: e.target.value }
                                setAbonoPagosExtra(next)
                              }}
                            />
                          </label>
                          <label>
                            Banco emisor
                            <input
                              placeholder="Ej. Banco Ficohsa"
                              value={p.banco_emisor_cheque}
                              onChange={(e) => {
                                const next = [...abonoPagosExtra]
                                next[idx] = { ...p, banco_emisor_cheque: e.target.value }
                                setAbonoPagosExtra(next)
                              }}
                            />
                          </label>
                        </>
                      ) : null}
                      <label>
                        Monto (L)
                        <input
                          inputMode="decimal"
                          placeholder="0.00"
                          value={p.monto}
                          onChange={(e) => {
                            const next = [...abonoPagosExtra]
                            next[idx] = { ...p, monto: sanitizeMoneyInput(e.target.value) }
                            setAbonoPagosExtra(next)
                          }}
                        />
                      </label>
                      <label>
                        Referencia
                        <input
                          placeholder="# Ref"
                          value={p.referencia}
                          onChange={(e) => {
                            const next = [...abonoPagosExtra]
                            next[idx] = { ...p, referencia: e.target.value }
                            setAbonoPagosExtra(next)
                          }}
                        />
                      </label>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => setAbonoPagosExtra(abonoPagosExtra.filter((_, i) => i !== idx))}
                      >
                        Quitar
                      </button>
                    </div>
                  ))}
                </div>
                <div className="actions" style={{ justifyContent: "flex-end" }}>
                  <button type="button" className="button button-quiet" onClick={() => setAbonoTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={saving}>
                    {saving ? "Registrando…" : "Registrar abono"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        </div>
      ) : null}

      <EstadoCuentaClienteModal
        open={Boolean(estadoCuentaTarget)}
        clienteId={estadoCuentaTarget?.id ?? null}
        clienteNombreFallback={estadoCuentaTarget?.nombre}
        onClose={() => setEstadoCuentaTarget(null)}
      />

      <Modal
        open={Boolean(desgloseTurnoTarget)}
        onClose={() => setDesgloseTurnoTarget(null)}
        title={
          desgloseTurnoTarget
            ? `Desglose de ingresos · ${desgloseTurnoTarget.punto_nombre} (${fmtDateTime(desgloseTurnoTarget.fecha_apertura)})`
            : "Desglose de turno"
        }
        maxWidthClass="max-w-2xl"
      >
        {desgloseTurnoTarget ? (
          <div className="stack">
            <div className="kpi-strip" style={{ margin: 0 }}>
              <div className="kpi-box">
                <p className="kpi-label">Fondo inicial</p>
                <p className="kpi-value">{money(desgloseTurnoTarget.monto_inicial)}</p>
              </div>
              <div className="kpi-box">
                <p className="kpi-label">Efectivo esperado</p>
                <p className="kpi-value">{money(desgloseTurnoTarget.efectivo_esperado)}</p>
              </div>
              <div className="kpi-box kpi-gold">
                <p className="kpi-label">Diferencia</p>
                <p className="kpi-value">{money(desgloseTurnoTarget.diferencia_efectivo)}</p>
              </div>
            </div>
            <DesgloseMediosYCuentas
              desgloseMedios={desgloseTurnoTarget.desglose_medios}
              ingresosPorCuenta={desgloseTurnoTarget.ingresos_por_cuenta}
            />
          </div>
        ) : null}
      </Modal>
    </div>
  )
}
