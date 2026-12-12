import { useState } from "react"
import { HELP_FLOWS } from "../data/helpFlows.ts"
import { FlowDiagramCard } from "./FlowDiagramCard.tsx"

export type QuickGuideScreen = "facturas" | "bodega" | "compras" | "despacho" | "caja"

export function QuickGuideButton({ screen }: { screen: QuickGuideScreen }) {
  const [open, setOpen] = useState(false)
  const flows = HELP_FLOWS.filter((flow) => flow.screenKeys.includes(screen))

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-xs transition hover:bg-slate-50 hover:text-slate-900"
        title="Ver guía visual rápida de esta pantalla"
      >
        <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-slate-200 text-[11px] font-bold text-slate-700">
          ?
        </span>
        Guía rápida
      </button>

      {open ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-label="Guía rápida"
          onClick={() => setOpen(false)}
        >
          <div
            className="max-h-[90vh] w-full max-w-5xl overflow-y-auto rounded-2xl border border-slate-200 bg-slate-50 p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between gap-3 border-b border-slate-200 pb-3">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Guía rápida paso a paso
                </p>
                <h2 className="text-lg font-bold text-slate-900">
                  Cómo trabajar en esta pantalla
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                Cerrar
              </button>
            </div>

            <div className="space-y-4">
              {flows.map((flow) => (
                <FlowDiagramCard
                  key={flow.id}
                  flow={flow}
                  onNavigate={() => setOpen(false)}
                />
              ))}
            </div>
          </div>
        </div>
      ) : null}
    </>
  )
}
