import { useMemo, useState } from "react"
import { useAuth } from "../auth/useAuth.ts"
import { FlowDiagramCard } from "../components/FlowDiagramCard.tsx"
import { AREA_LABELS, HELP_FLOWS, type HelpArea } from "../data/helpFlows.ts"

type AreaFilter = "all" | HelpArea

export function HelpGuidesPage() {
  const { user } = useAuth()
  const roleName = (user?.role?.name ?? "").toLowerCase()
  const isGerencia = roleName.includes("gerencia")
  const isContabilidad = roleName.includes("contabilidad") || roleName.includes("contador")
  const isBodega = roleName.includes("bodega") || roleName.includes("inventario")
  const isCaja = roleName.includes("caja") || roleName.includes("factur")
  const isVendedor = roleName.includes("vendedor") || roleName.includes("ruta")

  const [selectedArea, setSelectedArea] = useState<AreaFilter>("all")

  const visibleFlows = useMemo(() => {
    if (isGerencia) {
      if (selectedArea === "all") return HELP_FLOWS
      return HELP_FLOWS.filter((flow) => flow.area === selectedArea)
    }
    if (isContabilidad) {
      return HELP_FLOWS.filter(
        (flow) =>
          flow.area === "contabilidad" ||
          flow.area === "bodega" ||
          flow.area === "caja" ||
          flow.area === "rutas",
      )
    }
    if (isBodega) {
      return HELP_FLOWS.filter((flow) => flow.area === "bodega")
    }
    if (isCaja) {
      return HELP_FLOWS.filter((flow) => flow.area === "caja")
    }
    if (isVendedor) {
      return HELP_FLOWS.filter((flow) => flow.area === "rutas")
    }
    return HELP_FLOWS.filter((flow) => flow.area === "caja")
  }, [isGerencia, isContabilidad, isBodega, isCaja, isVendedor, selectedArea])

  return (
    <section className="help-page">
      <header className="help-header">
        <div>
          <p className="help-eyebrow">Guías de Ayuda</p>
          <h1 className="help-title">Diagramas de flujo paso a paso</h1>
          <p className="help-subtitle">
            Consulta qué hacer en cada paso del trabajo diario, quién es responsable y qué reglas cuidar.
          </p>
        </div>

        {isGerencia ? (
          <div className="help-filter-bar">
            <button
              type="button"
              onClick={() => setSelectedArea("all")}
              className={`help-filter-pill${selectedArea === "all" ? " is-active" : ""}`}
            >
              Todas las áreas
            </button>
            {(Object.keys(AREA_LABELS) as HelpArea[]).map((areaKey) => (
              <button
                key={areaKey}
                type="button"
                onClick={() => setSelectedArea(areaKey)}
                className={`help-filter-pill${selectedArea === areaKey ? " is-active" : ""}`}
              >
                {AREA_LABELS[areaKey]}
              </button>
            ))}
          </div>
        ) : null}
      </header>

      <div>
        {visibleFlows.map((flow) => (
          <FlowDiagramCard key={flow.id} flow={flow} />
        ))}
      </div>
    </section>
  )
}
