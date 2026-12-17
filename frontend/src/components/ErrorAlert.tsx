import { useState } from "react"

import { ApiError } from "../api.ts"
import type { ErrorDetalleAdmin } from "../api.ts"

export type ErrorAlertValue = ApiError | Error | string | null | undefined

type ErrorAlertProps = {
  error: ErrorAlertValue
  onDismiss?: () => void
  onRetry?: () => void
  className?: string
}

async function copyTextToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // Fallback para contextos HTTP LAN sin permisos de Clipboard API
    }
  }
  if (typeof document === "undefined") return false
  try {
    const textarea = document.createElement("textarea")
    textarea.value = text
    textarea.setAttribute("readonly", "")
    textarea.style.position = "fixed"
    textarea.style.left = "-9999px"
    document.body.appendChild(textarea)
    textarea.select()
    const ok = document.execCommand("copy")
    document.body.removeChild(textarea)
    return ok
  } catch {
    return false
  }
}

function formatUbicacion(detalle: ErrorDetalleAdmin): string {
  const ub = detalle.ubicacion
  if (!ub) return "N/A"
  const filePart = ub.archivo || "N/A"
  const linePart = ub.linea ? `:${ub.linea}` : ""
  const fnPart = ub.funcion && ub.funcion !== "N/A" ? ` (${ub.funcion})` : ""
  return `${filePart}${linePart}${fnPart}`
}

function buildAdminReportText(params: {
  message: string
  errorId?: string
  tipoError?: string
  detalle: ErrorDetalleAdmin
}): string {
  const lines = [
    "=== REPORTE DE ERROR (POLLO) ===",
    `Fecha: ${new Date().toLocaleString()}`,
    `Error ID: ${params.errorId || "N/A"}`,
    `Tipo: ${params.tipoError || "N/A"}`,
    `Mensaje usuario: ${params.message}`,
    `Endpoint: ${params.detalle.endpoint || "N/A"}`,
    `Ubicación: ${formatUbicacion(params.detalle)}`,
    `Excepción: ${params.detalle.excepcion || "N/A"}`,
    `Causa probable: ${params.detalle.causa_probable || "N/A"}`,
    `Acción sugerida: ${params.detalle.accion_sugerida || "N/A"}`,
  ]
  return lines.join("\n")
}

export function ErrorAlert({ error, onDismiss, onRetry, className }: ErrorAlertProps) {
  const [copied, setCopied] = useState(false)

  if (!error) return null

  const isApi = error instanceof ApiError
  const message =
    typeof error === "string"
      ? error
      : isApi
        ? error.mensajeUsuario || error.message
        : error.message || "Ocurrió un error inesperado."

  if (!message.trim()) return null

  const errorId = isApi ? error.errorId : undefined
  const tipoError = isApi ? error.tipoError : undefined
  const detalleAdmin = isApi ? error.detalleAdmin : undefined

  const handleCopy = async () => {
    if (!detalleAdmin) return
    const report = buildAdminReportText({
      message,
      errorId,
      tipoError,
      detalle: detalleAdmin,
    })
    const ok = await copyTextToClipboard(report)
    if (ok) {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2500)
    }
  }

  return (
    <div className={className ? `error-alert ${className}` : "error-alert"} role="alert">
      <div className="error-alert-header">
        <div className="error-alert-main">
          <p className="error-alert-message">{message}</p>
          {errorId ? (
            <span className="error-alert-id" title="Código de seguimiento del error">
              ID: {errorId}
            </span>
          ) : null}
        </div>
        <div className="error-alert-actions">
          {onRetry ? (
            <button type="button" className="error-alert-btn" onClick={onRetry}>
              Reintentar
            </button>
          ) : null}
          {onDismiss ? (
            <button
              type="button"
              className="error-alert-close"
              onClick={onDismiss}
              aria-label="Cerrar aviso de error"
            >
              ×
            </button>
          ) : null}
        </div>
      </div>

      {detalleAdmin ? (
        <details className="error-alert-admin">
          <summary>Ver detalle técnico (Admin)</summary>
          <div className="error-alert-admin-body">
            <dl className="error-alert-grid">
              <div>
                <dt>Tipo de error</dt>
                <dd>
                  <code>{tipoError || "N/A"}</code>
                </dd>
              </div>
              <div>
                <dt>Endpoint</dt>
                <dd>
                  <code>{detalleAdmin.endpoint || "N/A"}</code>
                </dd>
              </div>
              <div>
                <dt>Ubicación</dt>
                <dd>
                  <code>{formatUbicacion(detalleAdmin)}</code>
                </dd>
              </div>
              <div>
                <dt>Excepción</dt>
                <dd>
                  <code>{detalleAdmin.excepcion || "N/A"}</code>
                </dd>
              </div>
              <div>
                <dt>Causa probable</dt>
                <dd>{detalleAdmin.causa_probable || "N/A"}</dd>
              </div>
              <div>
                <dt>Acción sugerida</dt>
                <dd>{detalleAdmin.accion_sugerida || "N/A"}</dd>
              </div>
            </dl>
            <div className="error-alert-admin-footer">
              <button
                type="button"
                className="error-alert-copy-btn"
                onClick={() => void handleCopy()}
              >
                {copied ? "Reporte copiado ✓" : "Copiar reporte"}
              </button>
            </div>
          </div>
        </details>
      ) : null}
    </div>
  )
}
