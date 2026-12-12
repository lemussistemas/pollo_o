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
    <section className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Guías de Ayuda
          </p>
          <h1 className="mt-1 text-2xl font-bold text-slate-900">
            Diagramas de flujo paso a paso
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Consulta qué hacer en cada paso del trabajo diario, quién es responsable y qué reglas cuidar.
          </p>
        </div>

        {isGerencia ? (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSelectedArea("all")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                selectedArea === "all"
                  ? "bg-slate-900 text-white"
                  : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              Todas las áreas
            </button>
            {(Object.keys(AREA_LABELS) as HelpArea[]).map((areaKey) => (
              <button
                key={areaKey}
                type="button"
                onClick={() => setSelectedArea(areaKey)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  selectedArea === areaKey
                    ? "bg-slate-900 text-white"
                    : "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {AREA_LABELS[areaKey]}
              </button>
            ))}
          </div>
        ) : null}
      </header>

      <div className="space-y-4">
        {visibleFlows.map((flow) => (
          <FlowDiagramCard key={flow.id} flow={flow} />
        ))}
      </div>
    </section>
  )
}
