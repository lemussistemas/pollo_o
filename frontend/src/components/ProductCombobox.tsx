import { useEffect, useId, useMemo, useRef, useState } from "react"
import type { KeyboardEvent } from "react"

export interface ProductComboboxItem {
  id: number
  codigo?: string | null
  nombre: string
  codigo_barra?: string | null
  codigos_barra?: Array<string | { codigo: string }> | null
  unidad: string
  unidad_label?: string | null
}

export interface ProductComboboxProps<T extends ProductComboboxItem = ProductComboboxItem> {
  productos: T[]
  value: string
  onChange: (productId: string, product: T | null) => void
  placeholder?: string
  emptyMessage?: string
  disabled?: boolean
  required?: boolean
  id?: string
  className?: string
}

export function normalizeProductSearch(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
}

export function formatProductOptionLabel(product: ProductComboboxItem): string {
  const unit =
    product.unidad === "libra"
      ? "LB"
      : product.unidad === "unidad"
      ? "UN"
      : (product.unidad_label || product.unidad || "").toUpperCase()
  return `${product.codigo ? `[${product.codigo}] ` : ""}${product.nombre} (${unit})`
}

export function ProductCombobox<T extends ProductComboboxItem = ProductComboboxItem>({
  productos,
  value,
  onChange,
  placeholder = "Buscar por código, nombre o código de barras…",
  emptyMessage = "No se encontraron productos.",
  disabled = false,
  required = false,
  id,
  className = "",
}: ProductComboboxProps<T>) {
  const reactId = useId()
  const inputId = id || `product-combobox-${reactId}`
  const listboxId = `${inputId}-listbox`

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [isFiltering, setIsFiltering] = useState(false)
  const [highlightedIndex, setHighlightedIndex] = useState(0)

  const containerRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)

  const selectedProduct = useMemo(
    () => productos.find((p) => String(p.id) === value) ?? null,
    [productos, value],
  )

  const selectedLabel = useMemo(
    () => (selectedProduct ? formatProductOptionLabel(selectedProduct) : ""),
    [selectedProduct],
  )

  useEffect(() => {
    setIsFiltering(false)
    setQuery("")
  }, [value])

  const filteredProducts = useMemo(() => {
    if (!isFiltering) return productos
    const tokens = normalizeProductSearch(query).trim().split(/\s+/).filter(Boolean)
    if (tokens.length === 0) return productos
    return productos.filter((p) => {
      const extraBarcodes = (p.codigos_barra ?? [])
        .map((cb) => (typeof cb === "string" ? cb : cb.codigo))
        .filter(Boolean)
        .join(" ")
      const haystack = normalizeProductSearch(
        `${p.codigo ?? ""} ${p.nombre} ${p.codigo_barra ?? ""} ${extraBarcodes}`,
      )
      return tokens.every((token) => haystack.includes(token))
    })
  }, [productos, isFiltering, query])

  useEffect(() => {
    if (filteredProducts.length === 0) {
      setHighlightedIndex(0)
      return
    }
    setHighlightedIndex((prev) => (prev >= filteredProducts.length ? 0 : prev))
  }, [filteredProducts.length])

  useEffect(() => {
    if (!open || !listRef.current) return
    const activeEl = listRef.current.children[highlightedIndex] as HTMLElement | undefined
    activeEl?.scrollIntoView({ block: "nearest" })
  }, [highlightedIndex, open])

  useEffect(() => {
    if (!open) return
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false)
        setIsFiltering(false)
        setQuery("")
      }
    }
    document.addEventListener("mousedown", handleClickOutside)
    return () => document.removeEventListener("mousedown", handleClickOutside)
  }, [open])

  function openDropdown() {
    if (disabled) return
    setOpen(true)
    if (!isFiltering && selectedProduct) {
      const idx = productos.findIndex((p) => String(p.id) === String(selectedProduct.id))
      setHighlightedIndex(idx >= 0 ? idx : 0)
    } else {
      setHighlightedIndex(0)
    }
  }

  function selectProduct(product: T) {
    setOpen(false)
    setIsFiltering(false)
    setQuery("")
    onChange(String(product.id), product)
  }

  function clearSelection() {
    if (disabled) return
    setQuery("")
    setIsFiltering(false)
    setHighlightedIndex(0)
    setOpen(true)
    onChange("", null)
    window.setTimeout(() => {
      inputRef.current?.focus()
    }, 0)
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (disabled) return

    if (e.key === "ArrowDown") {
      e.preventDefault()
      if (!open) {
        openDropdown()
        return
      }
      setHighlightedIndex((prev) =>
        filteredProducts.length === 0 ? 0 : (prev + 1) % filteredProducts.length,
      )
    } else if (e.key === "ArrowUp") {
      e.preventDefault()
      if (!open) {
        openDropdown()
        return
      }
      setHighlightedIndex((prev) =>
        filteredProducts.length === 0
          ? 0
          : (prev - 1 + filteredProducts.length) % filteredProducts.length,
      )
    } else if (e.key === "Enter") {
      e.preventDefault()
      e.stopPropagation()
      if (!open) {
        openDropdown()
        return
      }
      const chosen = filteredProducts[highlightedIndex]
      if (chosen) {
        selectProduct(chosen)
      }
    } else if (e.key === "Escape") {
      if (open) {
        e.preventDefault()
        e.stopPropagation()
        setOpen(false)
        setIsFiltering(false)
        setQuery("")
      }
    } else if (e.key === "Tab") {
      setOpen(false)
      setIsFiltering(false)
      setQuery("")
    }
  }

  const displayValue = isFiltering ? query : selectedLabel
  const showClear = !disabled && (Boolean(value) || (isFiltering && query.length > 0))

  return (
    <div
      ref={containerRef}
      className={`product-combobox ${className}`}
      onBlur={(e) => {
        if (!containerRef.current?.contains(e.relatedTarget as Node)) {
          setOpen(false)
          setIsFiltering(false)
          setQuery("")
        }
      }}
    >
      <div className="product-combobox-control">
        <input
          ref={inputRef}
          id={inputId}
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-required={required}
          aria-activedescendant={
            open && filteredProducts[highlightedIndex]
              ? `${listboxId}-option-${filteredProducts[highlightedIndex].id}`
              : undefined
          }
          autoComplete="off"
          disabled={disabled}
          value={displayValue}
          placeholder={placeholder}
          title={selectedLabel || undefined}
          className={`product-combobox-input${showClear ? " has-clear" : ""}`}
          onFocus={(e) => {
            openDropdown()
            if (selectedLabel && !isFiltering) {
              e.currentTarget.select()
            }
          }}
          onClick={() => {
            if (!open) openDropdown()
          }}
          onChange={(e) => {
            setQuery(e.target.value)
            setIsFiltering(true)
            setHighlightedIndex(0)
            if (!open) setOpen(true)
          }}
          onKeyDown={handleKeyDown}
        />
        {showClear ? (
          <button
            type="button"
            className="product-combobox-clear"
            aria-label="Limpiar producto"
            title="Limpiar y elegir otro producto"
            onMouseDown={(e) => e.preventDefault()}
            onClick={clearSelection}
          >
            ×
          </button>
        ) : null}
        <button
          type="button"
          tabIndex={-1}
          disabled={disabled}
          className="product-combobox-toggle"
          aria-label={open ? "Cerrar lista de productos" : "Mostrar lista de productos"}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            if (disabled) return
            if (open) {
              setOpen(false)
              setIsFiltering(false)
              setQuery("")
            } else {
              openDropdown()
              inputRef.current?.focus()
            }
          }}
        >
          <svg
            width={16}
            height={16}
            viewBox="0 0 20 20"
            fill="currentColor"
            aria-hidden="true"
            style={{
              transform: open ? "rotate(180deg)" : "rotate(0deg)",
              transition: "transform 0.15s ease",
            }}
          >
            <path
              fillRule="evenodd"
              d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
              clipRule="evenodd"
            />
          </svg>
        </button>
      </div>

      {open ? (
        <div className="product-combobox-dropdown">
          <ul ref={listRef} id={listboxId} role="listbox" className="product-combobox-list">
            {filteredProducts.length === 0 ? (
              <li className="product-combobox-empty">{emptyMessage}</li>
            ) : (
              filteredProducts.map((product, idx) => {
                const isSelected = String(product.id) === value
                const isHighlighted = idx === highlightedIndex
                const label = formatProductOptionLabel(product)
                return (
                  <li
                    key={product.id}
                    id={`${listboxId}-option-${product.id}`}
                    role="option"
                    aria-selected={isSelected}
                    onMouseDown={(e) => e.preventDefault()}
                    onMouseEnter={() => setHighlightedIndex(idx)}
                    onClick={() => selectProduct(product)}
                    className={`product-combobox-option${
                      isHighlighted ? " is-highlighted" : ""
                    }${isSelected ? " is-selected" : ""}`}
                  >
                    <span className="product-combobox-opt-label" title={label}>
                      {label}
                    </span>
                    {product.codigo_barra ? (
                      <span className="product-combobox-opt-barcode">{product.codigo_barra}</span>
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
}
