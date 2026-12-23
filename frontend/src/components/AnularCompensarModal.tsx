import { useState } from "react"
import { getLocalDateISO } from "../date.ts"

export type AnularCompensarPayload = {
  accion: "compensar" | "anular" | "eliminar"
  motivo: string
  fecha_aplicacion?: "actual" | "original"
}

type Props = {
  open: boolean
  facturaCodigo: string
  facturaFecha: string
  esFiscal: boolean
  busy?: boolean
  onClose: () => void
  onConfirm: (payload: AnularCompensarPayload) => Promise<void>
}

export function AnularCompensarModal({
  open,
  facturaCodigo,
  facturaFecha,
  esFiscal,
  busy = false,
  onClose,
  onConfirm,
}: Props) {
  const [accion, setAccion] = useState<"compensar" | "anular" | "eliminar">("compensar")
  const [fechaAplicacion, setFechaAplicacion] = useState<"actual" | "original">("actual")
  const [motivo, setMotivo] = useState("")
  const [localError, setLocalError] = useState("")

  if (!open) return null

  const hoy = getLocalDateISO()
  const esFechaPasada = facturaFecha.slice(0, 10) < hoy

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setLocalError("")
    const trimmed = motivo.trim()
    if (trimmed.length < 5) {
      setLocalError("Debes indicar un motivo obligatorio (mínimo 5 caracteres).")
      return
    }
    await onConfirm({
      accion,
      motivo: trimmed,
      fecha_aplicacion: accion === "compensar" ? fechaAplicacion : undefined,
    })
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="anular-compensar-title">
      <div
        className="modal-card bg-white text-slate-900 rounded-xl shadow-2xl border border-slate-200 p-6"
        style={{
          maxWidth: 560,
          backgroundColor: "#ffffff",
          color: "#0f172a",
          borderRadius: "0.75rem",
          boxShadow: "0 25px 50px -12px rgba(0, 0, 0, 0.25)",
          border: "1px solid #e2e8f0",
          padding: "1.5rem",
        }}
      >
        <div className="page-head" style={{ marginBottom: "0.75rem" }}>
          <h3 id="anular-compensar-title" style={{ margin: 0 }}>
            Anular / Compensar {facturaCodigo}
          </h3>
          <button type="button" className="button button-quiet" onClick={onClose} disabled={busy}>
            Cerrar
          </button>
        </div>

        <div
          className="notice"
          style={{
            marginBottom: "1rem",
            background: esFechaPasada ? "rgba(217, 119, 6, 0.12)" : "rgba(59, 130, 246, 0.08)",
            borderColor: esFechaPasada ? "#d97706" : "#3b82f6",
          }}
        >
          <strong>Impacto en Cierre Diario ({facturaFecha.slice(0, 10)}):</strong>{" "}
          {esFechaPasada
            ? "Esta factura pertenece a una fecha pasada. Modificarla directamente afectará el Cierre Diario histórico de esa fecha y lo marcará como 'Requiere revisión'."
            : "Esta acción afecta el inventario (Kárdex), CxC y el Cierre Diario de la fecha de emisión."}
        </div>

        <form onSubmit={handleSubmit} noValidate className="stack-sm">
          <div className="stack-xs">
            <label
              style={{
                display: "flex",
                gap: "0.5rem",
                alignItems: "flex-start",
                padding: "0.75rem",
                backgroundColor: accion === "compensar" ? "#eff6ff" : "#ffffff",
                color: "#0f172a",
                border: accion === "compensar" ? "2px solid #2563eb" : "1px solid #cbd5e1",
                borderRadius: "8px",
                cursor: "pointer",
              }}
            >
              <input
                type="radio"
                name="accion-anular"
                style={{ width: "auto", marginTop: "0.2rem" }}
                checked={accion === "compensar"}
                onChange={() => setAccion("compensar")}
              />
              <div>
                <strong>Opción 1 (Recomendada): Generar Compensación / Nota de Ajuste</strong>
                <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.85rem", color: "#475569" }}>
                  Deja la factura original intacta para proteger el cierre histórico y crea una nota de ajuste que
                  revierte inventario (Kárdex) y CxC.
                </p>
                {accion === "compensar" ? (
                  <div style={{ marginTop: "0.5rem", display: "flex", gap: "1rem", flexWrap: "wrap" }}>
                    <label style={{ display: "flex", gap: "0.35rem", alignItems: "center", fontSize: "0.85rem", color: "#0f172a" }}>
                      <input
                        type="radio"
                        name="fecha-aplicacion"
                        style={{ width: "auto" }}
                        checked={fechaAplicacion === "actual"}
                        onChange={() => setFechaAplicacion("actual")}
                      />
                      Aplicar con fecha actual ({hoy})
                    </label>
                    <label style={{ display: "flex", gap: "0.35rem", alignItems: "center", fontSize: "0.85rem", color: "#0f172a" }}>
                      <input
                        type="radio"
                        name="fecha-aplicacion"
                        style={{ width: "auto" }}
                        checked={fechaAplicacion === "original"}
                        onChange={() => setFechaAplicacion("original")}
                      />
                      Aplicar con fecha original ({facturaFecha.slice(0, 10)})
                    </label>
                  </div>
                ) : null}
              </div>
            </label>

            <label
              style={{
                display: "flex",
                gap: "0.5rem",
                alignItems: "flex-start",
                padding: "0.75rem",
                backgroundColor: accion === "anular" ? "#fef2f2" : "#ffffff",
                color: "#0f172a",
                border: accion === "anular" ? "2px solid #dc2626" : "1px solid #cbd5e1",
                borderRadius: "8px",
                cursor: "pointer",
              }}
            >
              <input
                type="radio"
                name="accion-anular"
                style={{ width: "auto", marginTop: "0.2rem" }}
                checked={accion === "anular"}
                onChange={() => setAccion("anular")}
              />
              <div>
                <strong>Opción 2: Anulación directa (Dejar historial)</strong>
                <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.85rem", color: "#475569" }}>
                  {esFiscal
                    ? "Factura Fiscal (CAI): cambia el estado a Anulada (nunca borrado físico para proteger correlativos SAR), revierte inventario y marca el Cierre Diario como 'Requiere revisión'."
                    : "Comprobante Interno (Sin CAI): cambia el estado a Anulada dejando historial, revierte inventario y marca el Cierre Diario para revisión."}
                </p>
              </div>
            </label>

            {!esFiscal ? (
              <label
                style={{
                  display: "flex",
                  gap: "0.5rem",
                  alignItems: "flex-start",
                  padding: "0.75rem",
                  backgroundColor: accion === "eliminar" ? "#fef2f2" : "#ffffff",
                  color: "#0f172a",
                  border: accion === "eliminar" ? "2px solid #dc2626" : "1px solid #cbd5e1",
                  borderRadius: "8px",
                  cursor: "pointer",
                }}
              >
                <input
                  type="radio"
                  name="accion-anular"
                  style={{ width: "auto", marginTop: "0.2rem" }}
                  checked={accion === "eliminar"}
                  onChange={() => setAccion("eliminar")}
                />
                <div>
                  <strong>Opción 2B: Eliminar definitivamente (Solo Comprobante Interno Sin CAI)</strong>
                  <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.85rem", color: "#475569" }}>
                    Elimina el comprobante interno de forma definitiva y requiere recálculo del Cierre Diario de esa fecha.
                  </p>
                </div>
              </label>
            ) : null}
          </div>

          <label>
            Motivo obligatorio
            <textarea
              rows={2}
              value={motivo}
              onChange={(e) => setMotivo(e.target.value)}
              placeholder="Ej. Error en cantidad facturada, devolución acordada con gerencia..."
              required
            />
          </label>

          {localError ? (
            <p className="notice" role="alert" style={{ margin: 0 }}>
              {localError}
            </p>
          ) : null}

          <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem", marginTop: "0.5rem" }}>
            <button type="button" className="button button-quiet" onClick={onClose} disabled={busy}>
              Cancelar
            </button>
            <button type="submit" className="button button-danger" disabled={busy}>
              {busy
                ? "Procesando..."
                : accion === "compensar"
                  ? "Generar compensación"
                  : accion === "eliminar"
                    ? "Eliminar definitivamente"
                    : "Anular factura"}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
