import ExcelJS from "exceljs"

export type Hoja = {
  nombre: string
  filas: (string | number | null)[][]
  columnasMonto?: number[]
}

export type Informe = {
  titulo: string
  subtitulo: string
}

const NAVY = "FF10284A"
const GOLD = "FFFFE14A"
const MUTED = "FF5D6D86"
const LINE = "FFD5E0EF"

function nombreHoja(value: string) {
  const clean = value.replace(/[\\/?*[\]:]/g, " ").trim()
  return (clean || "Hoja").slice(0, 31)
}

function columna(index: number) {
  let n = index
  let name = ""
  while (n > 0) {
    const resto = (n - 1) % 26
    name = String.fromCharCode(65 + resto) + name
    n = Math.floor((n - 1) / 26)
  }
  return name
}

function encabezados(fila: (string | number | null)[]) {
  const vistos = new Map<string, number>()
  return fila.map((cell) => {
    const base = String(cell ?? "").trim() || "Dato"
    const veces = vistos.get(base) ?? 0
    vistos.set(base, veces + 1)
    return veces === 0 ? base : `${base} ${veces + 1}`
  })
}

function esMonto(hoja: Hoja, index: number) {
  return hoja.columnasMonto?.includes(index) ?? false
}

export function textoCelda(value: string | number | null, monto: boolean) {
  if (value === null || value === undefined || value === "") return ""
  if (typeof value === "number") {
    const decimales = monto || !Number.isInteger(value) ? 2 : 0
    return value.toLocaleString("es-HN", { minimumFractionDigits: decimales, maximumFractionDigits: decimales })
  }
  return String(value)
}

