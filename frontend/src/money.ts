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

const UNIDADES = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
const ESPECIALES = ["DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISEIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE"]
const DECENAS = ["", "", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"]
const CENTENAS = ["", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]

function convertirGrupo(n: number): string {
  if (n === 0) return ""
  if (n === 100) return "CIEN"
  const c = Math.floor(n / 100)
  const d = Math.floor((n % 100) / 10)
  const u = n % 10
  const partes: string[] = []
  if (c > 0) partes.push(CENTENAS[c])
  const rest = n % 100
  if (rest >= 10 && rest <= 19) {
    partes.push(ESPECIALES[rest - 10])
  } else if (rest >= 21 && rest <= 29) {
    partes.push(`VEINTI${UNIDADES[u]}`)
  } else {
    if (d > 0) partes.push(DECENAS[d])
    if (u > 0) partes.push(d > 2 ? `Y ${UNIDADES[u]}` : UNIDADES[u])
  }
  return partes.join(" ").trim()
}

function enteroALetras(n: number): string {
  if (n === 0) return "CERO"
  const millones = Math.floor(n / 1_000_000)
  const miles = Math.floor((n % 1_000_000) / 1000)
  const cientos = n % 1000
  const partes: string[] = []
  if (millones > 0) {
    partes.push(millones === 1 ? "UN MILLON" : `${convertirGrupo(millones)} MILLONES`)
  }
  if (miles > 0) {
    partes.push(miles === 1 ? "MIL" : `${convertirGrupo(miles)} MIL`)
  }
  if (cientos > 0) {
    partes.push(convertirGrupo(cientos))
  }
  return partes.join(" ").trim()
}

export function numeroALetrasLempiras(monto: number): string {
  const safe = Number.isFinite(monto) && monto >= 0 ? Math.round(monto * 100) / 100 : 0
  const entero = Math.floor(safe)
  const centavos = Math.round((safe - entero) * 100)
  const centStr = String(centavos).padStart(2, "0")
  return `SON: ${enteroALetras(entero)} CON ${centStr}/100 LEMPIRAS`
}
