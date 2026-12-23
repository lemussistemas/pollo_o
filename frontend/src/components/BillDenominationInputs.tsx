import { formatMoneyBlur, sanitizeMoneyInput } from "../money.ts"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

export const DENOMINACIONES = ["500", "200", "100", "50", "20", "10", "5", "2", "1"] as const

export type DesgloseBilletes = {
  "500": number
  "200": number
  "100": number
  "50": number
  "20": number
  "10": number
  "5": number
  "2": number
  "1": number
  monedas: string
}

export function emptyDesglose(): DesgloseBilletes {
  return {
    "500": 0,
    "200": 0,
    "100": 0,
    "50": 0,
    "20": 0,
    "10": 0,
    "5": 0,
    "2": 0,
    "1": 0,
    monedas: "0.00",
  }
}

export function sumDesglose(d: Partial<DesgloseBilletes> | null | undefined): number {
  if (!d) return 0
  let total = Number(d.monedas || 0) || 0
  for (const denom of DENOMINACIONES) {
    total += Number(denom) * (Number(d[denom] || 0) || 0)
  }
  return Math.round(total * 100) / 100
}

export function hasAnyDesglose(d: Partial<DesgloseBilletes> | null | undefined): boolean {
  return sumDesglose(d) > 0
}

type Props = {
  label?: string
  value: DesgloseBilletes
  onChange: (next: DesgloseBilletes) => void
  available?: Partial<DesgloseBilletes> | null
  compact?: boolean
}

export function BillDenominationInputs({ label, value, onChange, available, compact }: Props) {
  const total = sumDesglose(value)

  function setBill(denom: (typeof DENOMINACIONES)[number], raw: string) {
    const parsed = Math.max(0, Math.floor(Number(raw) || 0))
    onChange({ ...value, [denom]: parsed })
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
      {label ? (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
          <strong style={{ fontSize: "0.9rem" }}>{label}</strong>
          <span className="badge-pill badge-info">
            Total: {total.toLocaleString("es-HN", { style: "currency", currency: "HNL" })}
          </span>
        </div>
      ) : null}
      <div
        className="bill-grid"
        style={compact ? { gridTemplateColumns: "repeat(auto-fill, minmax(92px, 1fr))", gap: "0.4rem" } : undefined}
      >
        {DENOMINACIONES.map((denom) => {
          const disp = available ? Number(available[denom] || 0) : null
          return (
            <label key={denom} className="bill-card" style={{ margin: 0 }}>
              <span className="bill-denom">
                <span>L {denom}</span>
                {disp !== null ? <span className="bill-sub">Disp: {disp}</span> : null}
              </span>
              <SmartNumberInput
                decimals={0}
                min={0}
                value={value[denom] || ""}
                placeholder="0"
                style={{ width: "100%", textAlign: "right", padding: "0.25rem 0.4rem" }}
                onChange={(val) => setBill(denom, val)}
              />
            </label>
          )
        })}
        <label className="bill-card" style={{ margin: 0 }}>
          <span className="bill-denom">
            <span>Monedas (L)</span>
          </span>
          <input
            type="text"
            inputMode="decimal"
            value={value.monedas === "0.00" ? "" : value.monedas}
            placeholder="0.00"
            style={{ width: "100%", textAlign: "right", padding: "0.25rem 0.4rem" }}
            onFocus={(e) => e.currentTarget.select()}
            onChange={(e) => onChange({ ...value, monedas: sanitizeMoneyInput(e.target.value) })}
            onBlur={() => onChange({ ...value, monedas: formatMoneyBlur(value.monedas) || "0.00" })}
          />
        </label>
      </div>
    </div>
  )
}
