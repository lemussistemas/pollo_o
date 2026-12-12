import { Link } from "react-router-dom"
import type { HelpFlow } from "../data/helpFlows.ts"

export function FlowDiagramCard({
  flow,
  onNavigate,
}: {
  flow: HelpFlow
  onNavigate?: () => void
}) {
  return (
    <article className="help-flow-card">
      <div className="help-flow-header">
        <div>
          <span className="help-area-badge">{flow.areaLabel}</span>
          <h3 className="help-flow-title">{flow.title}</h3>
          <p className="help-flow-subtitle">{flow.subtitle}</p>
        </div>
      </div>

      <div className="help-steps-flow">
        {flow.steps.map((step, index) => (
          <div key={step.number} className="help-step-slot">
            <div className="help-step-card">
              <div>
                <div className="help-step-head">
                  <span className="help-step-number">{step.number}</span>
                  <div className="help-step-title-wrap">
                    <h4 className="help-step-title">{step.title}</h4>
                    <span className="help-step-owner">Responsable: {step.owner}</span>
                  </div>
                </div>
                <p className="help-step-desc">{step.description}</p>
              </div>

              {step.goldenRule ? (
                <div className="help-golden-rule">
                  <strong>¡Ojo! Regla de oro:</strong> {step.goldenRule}
                </div>
              ) : null}

              {step.route ? (
                <div className="help-step-footer">
                  <Link to={step.route} onClick={onNavigate} className="help-step-btn">
                    {step.routeLabel ?? "Ir a esta pantalla"} →
                  </Link>
                </div>
              ) : null}
            </div>

            {index < flow.steps.length - 1 ? (
              <div className="help-step-arrow" aria-hidden="true">
                <span className="help-step-arrow-h">→</span>
                <span className="help-step-arrow-v">↓</span>
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </article>
  )
}
