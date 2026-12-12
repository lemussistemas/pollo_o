import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import { Link } from "react-router-dom"
import { QUICK_GUIDE_FLOWS, type QuickGuideScreenKey } from "../data/helpFlows.ts"
import { FlowDiagramCard } from "./FlowDiagramCard.tsx"

export type QuickGuideScreen = QuickGuideScreenKey

export function QuickGuideButton({ screen }: { screen: QuickGuideScreen }) {
  const [open, setOpen] = useState(false)
  const flow = QUICK_GUIDE_FLOWS[screen]

  useEffect(() => {
    if (!open) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false)
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [open])

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="qg-trigger-btn"
        title="Ver guía visual rápida de esta pantalla"
      >
        <span className="qg-trigger-icon" aria-hidden="true">
          ?
        </span>
        <span>Guía rápida</span>
      </button>

      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              className="qg-backdrop"
              role="dialog"
              aria-modal="true"
              aria-label={`Guía rápida: ${flow.title}`}
              onClick={() => setOpen(false)}
            >
              <div className="qg-modal" onClick={(e) => e.stopPropagation()}>
                <div className="qg-modal-head">
                  <div>
                    <p className="qg-modal-eyebrow">Guía rápida paso a paso</p>
                    <h2 className="qg-modal-title">{flow.title}</h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => setOpen(false)}
                    className="qg-close-btn"
                    aria-label="Cerrar guía rápida"
                  >
                    <span aria-hidden="true">×</span>
                    <span>Cerrar</span>
                  </button>
                </div>

                <div className="qg-modal-body">
                  <FlowDiagramCard flow={flow} onNavigate={() => setOpen(false)} />
                </div>

                <div className="qg-modal-foot">
                  <span className="qg-modal-hint">Pulsa Escape o Cerrar para volver a tu pantalla.</span>
                  <Link to="/guias" onClick={() => setOpen(false)} className="qg-all-guides-link">
                    Ver todas las guías por rol →
                  </Link>
                </div>
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  )
}