export async function downloadExcel(filename: string, hojas: Hoja[], informe: Informe) {
  const book = new ExcelJS.Workbook()
  book.creator = "Depósito Olanchito"
  book.created = new Date()
  const usados = new Set<string>()

  hojas.forEach((hoja, indice) => {
    let nombre = nombreHoja(hoja.nombre)
    while (usados.has(nombre)) nombre = nombreHoja(`${nombre.slice(0, 28)} ${indice + 1}`)
    usados.add(nombre)
    const sheet = book.addWorksheet(nombre, {
      pageSetup: { orientation: "landscape", fitToPage: true, fitToWidth: 1, fitToHeight: 0 },
      headerFooter: { oddHeader: "&LDepósito Olanchito&RPollo Rey", oddFooter: "&C&P" },
      properties: { tabColor: { argb: indice === 0 ? GOLD : NAVY } },
    })
    const [encabezado, ...datos] = hoja.filas
    const headers = encabezados(encabezado ?? ["Dato"])
    const ancho = Math.max(headers.length, 1)
    const ultima = columna(ancho)
    const filas = datos.length > 0 ? datos : [Array.from({ length: ancho }, () => "")]

    sheet.mergeCells(`A1:${ultima}1`)
    sheet.mergeCells(`A2:${ultima}2`)
    sheet.mergeCells(`A3:${ultima}3`)
    const marca = sheet.getCell("A1")
    marca.value = "DEPÓSITO OLANCHITO · POLLO REY"
    marca.font = { name: "Calibri", size: 16, bold: true, color: { argb: "FFFFFFFF" } }
    marca.fill = { type: "pattern", pattern: "solid", fgColor: { argb: NAVY } }
    marca.alignment = { vertical: "middle", horizontal: "left", indent: 1 }
    sheet.getRow(1).height = 30
    const titulo = sheet.getCell("A2")
    titulo.value = informe.titulo
    titulo.font = { name: "Calibri", size: 14, bold: true, color: { argb: NAVY } }
    titulo.alignment = { vertical: "middle", indent: 1 }
    sheet.getRow(2).height = 22
    const nota = sheet.getCell("A3")
    nota.value = `${hoja.nombre}. ${informe.subtitulo}`
    nota.font = { name: "Calibri", size: 11, color: { argb: MUTED } }
    nota.alignment = { vertical: "middle", wrapText: true, indent: 1 }
    sheet.getRow(3).height = 32

    sheet.addTable({
      name: `Informe${indice + 1}`,
      ref: "A5",
      headerRow: true,
      totalsRow: false,
      style: { theme: "TableStyleMedium2", showRowStripes: true },
      columns: headers.map((name) => ({ name, filterButton: true })),
      rows: filas.map((fila) => headers.map((_, index) => fila[index] ?? "")),
    })

    headers.forEach((header, index) => {
      let maximo = header.length
      for (const fila of filas) {
        const texto = textoCelda(fila[index] ?? "", esMonto(hoja, index))
        if (texto.length > maximo) maximo = texto.length
      }
      const column = sheet.getColumn(index + 1)
      column.width = Math.min(Math.max(maximo + 3, 14), 46)
      if (!esMonto(hoja, index)) return
      column.numFmt = "#,##0.00"
      for (let row = 0; row < filas.length; row += 1) {
        const cell = sheet.getCell(6 + row, index + 1)
        if (typeof cell.value === "number") cell.numFmt = "#,##0.00"
      }
    })

    sheet.views = [{ state: "frozen", ySplit: 5, showGridLines: false }]
    sheet.pageSetup.printTitlesRow = "1:5"
    sheet.getRow(5).font = { name: "Calibri", bold: true, color: { argb: "FFFFFFFF" } }
    sheet.getRow(5).alignment = { vertical: "middle" }
    sheet.getRow(5).height = 22
    for (let row = 6; row < 6 + filas.length; row += 1) {
      sheet.getRow(row).alignment = { vertical: "middle", wrapText: true }
      sheet.getRow(row).eachCell({ includeEmpty: false }, (cell) => {
        cell.border = {
          bottom: { style: "thin", color: { argb: LINE } },
        }
      })
    }
  })

  const buffer = await book.xlsx.writeBuffer()
  const blob = new Blob([buffer], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" })
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = filename.endsWith(".xlsx") ? filename : `${filename}.xlsx`
  link.click()
  URL.revokeObjectURL(url)
}

function escapeHtml(value: string) {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
}

export function downloadPdf(filename: string, titulo: string, subtitulo: string, hojas: Hoja[]) {
  const popup = window.open("", "_blank")
  if (!popup) return false
  const sections = hojas
    .map((hoja) => {
      const [header, ...rows] = hoja.filas
      const head = (header ?? [])
        .map((cell) => `<th>${escapeHtml(textoCelda(cell, false))}</th>`)
        .join("")
      const body = rows
        .map((row) => {
          const cells = (header ?? []).map((_, index) => {
            const text = textoCelda(row[index] ?? "", esMonto(hoja, index))
            const mark = text === "Sin coordenadas" ? " class=\"sin\"" : ""
            const align = esMonto(hoja, index) ? " class=\"num\"" : ""
            return `<td${mark || align}>${escapeHtml(text)}</td>`
          })
          return `<tr>${cells.join("")}</tr>`
        })
        .join("")
      return `<section><h2>${escapeHtml(hoja.nombre)}</h2><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></section>`
    })
    .join("")
  popup.document.open()
  popup.document.write(`<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <title>${escapeHtml(filename.replace(/\.pdf$/i, ""))}</title>
  <style>
    body { margin: 24px; color: #10284a; font-family: "Segoe UI", "Source Sans 3", sans-serif; }
    header { border-bottom: 4px solid #10284a; padding-bottom: 10px; margin-bottom: 18px; }
    .kicker { margin: 0; color: #c4121a; font-size: 11px; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; }
    h1 { margin: 4px 0 0; font-size: 22px; }
    p { margin: 4px 0 0; color: #5b6b82; }
    h2 { margin: 18px 0 6px; font-size: 15px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th { background: #10284a; color: #fff; text-align: left; padding: 7px 8px; }
    td { border-bottom: 1px solid #d5e0ef; padding: 5px 8px; vertical-align: top; }
    tr:nth-child(even) td { background: #f4f7fb; }
    .num { text-align: right; font-variant-numeric: tabular-nums; }
    .sin { color: #8a6400; font-weight: 700; }
    @page { margin: 14mm; }
  </style>
</head>
<body>
  <header>
    <p class="kicker">Depósito Olanchito · Pollo Rey</p>
    <h1>${escapeHtml(titulo)}</h1>
    <p>${escapeHtml(subtitulo)}</p>
  </header>
  ${sections}
</body>
</html>`)
  popup.document.close()
  popup.setTimeout(() => popup.print(), 300)
  return true
}
