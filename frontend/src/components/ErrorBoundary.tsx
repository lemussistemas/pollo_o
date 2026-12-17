import { Component, useState } from "react"
import type { ErrorInfo, ReactNode } from "react"
import { useLocation } from "react-router-dom"

import { useAuth } from "../auth/useAuth.ts"

type ErrorBoundaryProps = {
  children: ReactNode
  isAdmin?: boolean
  resetKey?: string
}

type ErrorBoundaryState = {
  hasError: boolean
  error: Error | null
  componentStack: string
}

async function copyBoundaryReport(text: string): Promise<boolean> {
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

function AdminErrorDetails({
  error,
  componentStack,
}: {
  error: Error | null
  componentStack: string
}) {
  const [copied, setCopied] = useState(false)

  const report = [
    "=== ERROR DE RENDERIZADO EN MÓDULO (POLLO) ===",
    `Fecha: ${new Date().toLocaleString()}`,
    `Ruta: ${typeof window !== "undefined" ? window.location.pathname : "N/A"}`,
    `Error: ${error ? `${error.name}: ${error.message}` : "Desconocido"}`,
    "",
    "--- Stack ---",
    error?.stack || "N/A",
    "",
    "--- Component Stack ---",
    componentStack.trim() || "N/A",
  ].join("\n")

  const handleCopy = async () => {
    const ok = await copyBoundaryReport(report)
    if (ok) {
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2500)
    }
  }

  return (
    <details className="error-alert-admin">
      <summary>Ver detalle técnico (Admin)</summary>
      <div className="error-alert-admin-body">
        <p style={{ margin: 0 }}>
          <strong>Excepción:</strong>{" "}
          <code>{error ? `${error.name}: ${error.message}` : "Error inesperado"}</code>
        </p>
        {error?.stack ? <pre className="error-boundary-stack">{error.stack}</pre> : null}
        {componentStack.trim() ? (
          <pre className="error-boundary-stack">{componentStack.trim()}</pre>
        ) : null}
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
  )
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = {
    hasError: false,
    error: null,
    componentStack: "",
  }

  static getDerivedStateFromError(error: Error): Partial<ErrorBoundaryState> {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    this.setState({
      error,
      componentStack: info.componentStack || "",
    })
  }

  componentDidUpdate(prevProps: ErrorBoundaryProps) {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false, error: null, componentStack: "" })
    }
  }

  handleReloadModule = () => {
    this.setState({ hasError: false, error: null, componentStack: "" })
  }

  handleReloadPage = () => {
    if (typeof window !== "undefined") {
      window.location.reload()
    }
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children
    }

    return (
      <div className="error-boundary-wrap" role="alert">
        <div className="error-boundary-card">
          <h2 className="error-boundary-title">Ocurrió un error al cargar este módulo</h2>
          <p className="error-boundary-desc">
            No pudimos mostrar esta pantalla correctamente. Puedes intentar recargar el módulo sin
            perder tu sesión actual.
          </p>
          <div className="error-boundary-actions">
            <button type="button" className="btn btn-primary" onClick={this.handleReloadModule}>
              Recargar módulo
            </button>
            <button type="button" className="btn btn-ghost" onClick={this.handleReloadPage}>
              Recargar página
            </button>
          </div>
          {this.props.isAdmin ? (
            <AdminErrorDetails
              error={this.state.error}
              componentStack={this.state.componentStack}
            />
          ) : null}
        </div>
      </div>
    )
  }
}

export function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const location = useLocation()
  const isAdmin = Boolean(user?.is_admin || user?.role?.code === "admin")

  return (
    <ErrorBoundary isAdmin={isAdmin} resetKey={location.pathname}>
      {children}
    </ErrorBoundary>
  )
}
