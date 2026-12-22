/**
 * Formatea una fecha como YYYY-MM-DD usando la zona horaria local del dispositivo
 * (evita que después de las 18:00 en UTC-6 salte al día siguiente en UTC).
 */
export function getLocalDateISO(date: Date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, "0")
  const day = String(date.getDate()).padStart(2, "0")
  return `${year}-${month}-${day}`
}

/**
 * Formatea año y mes como YYYY-MM usando la zona horaria local del dispositivo.
 */
export function getLocalMonthISO(date: Date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, "0")
  return `${year}-${month}`
}
