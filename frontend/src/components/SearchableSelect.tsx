import { forwardRef, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react"

export interface SearchableSelectOption {
  value: string
  label: string
  sublabel?: string
  keywords?: string
  disabled?: boolean
}

export interface SearchableSelectProps {
  options: SearchableSelectOption[]
  value: string
  onChange: (value: string) => void
  placeholder?: string
  searchPlaceholder?: string
  disabled?: boolean
  className?: string
  emptyMessage?: string
  id?: string
}

function normalizeSearch(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
}

export const SearchableSelect = forwardRef<HTMLButtonElement, SearchableSelectProps>(function SearchableSelect(
  {
    options,
    value,
    onChange,
    placeholder = "Seleccionar...",
    searchPlaceholder = "Buscar por nombre, código o RTN...",
    disabled = false,
    className = "",
    emptyMessage = "Sin resultados",
    id,
  },
  ref,
) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [highlightedIndex, setHighlightedIndex] = useState(0)
  const containerRef = useRef<HTMLDivElement>(null)
  const searchInputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)

  const selectedOption = useMemo(
    () => options.find((opt) => opt.value === value) ?? null,
    [options, value]
  )

  const filteredOptions = useMemo(() => {
    const q = normalizeSearch(query).trim()
    if (!q) return options
    return options.filter((opt) => {
      const haystack = normalizeSearch(`${opt.label} ${opt.sublabel ?? ""} ${opt.keywords ?? ""}`)
      return haystack.includes(q)
    })
  }, [options, query])

  useEffect(() => {
    if (!open) return
    setHighlightedIndex(0)
    const timer = window.setTimeout(() => {
      searchInputRef.current?.focus()
    }, 0)
    return () => window.clearTimeout(timer)
  }, [open])

  useEffect(() => {
    setHighlightedIndex(0)
  }, [query])

  useEffect(() => {
    if (!open) return
    const handleClickOutside = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false)
        setQuery("")
      }
    }
    document.addEventListener("mousedown", handleClickOutside)
    return () => document.removeEventListener("mousedown", handleClickOutside)
  }, [open])

  useEffect(() => {
    if (!open || !listRef.current) return
    const activeEl = listRef.current.children[highlightedIndex] as
      | HTMLElement
      | undefined
    activeEl?.scrollIntoView({ block: "nearest" })
  }, [highlightedIndex, open])

  const selectOption = (opt: SearchableSelectOption) => {
    if (opt.disabled) return
    onChange(opt.value)
    setOpen(false)
    setQuery("")
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (disabled) return
    if (!open) {
      if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
        e.preventDefault()
        setOpen(true)
      }
      return
    }

    if (e.key === "Escape") {
      e.preventDefault()
      setOpen(false)
      setQuery("")
    } else if (e.key === "ArrowDown") {
      e.preventDefault()
      setHighlightedIndex((prev) =>
        filteredOptions.length === 0 ? 0 : (prev + 1) % filteredOptions.length
      )
    } else if (e.key === "ArrowUp") {
      e.preventDefault()
      setHighlightedIndex((prev) =>
        filteredOptions.length === 0
          ? 0
          : (prev - 1 + filteredOptions.length) % filteredOptions.length
      )
    } else if (e.key === "Enter") {
      e.preventDefault()
      const opt = filteredOptions[highlightedIndex]
      if (opt && !opt.disabled) {
        selectOption(opt)
      }
    } else if (e.key === "Tab") {
      setOpen(false)
      setQuery("")
    }
  }

  return (
    <div ref={containerRef} className={`searchable-select ${className}`} style={{ position: "relative" }}>
      <button
        ref={ref}
        id={id}
        type="button"
        disabled={disabled}
        onClick={() => {
          if (!disabled) setOpen((prev) => !prev)
        }}
        onKeyDown={handleKeyDown}
        aria-haspopup="listbox"
        aria-expanded={open}
        className="searchable-select-trigger flex w-full items-center justify-between gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-left text-sm text-slate-900 shadow-sm transition-colors hover:border-slate-400 focus:border-slate-500 focus:outline-none disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400"
      >
        <span className="searchable-select-value truncate">
          {selectedOption ? (
            <>
              <span>{selectedOption.label}</span>
              {selectedOption.sublabel ? (
                <span className="searchable-select-sublabel">
                  {selectedOption.sublabel}
                </span>
              ) : null}
            </>
          ) : (
            <span style={{ color: "#94a3b8" }}>{placeholder}</span>
          )}
        </span>
        <svg
          width={16}
          height={16}
          style={{
            width: 16,
            height: 16,
            flexShrink: 0,
            color: "#64748b",
            transform: open ? "rotate(180deg)" : "rotate(0deg)",
            transition: "transform 0.15s ease",
          }}
          className={`w-4 h-4 shrink-0 text-slate-400 transition-transform ${
            open ? "rotate-180" : ""
          }`}
          viewBox="0 0 20 20"
          fill="currentColor"
          aria-hidden="true"
        >
          <path
            fillRule="evenodd"
            d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
            clipRule="evenodd"
          />
        </svg>
      </button>

      {open ? (
        <div className="searchable-select-dropdown">
          <div className="searchable-select-search-wrap">
            <input
              ref={searchInputRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={searchPlaceholder}
              className="searchable-select-search"
            />
          </div>
          <ul
            ref={listRef}
            role="listbox"
            className="searchable-select-list"
          >
            {filteredOptions.length === 0 ? (
              <li className="searchable-select-empty">
                {emptyMessage}
              </li>
            ) : (
              filteredOptions.map((opt, idx) => {
                const isSelected = opt.value === value
                const isHighlighted = idx === highlightedIndex
                return (
                  <li
                    key={opt.value}
                    role="option"
                    aria-selected={isSelected}
                    onMouseEnter={() => setHighlightedIndex(idx)}
                    onClick={() => selectOption(opt)}
                    className={`searchable-select-option ${
                      opt.disabled
                        ? "is-disabled"
                        : isHighlighted
                        ? "is-highlighted"
                        : isSelected
                        ? "is-selected"
                        : ""
                    }`}
                  >
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div className="searchable-select-opt-label">{opt.label}</div>
                      {opt.sublabel ? (
                        <div className="searchable-select-opt-sublabel">
                          {opt.sublabel}
                        </div>
                      ) : null}
                    </div>
                    {isSelected ? (
                      <span style={{ fontSize: "0.75rem", fontWeight: 700, color: "#059669" }}>
                        ✓
                      </span>
                    ) : null}
                  </li>
                )
              })
            )}
          </ul>
        </div>
      ) : null}
    </div>
  )
})
