import { useMemo, useState } from "react"
import type { CSSProperties } from "react"

export type SortDirection = "asc" | "desc"

export interface SortConfig<K extends string = string> {
  key: K
  direction: SortDirection
}

const EMPTY_STRINGS = new Set([
  "",
  "-",
  "—",
  "n/a",
  "na",
  "null",
  "sin asignar",
  "sin serie",
  "sin fecha",
  "sin ruta",
  "sin coordenadas",
  "sin cliente asignado",
])

function isEmptyValue(value: unknown): boolean {
  if (value === null || value === undefined) return true
  if (typeof value === "number") return Number.isNaN(value)
  if (typeof value === "string") {
    const cleaned = value.trim().toLowerCase()
    return EMPTY_STRINGS.has(cleaned)
  }
  return false
}

function parseDateTimestamp(value: unknown): number | null {
  if (value instanceof Date) {
    const t = value.getTime()
    return Number.isNaN(t) ? null : t
  }
  if (typeof value !== "string") return null
  const s = value.trim()
  if (!s) return null

  // ISO: YYYY-MM-DD or YYYY-MM-DDTHH:mm...
  const isoMatch = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2})(?::(\d{2}))?)?/)
  if (isoMatch) {
    const [, y, m, d, hh = "0", mm = "0", ss = "0"] = isoMatch
    return Date.UTC(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss))
  }

  // DD/MM/YYYY [HH:mm[:ss]]
  const latamMatch = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$/)
  if (latamMatch) {
    const [, d, m, y, hh = "0", mm = "0", ss = "0"] = latamMatch
    return Date.UTC(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss))
  }

  return null
}

function parseNumericValue(value: unknown): number | null {
  if (typeof value === "number") return Number.isNaN(value) ? null : value
  if (typeof value === "boolean") return value ? 1 : 0
  if (typeof value !== "string") return null

  let s = value.trim()
  if (!s) return null

  // Strip common currency prefixes/symbols, percentage, and thousand separators
  s = s
    .replace(/\bHNL\b/gi, "")
    .replace(/^\s*([+-]?)\s*[L$€£]\s*/i, "$1")
    .replace(/\s*[L$€£%]\s*$/i, "")
    .replace(/,/g, "")
    .replace(/\s+/g, "")

  if (/^[+-]?\d+(?:\.\d+)?$/.test(s)) {
    const num = Number(s)
    return Number.isNaN(num) ? null : num
  }
  return null
}

export function compareValues(a: unknown, b: unknown, direction: SortDirection = "asc"): number {
  const aEmpty = isEmptyValue(a)
  const bEmpty = isEmptyValue(b)
  if (aEmpty && bEmpty) return 0
  // Empty values always stay at the bottom regardless of asc/desc
  if (aEmpty) return 1
  if (bEmpty) return -1

  const factor = direction === "asc" ? 1 : -1

  const da = parseDateTimestamp(a)
  const db = parseDateTimestamp(b)
  if (da !== null && db !== null) {
    return (da - db) * factor
  }

  const na = parseNumericValue(a)
  const nb = parseNumericValue(b)
  if (na !== null && nb !== null) {
    return (na - nb) * factor
  }

  return (
    String(a)
      .trim()
      .localeCompare(String(b).trim(), "es", { sensitivity: "base", numeric: true }) * factor
  )
}

export function useSortableData<T>(
  items: readonly T[],
  accessors?: Record<string, (item: T) => unknown>,
  initialSort: SortConfig<string> | null = null,
) {
  const [sortConfig, setSortConfig] = useState<SortConfig<string> | null>(initialSort)

  const requestSort = (key: string) => {
    setSortConfig((prev) => {
      if (!prev || prev.key !== key) return { key, direction: "asc" }
      if (prev.direction === "asc") return { key, direction: "desc" }
      return null
    })
  }

  const sortedItems = useMemo(() => {
    const list: readonly T[] = Array.isArray(items) ? items : []
    if (!sortConfig) return [...list]
    const { key, direction } = sortConfig
    const accessor = accessors?.[key]
    return [...list].sort((a, b) => {
      const va = accessor ? accessor(a) : (a as Record<string, unknown> | null | undefined)?.[key]
      const vb = accessor ? accessor(b) : (b as Record<string, unknown> | null | undefined)?.[key]
      return compareValues(va, vb, direction)
    })
  }, [items, sortConfig, accessors])

  return { sortedItems, sortConfig, requestSort, setSortConfig }
}

interface SortableThProps<K extends string = string> {
  label: string
  sortKey: K
  sortConfig: SortConfig<K> | null
  onSort: (key: K) => void
  className?: string
  style?: CSSProperties
  align?: "left" | "right" | "center"
}

export function SortableTh<K extends string = string>({
  label,
  sortKey,
  sortConfig,
  onSort,
  className,
  style,
  align,
}: SortableThProps<K>) {
  const isActive = sortConfig?.key === sortKey
  const indicator = !isActive ? "⇅" : sortConfig.direction === "asc" ? "↑" : "↓"
  const ariaSort = !isActive ? "none" : sortConfig.direction === "asc" ? "ascending" : "descending"

  const thClass = [className, align === "right" ? "num" : ""].filter(Boolean).join(" ") || undefined

  return (
    <th className={thClass} style={style} aria-sort={ariaSort}>
      <button
        type="button"
        className={`sort-th-btn${isActive ? " sort-th-active" : ""}${align === "right" ? " sort-th-right" : ""}`}
        onClick={() => onSort(sortKey)}
      >
        <span>{label}</span>
        <span className="sort-indicator" aria-hidden="true">
          {indicator}
        </span>
      </button>
    </th>
  )
}
