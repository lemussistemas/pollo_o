import { useCallback, useEffect, useState } from "react"

import { ApiError, api } from "../api.ts"
import { getLocalDateISO } from "../date.ts"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

type FacturaResumen = {
  id: number
  codigo: string
  fecha: string
  cliente_nombre: string
  total: string
  lineas: {
    id: number
    descripcion: string
    cantidad: string
    precio: string
    importe: string
  }[]
}

type ProductoReemplazo = {
  id: number
  codigo: string
  nombre: string
  unidad: string
  precio_base: string
  tasa_impuesto: string
}

type DevolucionClienteItem = {
  id: number
  codigo: string
  factura_id: number
  factura_codigo: string
  factura_fecha: string
  cliente_nombre: string
  fecha_solicitud: string
  es_dia_diferente: boolean
  motivo: string
  estado: "pendiente" | "resuelta" | "rechazada"
  estado_label: string
  decision: string
  decision_label: string
  destino_producto: string
  destino_producto_label: string
  tratamiento_contable: string
  forma_reembolso: string
  monto_devuelto: string
  producto_reemplazo_nombre: string
  cantidad_reemplazo: string
  monto_reemplazo: string
  nota_credito_codigo: string
  comentario_gerencia: string
  solicitado_por_nombre: string
  resuelto_por_nombre: string
  lineas: {
    id: number
    producto_nombre: string
    unidad: string
    cantidad: string
    importe: string
  }[]
}

