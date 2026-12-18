import { useCallback, useEffect, useState } from "react"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"

type PendingItem = {
  tipo:
    | "solicitud_carga"
    | "carga_pendiente_salida"
    | "vehiculo_detenido_24h"
    | "liquidacion_ruta"
    | "ajuste_inventario"
    | "solicitud_credito"
    | "reabastecimiento_pdv"
    | "devolucion_cliente"
  id: number
  solicitado_por_id?: number | null
  es_propia?: boolean
  vehiculo_id?: number
  vehiculo_nombre?: string
  estado_flota?: string
  estado_flota_label?: string
  horas_en_estado?: number
  titulo: string
  punto_nombre?: string
  solicitante: string
  fecha: string
  creado_en: string
  resumen: string
  observaciones?: string
  ruta_solicitada?: string
  lineas?: {
    producto_id: number
    producto_nombre: string
    unidad: string
    cantidad_solicitada: string
  }[]
  efectivo_esperado?: string
  transferencias_esperadas?: string
  efectivo_entregado?: string
  transferencias_reportadas?: string
  diferencia_monetaria?: string
  tiene_diferencia_fisica?: boolean
  detalle_diferencia_fisica?: string
  cantidad_propuesta?: string
  monto_solicitado?: string
  factura_codigo?: string
  factura_fecha?: string
  es_dia_diferente?: boolean
  cliente_nombre?: string
  monto_devuelto?: string
}

type PendientesResponse = {
  is_gerencia: boolean
  count: number
  items: PendingItem[]
}

const TIPO_LABEL: Record<PendingItem["tipo"], string> = {
  solicitud_carga: "Salida a ruta · Solicitud de carga",
  carga_pendiente_salida: "Salida a ruta · Carga pendiente de aprobación",
  vehiculo_detenido_24h: "Alerta prioritaria · Vehículo detenido (+24h)",
  liquidacion_ruta: "Cierre y liquidación de ruta",
  ajuste_inventario: "Ajuste de inventario",
  solicitud_credito: "Solicitud de crédito a cliente",
  reabastecimiento_pdv: "Reabastecimiento a Punto de Venta",
  devolucion_cliente: "Devolución de producto por cliente",
}

