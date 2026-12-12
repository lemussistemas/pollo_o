import { useEffect, type ReactNode } from "react"

export interface ModalProps {
  open: boolean
  onClose: () => void
  title?: string
  children: ReactNode
  maxWidthClass?: string
}

export function Modal({
  open,
  onClose,
  title,
  children,
  maxWidthClass = "max-w-2xl",
}: ModalProps) {
  useEffect(() => {
    if (!open) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault()
        onClose()
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [open, onClose])

  if (!open) return null

  const maxWidthPx =
    maxWidthClass === "max-w-sm"
      ? 384
      : maxWidthClass === "max-w-md"
        ? 448
        : maxWidthClass === "max-w-lg"
          ? 512
          : maxWidthClass === "max-w-xl"
            ? 576
            : maxWidthClass === "max-w-3xl"
              ? 768
              : maxWidthClass === "max-w-4xl"
                ? 896
                : 672

  return (
    <div
      className="modal-backdrop fixed inset-0 z-50 flex items-center justify-center p-4 backdrop-blur-sm bg-slate-900/60"
      role="dialog"
      aria-modal="true"
      aria-label={title || "Diálogo"}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className={`modal-card relative w-full ${maxWidthClass} max-h-[90vh] overflow-y-auto rounded-xl bg-white text-slate-900 shadow-2xl border border-slate-200 p-6`}
        style={{
          maxWidth: maxWidthPx,
          backgroundColor: "#ffffff",
          color: "#0f172a",
          borderRadius: "0.75rem",
          boxShadow: "0 25px 50px -12px rgba(0, 0, 0, 0.25)",
          border: "1px solid #e2e8f0",
          padding: "1.5rem",
        }}
      >
        <div
          className="flex items-center justify-between gap-4 mb-4"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "1rem",
            marginBottom: "1rem",
          }}
        >
          {title ? (
            <h2 className="text-lg font-semibold text-slate-900" style={{ margin: 0, fontSize: "1.125rem", fontWeight: 600, color: "#0f172a" }}>
              {title}
            </h2>
          ) : (
            <div />
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar"
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition-colors"
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 32,
              height: 32,
              borderRadius: 8,
              border: "1px solid transparent",
              background: "#f8fafc",
              color: "#475569",
              cursor: "pointer",
            }}
          >
            <svg
              width={18}
              height={18}
              style={{ width: 18, height: 18, flexShrink: 0 }}
              className="h-5 w-5"
              viewBox="0 0 20 20"
              fill="currentColor"
              aria-hidden="true"
            >
              <path
                fillRule="evenodd"
                d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z"
                clipRule="evenodd"
              />
            </svg>
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}