function money(val: string | number) {
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

export function DevolucionClientePanel({
  facturasVigentes,
  onResolved,
}: {
  facturasVigentes: FacturaResumen[]
  onResolved?: () => void
}) {
  const [devoluciones, setDevoluciones] = useState<DevolucionClienteItem[]>([])
  const [productosReemplazo, setProductosReemplazo] = useState<ProductoReemplazo[]>([])
  const [puedeDecidir, setPuedeDecidir] = useState(false)

  // Nueva solicitud
  const [facturaId, setFacturaId] = useState("")
  const [motivo, setMotivo] = useState("")
  const [cantidades, setCantidades] = useState<Record<number, string>>({})

  // Resolución manual Gerencia
  const [resolviendoId, setResolviendoId] = useState<number | null>(null)
  const [decision, setDecision] = useState<"cambio_mismo_producto" | "cambio_otro_producto" | "devolver_dinero">("cambio_mismo_producto")
  const [destinoProducto, setDestinoProducto] = useState<"perdida_merma" | "reingreso_inventario">("perdida_merma")
  const [prodReemplazoId, setProdReemplazoId] = useState("")
  const [cantReemplazo, setCantReemplazo] = useState("")
  const [formaReembolso, setFormaReembolso] = useState("efectivo")
  const [bancoReembolso, setBancoReembolso] = useState("atlantida")
  const [comentarioGer, setComentarioGer] = useState("")

  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  const cargar = useCallback(async () => {
    try {
      const res = await api<{
        puede_decidir: boolean
        devoluciones: DevolucionClienteItem[]
        productos_reemplazo: ProductoReemplazo[]
      }>("/api/facturacion/devoluciones-clientes/")
      setPuedeDecidir(Boolean(res.puede_decidir))
      setDevoluciones(res.devoluciones || [])
      setProductosReemplazo(res.productos_reemplazo || [])
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar las devoluciones de clientes.")
    }
  }, [])

  useEffect(() => {
    void cargar()
  }, [cargar])

  const facturaSel = facturasVigentes.find((f) => String(f.id) === facturaId) ?? null
  const hoyStr = getLocalDateISO()
  const esDiaDif = Boolean(facturaSel && facturaSel.fecha !== hoyStr)

  async function onCrearSolicitud(e: React.FormEvent) {
    e.preventDefault()
    if (!facturaSel) {
      setError("Selecciona una factura vigente.")
      return
    }
    if (!motivo.trim()) {
      setError("Indica el motivo de la devolución.")
      return
    }
    const lineas = facturaSel.lineas
      .filter((l) => Number(cantidades[l.id] || 0) > 0)
      .map((l) => ({ factura_linea_id: l.id, cantidad: cantidades[l.id] }))
    if (lineas.length === 0) {
      setError("Indica la cantidad a devolver en al menos una línea de la factura.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ devolucion: DevolucionClienteItem }>("/api/facturacion/devoluciones-clientes/", {
        method: "POST",
        body: JSON.stringify({
          factura_id: facturaSel.id,
          motivo: motivo.trim(),
          lineas,
        }),
      })
      setFacturaId("")
      setMotivo("")
      setCantidades({})
      setSuccess(
        `Solicitud ${res.devolucion.codigo} registrada. Se envió alerta a Gerencia para decisión.`,
      )
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo registrar la devolución.")
    } finally {
      setSaving(false)
    }
  }

  async function onDecidir(dev: DevolucionClienteItem, accion: "resolver" | "rechazar") {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ devolucion: DevolucionClienteItem }>(
        `/api/facturacion/devoluciones-clientes/${dev.id}/decidir/`,
        {
          method: "POST",
          body: JSON.stringify({
            accion,
            decision,
            destino_producto: destinoProducto,
            producto_reemplazo_id: decision === "cambio_otro_producto" && prodReemplazoId ? Number(prodReemplazoId) : null,
            cantidad_reemplazo: decision === "cambio_otro_producto" && cantReemplazo ? cantReemplazo : null,
            forma_reembolso: decision === "devolver_dinero" ? formaReembolso : "",
            banco_reembolso: decision === "devolver_dinero" && formaReembolso === "transferencia" ? bancoReembolso : "",
            comentario_gerencia: comentarioGer.trim(),
          }),
        },
      )
      setResolviendoId(null)
      setComentarioGer("")
      setSuccess(
        `Devolución ${res.devolucion.codigo} resuelta (${res.devolucion.estado_label})` +
          (res.devolucion.nota_credito_codigo ? ` · NC ${res.devolucion.nota_credito_codigo}` : ""),
      )
      await cargar()
      if (onResolved) onResolved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo resolver la devolución.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="stack">
      {error ? <p className="alert-error">{error}</p> : null}
      {success ? <p className="alert-ok">{success}</p> : null}

      <section className="panel">
        <div className="panel-head">
          <div>
            <p className="eyebrow">Devoluciones de Clientes · Alerta a Gerencia</p>
            <h2>Registrar Devolución de Producto</h2>
          </div>
        </div>

        <form className="stack" onSubmit={onCrearSolicitud} noValidate>
          <div className="filter-grid">
            <label>
              Factura vigente
              <select
                value={facturaId}
                onChange={(e) => {
                  setFacturaId(e.target.value)
                  setCantidades({})
                }}
                required
              >
                <option value="">Selecciona una factura...</option>
                {facturasVigentes.map((f) => (
                  <option key={f.id} value={String(f.id)}>
                    {f.codigo} · {f.cliente_nombre} ({f.fecha}) · {money(f.total)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Motivo de la devolución
              <input
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej. Producto en mal estado / cambio solicitado..."
                required
              />
            </label>
          </div>

          {esDiaDif ? (
            <p className="alert-warn" style={{ margin: 0 }}>
              Atención: esta factura corresponde a una fecha anterior ({facturaSel?.fecha}). Al resolverla se aplicará
              Nota de Crédito o Pérdida con fecha de hoy para no descuadrar la contabilidad ni el cierre de ese día.
            </p>
          ) : null}

          {facturaSel ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Producto</th>
                    <th className="num">Facturado</th>
                    <th className="num">Importe</th>
                    <th className="num">Cant. a devolver</th>
                  </tr>
                </thead>
                <tbody>
                  {facturaSel.lineas.map((l) => (
                    <tr key={l.id}>
                      <td><strong>{l.descripcion}</strong></td>
                      <td className="num">{l.cantidad}</td>
                      <td className="num">{money(l.importe)}</td>
                      <td className="num" style={{ minWidth: 120 }}>
                        <SmartNumberInput
                          decimals={3}
                          min={0}
                          max={l.cantidad}
                          value={cantidades[l.id] ?? ""}
                          onChange={(val) => setCantidades((prev) => ({ ...prev, [l.id]: val }))}
                          placeholder="0.000"
                          style={{ width: "100%", textAlign: "right" }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          <div>
            <button type="submit" className="button button-primary" disabled={saving || !facturaSel}>
              {saving ? "Registrando..." : "Enviar Devolución a Gerencia"}
            </button>
          </div>
        </form>
      </section>

      <section className="panel">
        <div className="panel-head">
          <h3>Historial y Resolución Manual ({devoluciones.length})</h3>
          <button type="button" className="button button-quiet" onClick={() => void cargar()}>
            Actualizar
          </button>
        </div>

        <div className="stack">
          {devoluciones.length === 0 ? <p className="muted">No hay devoluciones de clientes registradas.</p> : null}
          {devoluciones.map((d) => (
            <div
              key={d.id}
              style={{
                border: d.estado === "pendiente" ? "2px solid #f59e0b" : "1px solid #e2e8f0",
                borderRadius: 10,
                padding: "0.9rem",
                background: d.estado === "pendiente" ? "#fffbeb" : "#fff",
              }}
            >
              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "0.5rem" }}>
                <div>
                  <strong className="code-mono">{d.codigo}</strong> · Factura <strong className="code-mono">{d.factura_codigo}</strong> ({d.factura_fecha}) ·{" "}
                  <strong>{d.cliente_nombre}</strong>
                  {d.es_dia_diferente ? (
                    <span className="badge-pill badge-warn" style={{ marginLeft: "0.45rem" }}>
                      Día diferente (NC / Pérdida hoy)
                    </span>
                  ) : null}
                  <div className="muted" style={{ fontSize: "0.84rem" }}>
                    Motivo: {d.motivo} · Solicitado por: {d.solicitado_por_nombre || "—"}
                  </div>
                </div>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  <strong>{money(d.monto_devuelto)}</strong>
                  <span
                    className={
                      d.estado === "resuelta"
                        ? "badge-pill badge-ok"
                        : d.estado === "rechazada"
                          ? "badge-pill badge-danger"
                          : "badge-pill badge-warn"
                    }
                  >
                    {d.estado_label}
                  </span>
                </div>
              </div>

              <div className="muted" style={{ fontSize: "0.84rem", marginTop: "0.35rem" }}>
                Productos: {d.lineas.map((l) => `${l.producto_nombre} (${l.cantidad})`).join(", ")}
              </div>

              {d.estado === "resuelta" ? (
                <div className="muted" style={{ fontSize: "0.84rem", marginTop: "0.35rem" }}>
                  Resolución: <strong>{d.decision_label}</strong> · Destino: <strong>{d.destino_producto_label}</strong>
                  {d.nota_credito_codigo ? ` · Nota de Crédito: ${d.nota_credito_codigo}` : ""}
                  {d.producto_reemplazo_nombre ? ` · Reemplazo: ${d.producto_reemplazo_nombre} (${d.cantidad_reemplazo})` : ""}
                </div>
              ) : null}

              {d.estado === "pendiente" && puedeDecidir ? (
                resolviendoId === d.id ? (
                  <div className="stack" style={{ marginTop: "0.75rem", borderTop: "1px solid #fde68a", paddingTop: "0.75rem" }}>
                    <div className="filter-grid">
                      <label>
                        Decisión de Gerencia
                        <select
                          value={decision}
                          onChange={(e) =>
                            setDecision(
                              e.target.value as "cambio_mismo_producto" | "cambio_otro_producto" | "devolver_dinero",
                            )
                          }
                        >
                          <option value="cambio_mismo_producto">Cambiar por el mismo producto</option>
                          <option value="cambio_otro_producto">Cambiar por otro producto equivalente</option>
                          <option value="devolver_dinero">Devolver dinero (Nota de Crédito / Reembolso)</option>
                        </select>
                      </label>
                      <label>
                        Destino del producto devuelto
                        <select
                          value={destinoProducto}
                          onChange={(e) => setDestinoProducto(e.target.value as "perdida_merma" | "reingreso_inventario")}
                        >
                          <option value="perdida_merma">Registrar como pérdida / merma</option>
                          <option value="reingreso_inventario">Reingresar a inventario (buen estado)</option>
                        </select>
                      </label>
                    </div>

                    {decision === "cambio_otro_producto" ? (
                      <div className="filter-grid">
                        <label>
                          Producto sustituto
                          <select value={prodReemplazoId} onChange={(e) => setProdReemplazoId(e.target.value)} required>
                            <option value="">Selecciona producto...</option>
                            {productosReemplazo.map((p) => (
                              <option key={p.id} value={String(p.id)}>
                                {p.nombre} ({money(p.precio_base)})
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Cantidad sustituto (vacío = auto cubrir {money(d.monto_devuelto)})
                          <SmartNumberInput
                            decimals={3}
                            min={0.001}
                            value={cantReemplazo}
                            onChange={setCantReemplazo}
                            placeholder="Auto"
                          />
                        </label>
                      </div>
                    ) : null}

                    {decision === "devolver_dinero" ? (
                      <div className="filter-grid">
                        <label>
                          Forma de devolución
                          <select value={formaReembolso} onChange={(e) => setFormaReembolso(e.target.value)}>
                            <option value="efectivo">Efectivo (Egreso de Caja hoy)</option>
                            <option value="transferencia">Transferencia bancaria</option>
                            <option value="nota_credito_cxc">Nota de Crédito a CxC del cliente</option>
                          </select>
                        </label>
                        {formaReembolso === "transferencia" ? (
                          <label>
                            Banco
                            <select value={bancoReembolso} onChange={(e) => setBancoReembolso(e.target.value)}>
                              <option value="atlantida">Banco Atlántida</option>
                              <option value="occidente">Banco de Occidente</option>
                              <option value="cuscatlan">Banco Cuscatlán</option>
                              <option value="davivienda">Davivienda</option>
                              <option value="bac">BAC</option>
                              <option value="otros">Otros</option>
                            </select>
                          </label>
                        ) : null}
                      </div>
                    ) : null}

                    <label>
                      Comentario de Gerencia
                      <input
                        value={comentarioGer}
                        onChange={(e) => setComentarioGer(e.target.value)}
                        placeholder="Observación de resolución..."
                      />
                    </label>

                    <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                      <button type="button" className="button button-primary" onClick={() => void onDecidir(d, "resolver")} disabled={saving}>
                        Confirmar Decisión
                      </button>
                      <button type="button" className="button button-danger" onClick={() => void onDecidir(d, "rechazar")} disabled={saving}>
                        Rechazar Solicitud
                      </button>
                      <button type="button" className="button button-quiet" onClick={() => setResolviendoId(null)}>
                        Cancelar
                      </button>
                    </div>
                  </div>
                ) : (
                  <div style={{ marginTop: "0.6rem" }}>
                    <button
                      type="button"
                      className="button button-primary"
                      onClick={() => {
                        setResolviendoId(d.id)
                        setDecision("cambio_mismo_producto")
                        setDestinoProducto("perdida_merma")
                      }}
                    >
                      Decidir Devolución (Gerencia)
                    </button>
                  </div>
                )
              ) : null}
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
