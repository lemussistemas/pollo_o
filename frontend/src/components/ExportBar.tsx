export function ExportBar({
  excel,
  pdf,
  busy = false,
}: {
  excel: () => void
  pdf: () => void
  busy?: boolean
}) {
  return (
    <div className="export-bar" role="group" aria-label="Exportar">
      <button type="button" className="button button-secondary" onClick={excel} disabled={busy}>
        {busy ? "Exportando…" : "Excel"}
      </button>
      <button type="button" className="button button-quiet" onClick={pdf} disabled={busy}>
        PDF
      </button>
    </div>
  )
}
