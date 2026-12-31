export const BANCOS_HONDURAS = [
  { code: "atlantida", label: "Banco Atlántida" },
  { code: "occidente", label: "Banco de Occidente" },
  { code: "cuscatlan", label: "Banco Cuscatlán" },
  { code: "davivienda", label: "Davivienda" },
  { code: "bac", label: "BAC" },
  { code: "otros", label: "Otros" },
] as const

export const TIPOS_PAGO_BANCO = [
  { code: "voucher", label: "Voucher (POS/Tarjeta)" },
  { code: "transferencia", label: "Transferencia" },
  { code: "deposito", label: "Depósito" },
  { code: "cheque", label: "Cheque" },
] as const

export const FORMAS_PAGO = [
  { code: "efectivo", label: "Efectivo" },
  { code: "transferencia", label: "Transferencia" },
  { code: "deposito", label: "Depósito" },
  { code: "voucher", label: "Voucher (POS/Tarjeta)" },
  { code: "cheque", label: "Cheque" },
] as const

export function nombreBanco(code: string | null | undefined): string {
  if (!code) return "—"
  const found = BANCOS_HONDURAS.find((b) => b.code === code)
  return found ? found.label : code
}

export function nombreTipoPago(code: string | null | undefined): string {
  if (!code) return "—"
  const foundAll = FORMAS_PAGO.find((t) => t.code === code)
  if (foundAll) return foundAll.label
  const found = TIPOS_PAGO_BANCO.find((t) => t.code === code)
  return found ? found.label : code
}