export function GerenciaApprovalGate() {
  const { user } = useAuth()
  const isGerencia = Boolean(user?.is_admin || user?.role?.code === "admin" || user?.role?.code === "gerencia")

  const [items, setItems] = useState<PendingItem[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")

  // Editable fields for Reject / Modify mode
  const [modifyMode, setModifyMode] = useState(false)
  const [comentario, setComentario] = useState("")
  const [rutaEdit, setRutaEdit] = useState("olanchito")
  const [qtys, setQtys] = useState<Record<number, string>>({})
  const [montoEdit, setMontoEdit] = useState("")
  const [devDecision, setDevDecision] = useState<"cambio_mismo_producto" | "cambio_otro_producto" | "devolver_dinero">("cambio_mismo_producto")
  const [devDestino, setDevDestino] = useState<"perdida_merma" | "reingreso_inventario">("perdida_merma")
  const [devFormaReemb, setDevFormaReemb] = useState("efectivo")
  const [devProdReempId, setDevProdReempId] = useState("")
  const [devProductos, setDevProductos] = useState<{ id: number; nombre: string; precio_base: string }[]>([])

  const poll = useCallback(async () => {
    if (!isGerencia) return
    try {
      const res = await api<PendientesResponse>("/api/gerencia/pendientes/")
      setItems(res.items || [])
    } catch {
      // Silencioso en polling para no interrumpir por micro-cortes de red
    }
  }, [isGerencia])

  useEffect(() => {
    if (!isGerencia) return
    void poll()
    const timer = window.setInterval(() => {
      void poll()
    }, 15000)
    return () => window.clearInterval(timer)
  }, [isGerencia, poll])

  const current = items[0] ?? null

  useEffect(() => {
    if (!current) return
    setModifyMode(false)
    setComentario("")
    setError("")
    if (current.tipo === "solicitud_carga" || current.tipo === "reabastecimiento_pdv") {
      if (current.tipo === "solicitud_carga") {
        setRutaEdit(current.ruta_solicitada || "olanchito")
      }
      const m: Record<number, string> = {}
      for (const l of current.lineas ?? []) {
        m[l.producto_id] = String(Number(l.cantidad_solicitada))
      }
      setQtys(m)
    } else if (current.tipo === "solicitud_credito") {
      setMontoEdit(current.monto_solicitado || "")
    } else if (current.tipo === "ajuste_inventario") {
      setMontoEdit(current.cantidad_propuesta || "")
    } else if (current.tipo === "devolucion_cliente") {
      setDevDecision("cambio_mismo_producto")
      setDevDestino("perdida_merma")
      setDevFormaReemb("efectivo")
      setDevProdReempId("")
      void api<{ productos_reemplazo: { id: number; nombre: string; precio_base: string }[] }>(
        "/api/facturacion/devoluciones-clientes/",
      )
        .then((res) => setDevProductos(res.productos_reemplazo || []))
        .catch(() => {})
    }
  }, [current?.tipo, current?.id])

  if (!isGerencia || !current) return null

  async function resolver(decision: "aprobar" | "rechazar") {
    if (!current) return
    setSaving(true)
    setError("")
    try {
      if (current.tipo === "solicitud_carga") {
        const lineasPayload = (current.lineas ?? []).map((l) => ({
          producto_id: l.producto_id,
          cantidad_aprobada: qtys[l.producto_id] ?? l.cantidad_solicitada,
        }))
        await api(`/api/distribucion/solicitudes/${current.id}/decidir/`, {
          method: "POST",
          body: JSON.stringify({
            decision,
            ruta_aprobada: rutaEdit,
            instrucciones_gerencia: comentario,
            lineas: decision === "aprobar" ? lineasPayload : undefined,
          }),
        })
      } else if (current.tipo === "liquidacion_ruta") {
        await api(`/api/distribucion/liquidaciones/${current.id}/decidir/`, {
          method: "POST",
          body: JSON.stringify({ decision, motivo: comentario }),
        })
      } else if (current.tipo === "ajuste_inventario") {
        await api(`/api/bodega/ajustes-solicitud/${current.id}/decidir/`, {
          method: "POST",
          body: JSON.stringify({
            decision,
            comentario,
            cantidad_aprobada: decision === "aprobar" && montoEdit ? montoEdit : undefined,
          }),
        })
      } else if (current.tipo === "solicitud_credito") {
        await api(`/api/clientes/solicitudes-credito/${current.id}/decidir/`, {
          method: "POST",
          body: JSON.stringify({
            decision: decision === "aprobar" ? "aprobar" : "rechazar",
            monto_aprobado: decision === "aprobar" && montoEdit ? montoEdit : current.monto_solicitado,
            comentario_gerencia: comentario,
          }),
        })
      } else if (current.tipo === "carga_pendiente_salida") {
        if (decision === "rechazar" && comentario.trim().length < 3) {
          setError("Debes indicar un motivo para rechazar la carga y devolver el inventario a Bodega Principal.")
          setModifyMode(true)
          setSaving(false)
          return
        }
        await api(`/api/distribucion/cargas/${current.id}/decidir-salida/`, {
          method: "POST",
          body: JSON.stringify({ decision, motivo: comentario }),
        })
      } else if (current.tipo === "vehiculo_detenido_24h") {
        if (decision === "aprobar") {
          await api(`/api/distribucion/vehiculos/${current.id}/restablecer/`, {
            method: "POST",
            body: JSON.stringify({ motivo: comentario || "Restablecido desde alerta +24h por Gerencia" }),
          })
        } else {
          await api(`/api/distribucion/vehiculos/${current.id}/mantenimiento/`, {
            method: "POST",
            body: JSON.stringify({
              en_mantenimiento: true,
              motivo: comentario || "Pasado a mantenimiento desde alerta +24h",
            }),
          })
        }
      } else if (current.tipo === "reabastecimiento_pdv") {
        const lineasPayload = (current.lineas ?? []).map((l) => ({
          producto_id: l.producto_id,
          cantidad_aprobada: qtys[l.producto_id] ?? l.cantidad_solicitada,
        }))
        await api(`/api/bodega/reabastecimientos/${current.id}/decidir/`, {
          method: "POST",
          body: JSON.stringify({
            decision,
            comentario,
            lineas: decision === "aprobar" ? lineasPayload : undefined,
          }),
        })
      } else if (current.tipo === "devolucion_cliente") {
        await api(`/api/facturacion/devoluciones-clientes/${current.id}/decidir/`, {
          method: "POST",
          body: JSON.stringify({
            accion: decision === "aprobar" ? "resolver" : "rechazar",
            decision: devDecision,
            destino_producto: devDestino,
            producto_reemplazo_id: devDecision === "cambio_otro_producto" && devProdReempId ? Number(devProdReempId) : null,
            forma_reembolso: devDecision === "devolver_dinero" ? devFormaReemb : "",
            comentario_gerencia: comentario,
          }),
        })
      }
      await poll()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo procesar la decisión.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="gerencia-gate-title"
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 9999,
        background: "rgba(10, 22, 40, 0.86)",
        backdropFilter: "blur(5px)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "1.25rem",
        overflowY: "auto",
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: 720,
          background: "#ffffff",
          borderRadius: "0.9rem",
          border: "3px solid #b91c1c",
          boxShadow: "0 28px 80px rgba(0,0,0,0.55)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            background: "#0a2540",
            color: "#ffffff",
            padding: "1.1rem 1.4rem",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "1rem",
          }}
        >
          <div>
            <p style={{ margin: 0, fontSize: "0.78rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "#fbbf24", fontWeight: 700 }}>
              Aprobación obligatoria de Gerencia · {TIPO_LABEL[current.tipo]}
            </p>
            <h2 id="gerencia-gate-title" style={{ margin: "0.25rem 0 0", color: "#ffffff", fontSize: "1.25rem" }}>
              {current.titulo}
            </h2>
          </div>
          <span
            style={{
              background: "#dc2626",
              color: "#ffffff",
              padding: "0.35rem 0.75rem",
              borderRadius: "999px",
              fontWeight: 800,
              fontSize: "0.85rem",
              whiteSpace: "nowrap",
            }}
          >
            Pendiente 1 de {items.length}
          </span>
        </div>

        <div style={{ padding: "1.35rem 1.4rem", display: "grid", gap: "0.9rem" }}>
          <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 8, padding: "0.85rem 1rem" }}>
            <p style={{ margin: 0 }}>
              <strong>Solicitante:</strong> {current.solicitante} · <strong>Fecha:</strong> {current.fecha}
            </p>
            <p style={{ margin: "0.35rem 0 0", fontSize: "1rem", fontWeight: 700, color: "#0f172a" }}>
              {current.resumen}
            </p>
            {current.observaciones ? (
              <p style={{ margin: "0.35rem 0 0", color: "#475569" }}>
                <strong>Detalle / Observaciones:</strong> {current.observaciones}
              </p>
            ) : null}
          </div>

          {current.tipo === "liquidacion_ruta" ? (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: "0.65rem" }}>
              <div className="kpi-box">
                <p className="kpi-label">Efectivo entregado</p>
                <p className="kpi-value">L {Number(current.efectivo_entregado || 0).toFixed(2)}</p>
                <p className="perm-help">Esp: L {Number(current.efectivo_esperado || 0).toFixed(2)}</p>
              </div>
              <div className="kpi-box kpi-gold">
                <p className="kpi-label">Transferencias</p>
                <p className="kpi-value">L {Number(current.transferencias_reportadas || 0).toFixed(2)}</p>
                <p className="perm-help">Esp: L {Number(current.transferencias_esperadas || 0).toFixed(2)}</p>
              </div>
              <div className={Number(current.diferencia_monetaria || 0) !== 0 ? "kpi-box kpi-red" : "kpi-box"}>
                <p className="kpi-label">Diferencia monetaria</p>
                <p className="kpi-value">L {Number(current.diferencia_monetaria || 0).toFixed(2)}</p>
              </div>
            </div>
          ) : null}

          {(current.tipo === "solicitud_carga" ||
            current.tipo === "carga_pendiente_salida" ||
            current.tipo === "reabastecimiento_pdv") &&
          current.lineas &&
          current.lineas.length > 0 ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Producto</th>
                    <th className="num">Solicitado</th>
                    {modifyMode ? <th className="num">Cantidad aprobada</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {current.lineas.map((l, idx) => (
                    <tr key={l.producto_id}>
                      <td className="muted">{idx + 1}</td>
                      <td><strong>{l.producto_nombre}</strong></td>
                      <td className="num">
                        {Number(l.cantidad_solicitada)} {l.unidad === "libra" ? "LB" : "UN"}
                      </td>
                      {current.tipo === "devolucion_cliente" ? (
            <div style={{ display: "grid", gap: "0.65rem", padding: "0.85rem", background: "#fffbeb", borderRadius: 8, border: "1px solid #f59e0b" }}>
              {current.es_dia_diferente ? (
                <p style={{ margin: 0, color: "#92400e", fontWeight: 700, fontSize: "0.9rem" }}>
                  Factura de fecha anterior ({current.factura_fecha}): se emitirá Nota de Crédito o registro de Pérdida con fecha de hoy para mantener cuadrada la contabilidad.
                </p>
              ) : null}
              <div className="filter-grid">
                <label>
                  Decisión de Gerencia
                  <select
                    value={devDecision}
                    onChange={(e) =>
                      setDevDecision(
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
                    value={devDestino}
                    onChange={(e) => setDevDestino(e.target.value as "perdida_merma" | "reingreso_inventario")}
                  >
                    <option value="perdida_merma">Pérdida / Merma</option>
                    <option value="reingreso_inventario">Reingresar a inventario</option>
                  </select>
                </label>
              </div>
              {devDecision === "cambio_otro_producto" ? (
                <label>
                  Producto sustituto (cubre L {Number(current.monto_devuelto || 0).toFixed(2)})
                  <select value={devProdReempId} onChange={(e) => setDevProdReempId(e.target.value)}>
                    <option value="">Selecciona producto sustituto...</option>
                    {devProductos.map((p) => (
                      <option key={p.id} value={String(p.id)}>
                        {p.nombre} (L {Number(p.precio_base).toFixed(2)})
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {devDecision === "devolver_dinero" ? (
                <label>
                  Forma de devolución
                  <select value={devFormaReemb} onChange={(e) => setDevFormaReemb(e.target.value)}>
                    <option value="efectivo">Efectivo (Egreso de Caja hoy)</option>
                    <option value="transferencia">Transferencia</option>
                    <option value="nota_credito_cxc">Nota de Crédito a CxC</option>
                  </select>
                </label>
              ) : null}
            </div>
          ) : null}

          {modifyMode ? (
                        <td className="num">
                          <input
                            type="number"
                            step={l.unidad === "libra" ? "0.5" : "1"}
                            min="0"
                            style={{ width: 100, textAlign: "right" }}
                            value={qtys[l.producto_id] ?? ""}
                            onChange={(e) => setQtys((prev) => ({ ...prev, [l.producto_id]: e.target.value }))}
                          />
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {current.tipo === "devolucion_cliente" ? (
            <div style={{ display: "grid", gap: "0.65rem", padding: "0.85rem", background: "#fffbeb", borderRadius: 8, border: "1px solid #f59e0b" }}>
              {current.es_dia_diferente ? (
                <p style={{ margin: 0, color: "#92400e", fontWeight: 700, fontSize: "0.9rem" }}>
                  Factura de fecha anterior ({current.factura_fecha}): se emitirá Nota de Crédito o registro de Pérdida con fecha de hoy para mantener cuadrada la contabilidad.
                </p>
              ) : null}
              <div className="filter-grid">
                <label>
                  Decisión de Gerencia
                  <select
                    value={devDecision}
                    onChange={(e) =>
                      setDevDecision(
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
                    value={devDestino}
                    onChange={(e) => setDevDestino(e.target.value as "perdida_merma" | "reingreso_inventario")}
                  >
                    <option value="perdida_merma">Pérdida / Merma</option>
                    <option value="reingreso_inventario">Reingresar a inventario</option>
                  </select>
                </label>
              </div>
              {devDecision === "cambio_otro_producto" ? (
                <label>
                  Producto sustituto (cubre L {Number(current.monto_devuelto || 0).toFixed(2)})
                  <select value={devProdReempId} onChange={(e) => setDevProdReempId(e.target.value)}>
                    <option value="">Selecciona producto sustituto...</option>
                    {devProductos.map((p) => (
                      <option key={p.id} value={String(p.id)}>
                        {p.nombre} (L {Number(p.precio_base).toFixed(2)})
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {devDecision === "devolver_dinero" ? (
                <label>
                  Forma de devolución
                  <select value={devFormaReemb} onChange={(e) => setDevFormaReemb(e.target.value)}>
                    <option value="efectivo">Efectivo (Egreso de Caja hoy)</option>
                    <option value="transferencia">Transferencia</option>
                    <option value="nota_credito_cxc">Nota de Crédito a CxC</option>
                  </select>
                </label>
              ) : null}
            </div>
          ) : null}

          {modifyMode ? (
            <div style={{ display: "grid", gap: "0.65rem", padding: "0.85rem", background: "#fffbeb", borderRadius: 8, border: "1px solid #f59e0b" }}>
              {current.tipo === "solicitud_carga" ? (
                <label>
                  Ruta autorizada por Gerencia
                  <select value={rutaEdit} onChange={(e) => setRutaEdit(e.target.value)}>
                    <option value="olanchito">Olanchito</option>
                    <option value="valle_arriba">Valle Arriba</option>
                  </select>
                </label>
              ) : null}
              {current.tipo === "solicitud_credito" ? (
                <label>
                  Monto de crédito aprobado (L)
                  <input type="number" step="0.01" min="0" value={montoEdit} onChange={(e) => setMontoEdit(e.target.value)} />
                </label>
              ) : null}
              {current.tipo === "ajuste_inventario" ? (
                <label>
                  Cantidad aprobada para inventario
                  <input type="number" step="0.001" min="0" value={montoEdit} onChange={(e) => setMontoEdit(e.target.value)} />
                </label>
              ) : null}
              <label>
                Instrucciones o motivo de rechazo (opcional al aprobar, recomendado al rechazar)
                <input
                  value={comentario}
                  onChange={(e) => setComentario(e.target.value)}
                  placeholder="Escribe aquí el comentario de Gerencia…"
                />
              </label>
            </div>
          ) : null}

          {error ? <p className="notice" role="alert">{error}</p> : null}

          {current.es_propia && !isGerencia ? (
            <p className="notice" role="status">
              Segregación de funciones: esta solicitud fue creada por tu usuario; otro gerente autorizado debe aprobarla.
            </p>
          ) : null}

          <p className="perm-help" style={{ margin: 0, textAlign: "center" }}>
            Debes aprobar o rechazar esta solicitud para continuar operando en el sistema.
          </p>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 200px), 1fr))", gap: "0.85rem", marginTop: "0.25rem" }}>
            <button
              type="button"
              disabled={saving || (Boolean(current.es_propia) && !isGerencia)}
              onClick={() => void resolver("aprobar")}
              style={{
                padding: "0.95rem 1.2rem",
                fontSize: "1.05rem",
                fontWeight: 800,
                borderRadius: "0.5rem",
                border: 0,
                background: current.es_propia && !isGerencia ? "#94a3b8" : "#15803d",
                color: "#ffffff",
                cursor: current.es_propia && !isGerencia ? "not-allowed" : "pointer",
              }}
            >
              {saving
                ? "Procesando…"
                : current.tipo === "vehiculo_detenido_24h"
                  ? "Restablecer a Disponible"
                  : current.tipo === "solicitud_carga" || current.tipo === "carga_pendiente_salida"
                    ? modifyMode
                      ? "Aprobar salida a ruta (modificado)"
                      : "Aprobar salida a ruta"
                    : current.tipo === "reabastecimiento_pdv"
                      ? modifyMode
                        ? "Aprobar y Trasladar (modificado)"
                        : "Aprobar y Trasladar desde Bodega"
                      : modifyMode
                        ? "Aprobar con modificaciones"
                        : "Aprobar"}
            </button>
            {current.tipo === "vehiculo_detenido_24h" ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void resolver("rechazar")}
                style={{
                  padding: "0.95rem 1.2rem",
                  fontSize: "1.05rem",
                  fontWeight: 800,
                  borderRadius: "0.5rem",
                  border: 0,
                  background: "#475569",
                  color: "#ffffff",
                  cursor: "pointer",
                }}
              >
                {saving ? "Procesando…" : "Pasar a En mantenimiento"}
              </button>
            ) : modifyMode ? (
              <button
                type="button"
                disabled={saving}
                onClick={() => void resolver("rechazar")}
                style={{
                  padding: "0.95rem 1.2rem",
                  fontSize: "1.05rem",
                  fontWeight: 800,
                  borderRadius: "0.5rem",
                  border: 0,
                  background: "#b91c1c",
                  color: "#ffffff",
                  cursor: "pointer",
                }}
              >
                {saving
                  ? "Procesando…"
                  : current.tipo === "solicitud_carga" || current.tipo === "carga_pendiente_salida"
                    ? "Confirmar rechazo de carga"
                    : "Confirmar rechazo"}
              </button>
            ) : (
              <button
                type="button"
                disabled={saving}
                onClick={() => setModifyMode(true)}
                style={{
                  padding: "0.95rem 1.2rem",
                  fontSize: "1.05rem",
                  fontWeight: 800,
                  borderRadius: "0.5rem",
                  border: "2px solid #b91c1c",
                  background: "#fef2f2",
                  color: "#b91c1c",
                  cursor: "pointer",
                }}
              >
                {current.tipo === "solicitud_carga" || current.tipo === "carga_pendiente_salida"
                  ? "Rechazar carga"
                  : "Rechazar / Modificar"}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
