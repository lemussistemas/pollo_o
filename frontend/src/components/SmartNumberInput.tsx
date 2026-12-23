import {
  forwardRef,
  type ChangeEvent,
  type FocusEvent,
  type InputHTMLAttributes,
  type KeyboardEvent,
} from "react"

export interface SmartNumberInputProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange" | "min" | "max" | "step"> {
  value: string | number | null | undefined
  onChange: (value: string) => void
  decimals?: number
  stepArrow?: number
  min?: number | string
  max?: number | string
  allowNegative?: boolean
  selectOnFocus?: boolean
  onEnter?: () => void
}

function parseBound(bound: number | string | undefined): number | undefined {
  if (bound === undefined || bound === "") return undefined
  const n = typeof bound === "number" ? bound : Number(bound)
  return Number.isFinite(n) ? n : undefined
}

function countDecimals(raw: string): number {
  const idx = raw.indexOf(".")
  return idx === -1 ? 0 : raw.length - idx - 1
}

export function sanitizeSmartNumber(raw: string, decimals = 2, allowNegative = false): string {
  let sign = ""
  let body = raw
  if (allowNegative && raw.trimStart().startsWith("-")) {
    sign = "-"
  }
  body = body.replace(/[^0-9.]/g, "")
  if (decimals <= 0) {
    return `${sign}${body.replace(/\./g, "")}`
  }
  const dotIdx = body.indexOf(".")
  if (dotIdx === -1) return `${sign}${body}`
  const intPart = body.slice(0, dotIdx)
  const decPart = body.slice(dotIdx + 1).replace(/\./g, "").slice(0, decimals)
  return `${sign}${intPart}.${decPart}`
}

export const SmartNumberInput = forwardRef<HTMLInputElement, SmartNumberInputProps>(function SmartNumberInput(
  {
    value,
    onChange,
    decimals = 2,
    stepArrow = 1,
    min,
    max,
    allowNegative,
    selectOnFocus = true,
    onEnter,
    onFocus,
    onKeyDown,
    inputMode = "decimal",
    autoComplete = "off",
    placeholder,
    disabled,
    readOnly,
    ...rest
  },
  ref,
) {
  const parsedMin = parseBound(min)
  const parsedMax = parseBound(max)
  const canNegative = allowNegative ?? (parsedMin !== undefined && parsedMin < 0)
  const strValue = value === null || value === undefined ? "" : String(value)
  const resolvedPlaceholder = placeholder ?? (decimals === 2 ? "0.00" : "0")

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    const sanitized = sanitizeSmartNumber(e.target.value, decimals, canNegative)
    onChange(sanitized)
  }

  function handleFocus(e: FocusEvent<HTMLInputElement>) {
    if (selectOnFocus) {
      e.currentTarget.select()
    }
    onFocus?.(e)
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !disabled && !readOnly) {
      e.preventDefault()
      const trimmed = strValue.trim()
      const isIncomplete = trimmed === "" || trimmed === "-" || trimmed === "." || trimmed === "-."
      const parsed = isIncomplete ? 0 : Number(trimmed)
      const current = Number.isFinite(parsed) ? parsed : 0
      const existingDecimals = isIncomplete ? 0 : Math.min(Math.max(0, decimals), countDecimals(trimmed))
      const stepDecimals = countDecimals(String(stepArrow))
      const delta = e.key === "ArrowUp" ? stepArrow : -stepArrow
      let next = current + delta

      const effectiveMin = parsedMin !== undefined ? parsedMin : canNegative ? undefined : 0
      let clampedToMin = false
      let clampedToMax = false

      if (effectiveMin !== undefined && next < effectiveMin) {
        next = effectiveMin
        clampedToMin = true
      }
      if (parsedMax !== undefined && next > parsedMax) {
        next = parsedMax
        clampedToMax = true
      }

      let precision = Math.min(Math.max(0, decimals), Math.max(existingDecimals, stepDecimals))
      if (clampedToMin && effectiveMin !== undefined) {
        precision = Math.min(Math.max(0, decimals), Math.max(precision, countDecimals(String(effectiveMin))))
      } else if (clampedToMax && parsedMax !== undefined) {
        precision = Math.min(Math.max(0, decimals), Math.max(precision, countDecimals(String(parsedMax))))
      }

      const formatted = precision > 0 ? next.toFixed(precision) : String(Math.round(next))
      onChange(formatted)
    } else if (e.key === "Enter" && onEnter) {
      e.preventDefault()
      onEnter()
    }

    onKeyDown?.(e)
  }

  return (
    <input
      ref={ref}
      type="text"
      inputMode={inputMode}
      autoComplete={autoComplete}
      placeholder={resolvedPlaceholder}
      value={strValue}
      disabled={disabled}
      readOnly={readOnly}
      onChange={handleChange}
      onFocus={handleFocus}
      onKeyDown={handleKeyDown}
      {...rest}
    />
  )
})
