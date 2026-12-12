import { Link } from "react-router-dom"
import type { HelpFlow } from "../data/helpFlows.ts"

const STEP_COLORS = [
  "bg-blue-600 text-white",
  "bg-emerald-600 text-white",
  "bg-amber-600 text-white",
  "bg-indigo-600 text-white",
]

export function FlowDiagramCard({
  flow,
  onNavigate,
}: {
  flow: HelpFlow
  onNavigate?: () => void
}) {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div>
          <span className="inline-block rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">
            {flow.areaLabel}
          </span>
          <h3 className="mt-1 text-lg font-bold text-slate-900">{flow.title}</h3>
          <p className="text-sm text-slate-600">{flow.subtitle}</p>
        </div>
      </div>

      <div className="flex flex-col items-stretch gap-3 lg:flex-row lg:items-start">
        {flow.steps.map((step, index) => {
          const badgeColor = STEP_COLORS[index % STEP_COLORS.length]
          return (
            <div key={step.number} className="flex flex-1 flex-col items-center gap-2 lg:flex-row">
              <div className="flex h-full w-full flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div>
                  <div className="mb-2 flex items-center gap-2.5">
                    <span
                      className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-bold ${badgeColor}`}
                    >
                      {step.number}
                    </span>
                    <h4 className="text-sm font-bold text-slate-900">{step.title}</h4>
                  </div>
                  <p className="text-xs leading-relaxed text-slate-700">{step.description}</p>
                </div>

                <div className="mt-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-block rounded-md bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-700 ring-1 ring-slate-200">
                      Responsable: {step.owner}
                    </span>
                  </div>

                  {step.goldenRule ? (
                    <div className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] leading-snug text-amber-900">
                      <strong className="font-bold">¡Ojo! Regla de oro:</strong> {step.goldenRule}
                    </div>
                  ) : null}

                  {step.route ? (
                    <Link
                      to={step.route}
                      onClick={onNavigate}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:text-blue-900 hover:underline"
                    >
                      {step.routeLabel ?? "Ir a esta pantalla"} →
                    </Link>
                  ) : null}
                </div>
              </div>

              {index < flow.steps.length - 1 ? (
                <div className="flex shrink-0 items-center justify-center text-lg font-bold text-slate-400">
                  <span className="lg:hidden">↓</span>
                  <span className="hidden lg:inline">→</span>
                </div>
              ) : null}
            </div>
          )
        })}
      </div>
    </article>
  )
}
