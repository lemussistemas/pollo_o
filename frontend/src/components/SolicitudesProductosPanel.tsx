import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "./Modal.tsx"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

type SolicitudProductoEspecial = {
  id: number
  vendedor_id: number
  vendedor_nombre: string
  producto_id: number | null
  producto_codigo: string
  producto_nombre: string
  producto_descripcion: string
  unidad: string
  cantidad_solicitada: string
  nota_vendedor: string
  estado: "PENDIENTE" | "DISPONIBLE_EN_BODEGA" | "PROGRAMADO" | "RECHAZADO"
  estado_label: string
  respuesta_gerencia: string
  fecha_disponibilidad: string | null
  resuelto_por_nombre: string
  creado_en: string
  actualizado_en: string
}

type RespuestaPayload = {
  pendientes_count: number
  results: SolicitudProductoEspecial[]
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

export function SolicitudesProductosPanel({ onCountChange }: { onCountChange?: (n: number) => void }) {
  const { can } = useAuth()
  const canOperate = can("distribucion.despacho", "operate") || can("usuarios.gestionar", "full")

  const [items, setItems] = useState<SolicitudProductoEspecial[]>([])
  const [filtro, setFiltro] = useState<"PENDIENTE" | "ALL">("PENDIENTE")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  const [modalSol, setModalSol] = useState<SolicitudProductoEspecial | null>(null)
  const [modalAction, setModalAction] = useState<"DISPONIBLE_EN_BODEGA" | "PROGRAMADO" | "RECHAZADO">("DISPONIBLE_EN_BODEGA")
  const [respuesta, setRespuesta] = useState("")
  const [fechaDisp, setFechaDisp] = useState("")
  const [cantidadIngreso, setCantidadIngreso] = useState("")
  const [saving, setSaving] = useState(false)

  const loadData = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const data = await api<RespuestaPayload>(`/api/distribucion/solicitudes-productos/?estado=${filtro}`)
      setItems(data.results)
      onCountChange?.(data.pendientes_count)
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron cargar las solicitudes de productos.")
    } finally {
      setLoading(false)
    }
  }, [filtro, onCountChange])

  useEffect(() => {
    void loadData()
  }, [loadData])

  function openActionModal(
    sol: SolicitudProductoEspecial,
    action: "DISPONIBLE_EN_BODEGA" | "PROGRAMADO" | "RECHAZADO",
  ) {
    setModalSol(sol)
    setModalAction(action)
    setRespuesta(sol.respuesta_gerencia || "")
    setFechaDisp(sol.fecha_disponibilidad || "")
    setCantidadIngreso(action === "DISPONIBLE_EN_BODEGA" ? String(Number(sol.cantidad_solicitada) || "") : "")
    setError("")
    setSuccess("")
  }

  async function onSubmitAction(e: FormEvent) {
    e.preventDefault()
    if (!modalSol) return
    if (modalAction === "PROGRAMADO" && !fechaDisp) {
      setError("Selecciona la fecha estimada de disponibilidad.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/distribucion/solicitudes-productos/${modalSol.id}/responder/`, {
        method: "POST",
        body: JSON.stringify({
          estado: modalAction,
          respuesta_gerencia: respuesta.trim(),
          fecha_disponibilidad: modalAction === "PROGRAMADO" ? fechaDisp : undefined,
          cantidad_ingreso:
            modalAction === "DISPONIBLE_EN_BODEGA" && cantidadIngreso.trim() !== ""
              ? cantidadIngreso.trim()
              : undefined,
        }),
      })
      setModalSol(null)
      setSuccess("Solicitud actualizada correctamente.")
      await loadData()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo procesar la solicitud.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="card">
      <div className="row-head" style={{ marginBottom: "0.75rem" }}>
        <div>
          <h2 style={{ margin: 0 }}>Solicitudes de Productos de Vendedores</h2>
          <p className="perm-help" style={{ margin: "0.25rem 0 0" }}>
            Productos agotados o especiales solicitados desde la app móvil de ruta.
          </p>
        </div>
        <div className="actions" style={{ gap: "0.5rem" }}>
          <select value={filtro} onChange={(e) => setFiltro(e.target.value as "PENDIENTE" | "ALL")}>
            <option value="PENDIENTE">Solo pendientes</option>
            <option value="ALL">Todas las solicitudes</option>
          </select>
          <button type="button" className="button button-ghost" onClick={() => void loadData()}>
            Actualizar
          </button>
        </div>
      </div>

      {error ? <p className="error-banner">{error}</p> : null}
      {success ? <p className="success-banner">{success}</p> : null}

      {loading ? (
        <p className="perm-help">Cargando solicitudes…</p>
      ) : items.length === 0 ? (
        <p className="perm-help">No hay solicitudes en esta vista.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Vendedor</th>
                <th>Producto solicitado</th>
                <th className="num">Cantidad</th>
                <th>Nota del vendedor</th>
                <th>Estado</th>
                <th>Respuesta / Fecha</th>
                <th>Creado</th>
                {canOperate ? <th>Acciones</th> : null}
              </tr>
            </thead>
            <tbody>
              {items.map((s) => (
                <tr key={s.id}>
                  <td>{s.vendedor_nombre}</td>
                  <td>
                    {s.producto_codigo ? (
                      <span className="code-mono" style={{ marginRight: "0.35rem" }}>
                        {s.producto_codigo}
                      </span>
                    ) : null}
                    <strong>{s.producto_nombre}</strong>
                  </td>
                  <td className="num">
                    {Number(s.cantidad_solicitada).toLocaleString("es-HN", { maximumFractionDigits: 3 })}{" "}
                    {s.unidad === "libra" ? "LB" : "UN"}
                  </td>
                  <td>{s.nota_vendedor || "—"}</td>
                  <td>
                    <span className="badge">{s.estado_label}</span>
                  </td>
                  <td>
                    {s.fecha_disponibilidad ? <div>Disp.: {fmtDate(s.fecha_disponibilidad)}</div> : null}
                    <div>{s.respuesta_gerencia || "—"}</div>
                  </td>
                  <td>{fmtDateTime(s.creado_en)}</td>
                  {canOperate ? (
                    <td>
                      <div className="actions" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
                        <button
                          type="button"
                          className="button button-sm"
                          onClick={() => openActionModal(s, "DISPONIBLE_EN_BODEGA")}
                        >
                          Habilitar en Bodega ahora
                        </button>
                        <button
                          type="button"
                          className="button button-ghost button-sm"
                          onClick={() => openActionModal(s, "PROGRAMADO")}
                        >
                          Programar fecha
                        </button>
                        <button
                          type="button"
                          className="button button-danger button-sm"
                          onClick={() => openActionModal(s, "RECHAZADO")}
                        >
                          Rechazar
                        </button>
                      </div>
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {modalSol ? (
        <Modal
          open={Boolean(modalSol)}
          title={
            modalAction === "DISPONIBLE_EN_BODEGA"
              ? "Habilitar producto en Bodega ahora"
              : modalAction === "PROGRAMADO"
                ? "Programar fecha de disponibilidad"
                : "Rechazar solicitud de producto"
          }
          onClose={() => setModalSol(null)}
        >
          <form onSubmit={onSubmitAction} noValidate>
            <p style={{ marginTop: 0 }}>
              <strong>{modalSol.producto_nombre}</strong> · Solicitado por {modalSol.vendedor_nombre} (
              {Number(modalSol.cantidad_solicitada).toLocaleString("es-HN", { maximumFractionDigits: 3 })})
            </p>

            {modalAction === "DISPONIBLE_EN_BODEGA" && modalSol.producto_id ? (
              <label>
                Cantidad a ingresar en Bodega Principal (opcional si ya ingresó)
                <SmartNumberInput
                  decimals={3}
                  min={0}
                  value={cantidadIngreso}
                  onChange={setCantidadIngreso}
                  placeholder="0.000"
                />
              </label>
            ) : null}

            {modalAction === "PROGRAMADO" ? (
              <label>
                Fecha estimada de disponibilidad
                <input
                  type="date"
                  value={fechaDisp}
                  onChange={(e) => setFechaDisp(e.target.value)}
                  required
                />
              </label>
            ) : null}

            <label>
              Respuesta / nota de Gerencia
              <textarea
                rows={3}
                value={respuesta}
                onChange={(e) => setRespuesta(e.target.value)}
                placeholder="Mensaje visible para el vendedor en su app móvil…"
              />
            </label>

            <div className="actions" style={{ justifyContent: "flex-end", marginTop: "0.75rem" }}>
              <button type="button" className="button button-ghost" onClick={() => setModalSol(null)}>
                Cancelar
              </button>
              <button type="submit" className="button" disabled={saving}>
                {saving ? "Guardando…" : "Confirmar"}
              </button>
            </div>
          </form>
        </Modal>
      ) : null}
    </section>
  )
}
