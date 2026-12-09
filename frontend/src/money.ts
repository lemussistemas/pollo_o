/**
 * Sanitiza un input monetario de escritura natural directa (sin desplazamiento ATM).
 * Permite borrar todo el contenido ("") y escribir dígitos con un único punto decimal.
 */
export function sanitizeMoneyInput(raw: string, decimals = 2): string {
  const cleaned = raw.replace(/[^0-9.]/g, "")
  const dotIdx = cleaned.indexOf(".")
  if (dotIdx === -1) return cleaned
  const intPart = cleaned.slice(0, dotIdx)
  const decPart = cleaned.slice(dotIdx + 1).replace(/\./g, "").slice(0, decimals)
  return `${intPart}.${decPart}`
}

/**
 * Formatea a N decimales únicamente en onBlur. Si el campo está vacío, lo deja vacío
 * para que se muestre el placeholder="0.00".
 */
export function formatMoneyBlur(raw: string, decimals = 2): string {
  const trimmed = raw.trim()
  if (!trimmed || trimmed === ".") return ""
  const n = Number(trimmed)
  if (!Number.isFinite(n) || n < 0) return ""
  return n.toFixed(decimals)
}
