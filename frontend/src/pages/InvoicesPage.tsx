import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { InvoiceSheet } from "../components/InvoiceSheet.tsx"
import type { Documento } from "../components/InvoiceSheet.tsx"

type Pendiente = {
  id: number
  producto_nombre: string
  unidad: string
  lote: string
  fecha_vencimiento: string | null
  vehiculo_nombre: string
  fecha: string
  despachado: string
  facturado: string
  pendiente: string
  precio: string | null
}

type Rango = {
  id: number
  tipo: string
  serie: string
  cai: string
  fecha_limite: string
  desde: number
  hasta: number
  siguiente: number
  activo: boolean
}

type Dia = {
  puntos: { id: number; code: string; name: string }[]
  clientes: {
    id: number
    nombre: string
    credito_habilitado: boolean
    limite_credito: string | null
    credito_usado: string
  }[]
  pendientes: Pendiente[]
  facturas: Documento[]
  empresa: string
  rangos: Rango[]
  cuenta: { facturas: number; saldo: string; limite: string | null; credito_habilitado: boolean } | null
  factura_id?: number
}

function hoy() {
  const now = new Date()
  const month = String(now.getMonth() + 1).padStart(2, "0")
  const day = String(now.getDate()).padStart(2, "0")
  return `${now.getFullYear()}-${month}-${day}`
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

export function InvoicesPage() {
  const { can } = useAuth()
  const canBill = can("facturacion.pdv", "operate")
  const [day, setDay] = useState(hoy)
  const [puntoId, setPuntoId] = useState("")
  const [clienteId, setClienteId] = useState("")
  const [dia, setDia] = useState<Dia | null>(null)
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const [efectivo, setEfectivo] = useState("")
  const [transferencia, setTransferencia] = useState("")
  const [serie, setSerie] = useState("")
  const [cai, setCai] = useState("")
  const [tipoFiscal, setTipoFiscal] = useState("FACTURA")
  const [limiteFiscal, setLimiteFiscal] = useState("")
  const [desde, setDesde] = useState("")
  const [hasta, setHasta] = useState("")
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (!can("facturacion.pdv")) return
    let cancel = false
    const params = new URLSearchParams()
    if (puntoId) params.set("punto", puntoId)
    if (clienteId) params.set("cliente", clienteId)
    const query = params.toString()
    api<Dia>(`/api/facturacion/facturas/${query ? `?${query}` : ""}`)
      .then((data) => {
        if (cancel) return
        setDia(data)
        setPuntoId((current) => current || (data.puntos[0] ? String(data.puntos[0].id) : ""))
      })
      .catch((cause: unknown) => {
        if (!cancel) setError(cause instanceof ApiError ? cause.message : "No se pudieron leer las facturas.")
      })
    return () => {
      cancel = true
    }
  }, [can, puntoId, clienteId, revision])

  if (!can("facturacion.pdv")) return <Navigate to="/" replace />

  const cliente = (dia?.clientes ?? []).find((item) => String(item.id) === clienteId) ?? null
  const pendientes = dia?.pendientes ?? []
  const total = pendientes.reduce((sum, line) => {
    const qty = Number(amounts[String(line.id)] || "0")
    const price = Number(line.precio ?? "NaN")
    if (!qty || Number.isNaN(price)) return sum
    return sum + Math.round(qty * price * 100) / 100
  }, 0)
  const pagado = (Number(efectivo) || 0) + (Number(transferencia) || 0)
  const saldo = Math.round((total - pagado) * 100) / 100
  const limite = Number(cliente?.limite_credito ?? "0")
  const usado = Number(cliente?.credito_usado ?? "0")
  const disponible = cliente?.credito_habilitado ? Math.round((limite - usado) * 100) / 100 : 0

  async function save(event: FormEvent) {
    event.preventDefault()
    setError("")
    setNotice("")
    const lineas = pendientes
      .filter((line) => Number(amounts[String(line.id)] || "0") > 0)
      .map((line) => ({ despacho_linea_id: line.id, cantidad: amounts[String(line.id)] }))
    if (lineas.length === 0) {
      setError("Indica una cantidad.")
      return
    }
    const pagos = []
    if (Number(efectivo) > 0) pagos.push({ forma: "efectivo", monto: efectivo })
    if (Number(transferencia) > 0) pagos.push({ forma: "transferencia", monto: transferencia })
    try {
      const saved = await api<Dia>("/api/facturacion/facturas/", {
        method: "POST",
        body: JSON.stringify({ punto_id: Number(puntoId), cliente_id: Number(clienteId), fecha: day, lineas, pagos }),
      })
      setDia(saved)
      setAmounts({})
      setEfectivo("")
      setTransferencia("")
      const issued = saved.facturas.find((item) => item.id === saved.factura_id)
      setNotice(issued ? `Quedó ${issued.codigo} por ${lempiras(issued.total)}.` : "La factura quedó registrada.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo facturar.")
    }
  }

  async function abonar(facturaId: number, forma: string, monto: string, referencia: string) {
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>(`/api/facturacion/facturas/${facturaId}/abonos/`, {
        method: "POST",
        body: JSON.stringify({ forma, monto, referencia }),
      })
      setDia(saved)
      setNotice("El abono quedó aplicado.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo abonar.")
    }
  }

  async function anular(facturaId: number, motivo: string) {
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>(`/api/facturacion/facturas/${facturaId}/anular/`, {
        method: "POST",
        body: JSON.stringify({ motivo }),
      })
      setDia(saved)
      setNotice("La factura quedó anulada y la cantidad volvió a estar pendiente.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo anular.")
    }
  }

  async function acreditar(facturaId: number, motivo: string, lineas: { factura_linea_id: number; cantidad: string }[]) {
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>(`/api/facturacion/facturas/${facturaId}/notas/`, {
        method: "POST",
        body: JSON.stringify({ motivo, fecha: day, lineas }),
      })
      setDia(saved)
      const notaId = (saved as Dia & { nota_id?: number }).nota_id
      const nota = saved.facturas.flatMap((item) => item.notas).find((item) => item.id === notaId)
      setNotice(nota ? `Quedó ${nota.codigo} por ${lempiras(nota.total)}.` : "La nota de crédito quedó registrada.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo emitir la nota.")
    }
  }

  async function guardarRango(event: FormEvent) {
    event.preventDefault()
    setError("")
    setNotice("")
    try {
      const saved = await api<Dia>("/api/facturacion/rangos/", {
        method: "POST",
        body: JSON.stringify({
          punto_id: Number(puntoId),
          cliente_id: clienteId ? Number(clienteId) : null,
          tipo: tipoFiscal,
          serie,
          cai,
          fecha_limite: limiteFiscal,
          desde,
          hasta,
        }),
      })
      setDia(saved)
      setSerie("")
      setCai("")
      setDesde("")
      setHasta("")
      setNotice("El rango fiscal quedó activo para este punto.")
      setRevision((current) => current + 1)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar el rango.")
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Facturación</p>
          <h1>Facturas del punto</h1>
          <p className="lede">
            Cada factura guarda cliente, RTN, condición, exenta, ISV y los pagos. Una nota de crédito corrige una parte.
            Anular exige motivo. El número fiscal sale del CAI que cargues en el punto; sin ese rango queda como documento
            operativo.
          </p>
        </div>
      </header>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? <p className="ok">{notice}</p> : null}
      <form className="filters" onSubmit={(event) => event.preventDefault()}>
        <label>
          Punto
          <select
            value={puntoId}
            onChange={(event) => {
              setPuntoId(event.target.value)
              setClienteId("")
              setAmounts({})
            }}
          >
            {(dia?.puntos ?? []).map((point) => (
              <option key={point.id} value={point.id}>
                {point.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Cliente
          <select required value={clienteId} onChange={(event) => setClienteId(event.target.value)}>
            <option value="">Elige un cliente</option>
            {(dia?.clientes ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.nombre}
              </option>
            ))}
          </select>
        </label>
        <label>
          Fecha
          <input type="date" value={day} onChange={(event) => setDay(event.target.value)} />
        </label>
      </form>
      {dia?.cuenta ? (
        <p className="account-banner">
          <span>
            Estado de cuenta · {dia.cuenta.facturas} factura{dia.cuenta.facturas === 1 ? "" : "s"} vigente
            {dia.cuenta.facturas === 1 ? "" : "s"} · saldo {lempiras(dia.cuenta.saldo)}
          </span>
          <span>
            {dia.cuenta.credito_habilitado
              ? `Límite ${lempiras(dia.cuenta.limite ?? "0")}`
              : "Sin crédito autorizado"}
          </span>
        </p>
      ) : null}
      <div className={canBill ? "users-layout" : "users-layout single"}>
        <section>
          <div className="table-wrap">
            <table>
              <caption>Pendiente de facturar</caption>
              <thead>
                <tr>
                  <th>Producto</th>
                  <th className="money">Pendiente</th>
                  <th className="money">Precio</th>
                  {canBill ? <th className="money">Cantidad</th> : null}
                </tr>
              </thead>
              <tbody>
                {pendientes.map((line) => (
                  <tr key={line.id}>
                    <td>
                      {line.producto_nombre}
                      <span className="perm-help">
                        {line.lote || "Sin lote"}
                        {line.fecha_vencimiento ? ` · vence ${fecha(line.fecha_vencimiento)}` : ""}
                        {` · ${line.vehiculo_nombre} ${fecha(line.fecha)}`}
                      </span>
                    </td>
                    <td className="money">{cantidad(line.pendiente, line.unidad)}</td>
                    <td className="money">{line.precio === null ? "—" : lempiras(line.precio)}</td>
                    {canBill ? (
                      <td className="money">
                        <input
                          className="count-input"
                          inputMode="decimal"
                          aria-label={`Cantidad ${line.producto_nombre}`}
                          value={amounts[String(line.id)] ?? ""}
                          onChange={(event) =>
                            setAmounts((current) => ({ ...current, [String(line.id)]: event.target.value }))
                          }
                        />
                      </td>
                    ) : null}
                  </tr>
                ))}
                {pendientes.length === 0 ? (
                  <tr>
                    <td colSpan={canBill ? 4 : 3}>Este punto no tiene producto pendiente de facturar.</td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          {(dia?.facturas ?? []).map((factura) => (
            <InvoiceSheet
              key={factura.id}
              factura={factura}
              empresa={dia?.empresa || "Distribuidora Pollo Rey"}
              canAct={canBill}
              onAnular={anular}
              onAbono={abonar}
              onNota={acreditar}
            />
          ))}
        </section>
        {canBill ? (
          <form className="user-form" onSubmit={save}>
            <h2>Cobrar</h2>
            <p className="perm-help">
              Total {lempiras(total)}. Pago {lempiras(pagado)}. Saldo {lempiras(saldo)}.
              {cliente?.credito_habilitado
                ? ` Crédito disponible ${lempiras(disponible)}.`
                : " Este cliente no tiene crédito: el pago tiene que cubrir el total."}
            </p>
            <label>
              Efectivo
              <input inputMode="decimal" value={efectivo} onChange={(event) => setEfectivo(event.target.value)} placeholder="0.00" />
            </label>
            <label>
              Transferencia
              <input
                inputMode="decimal"
                value={transferencia}
                onChange={(event) => setTransferencia(event.target.value)}
                placeholder="0.00"
              />
            </label>
            <button type="submit" className="button" disabled={!clienteId || total <= 0}>
              Facturar
            </button>
          </form>
        ) : null}
      </div>
      {canBill ? (
        <form className="user-form" onSubmit={guardarRango}>
          <h2>Rango fiscal del punto</h2>
          <p className="perm-help">
            {(dia?.rangos ?? []).some((rango) => rango.activo)
              ? (dia?.rangos ?? [])
                  .filter((rango) => rango.activo)
                  .map(
                    (rango) =>
                      `${rango.tipo} ${rango.serie} · siguiente ${String(rango.siguiente).padStart(8, "0")} · hasta ${String(rango.hasta).padStart(8, "0")} · CAI ${rango.cai}`,
                  )
                  .join(" ")
              : "Este punto no tiene CAI. Las facturas salen como documento operativo hasta que cargues el rango real."}
          </p>
          <label>
            Tipo
            <select value={tipoFiscal} onChange={(event) => setTipoFiscal(event.target.value)}>
              <option value="FACTURA">Factura</option>
              <option value="TALONARIO">Talonario</option>
            </select>
          </label>
          <label>
            Serie
            <input value={serie} onChange={(event) => setSerie(event.target.value)} />
          </label>
          <label>
            CAI
            <input value={cai} onChange={(event) => setCai(event.target.value)} />
          </label>
          <label>
            Fecha límite
            <input type="date" value={limiteFiscal} onChange={(event) => setLimiteFiscal(event.target.value)} />
          </label>
          <label>
            Desde
            <input inputMode="numeric" value={desde} onChange={(event) => setDesde(event.target.value)} />
          </label>
          <label>
            Hasta
            <input inputMode="numeric" value={hasta} onChange={(event) => setHasta(event.target.value)} />
          </label>
          <button type="submit" className="button" disabled={!puntoId}>
            Activar rango
          </button>
        </form>
      ) : null}
    </div>
  )
}
