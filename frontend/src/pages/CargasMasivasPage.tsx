import { useCallback, useEffect, useState } from "react"
import type { ChangeEvent } from "react"

import { ApiError, api, downloadAuthorized } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"

type TipoImportacion = "productos" | "clientes" | "proveedores" | "existencias"
type ModoDuplicados = "omitir" | "actualizar"

interface FilaValidacion {
  fila: number
  estado: "valida" | "duplicado" | "error"
  duplicado_bd: boolean
  duplicado_archivo: boolean
  datos: Record<string, string>
  errores: string[]
}

interface ValidacionResponse {
  tipo: TipoImportacion
  tipo_label: string
  archivo: string
  modo_duplicados: ModoDuplicados
  columnas: string[]
  resumen: {
    total_filas: number
    validas: number
    con_errores: number
    duplicados: number
  }
  filas: FilaValidacion[]
}

interface HistorialItem {
  id: number
  usuario_nombre: string
  tipo: TipoImportacion
  tipo_label: string
  archivo: string
  modo_duplicados: ModoDuplicados
  total_filas: number
  insertados: number
  actualizados: number
  omitidos: number
  errores: number
  fecha: string
}

interface EjecucionResponse {
  tipo: TipoImportacion
  tipo_label: string
  archivo: string
  modo_duplicados: ModoDuplicados
  resumen: {
    total_filas: number
    insertados: number
    actualizados: number
    omitidos: number
    errores: number
  }
  historial: HistorialItem
  filas: FilaValidacion[]
}

const PLANTILLAS: {
  tipo: TipoImportacion
  titulo: string
  descripcion: string
  obligatorios: string
}[] = [
  {
    tipo: "productos",
    titulo: "Productos",
    descripcion: "Catálogo de artículos, categoría, unidad (unidad/libra), impuesto y precios.",
    obligatorios: "Obligatorios: codigo, nombre",
  },
  {
    tipo: "clientes",
    titulo: "Clientes",
    descripcion: "Cartera de clientes con RTN, ruta, punto de venta y condiciones de crédito.",
    obligatorios: "Obligatorios: nombre",
  },
  {
    tipo: "proveedores",
    titulo: "Proveedores",
    descripcion: "Directorio de proveedores con RTN, contacto y plazo de pago.",
    obligatorios: "Obligatorios: nombre",
  },
  {
    tipo: "existencias",
    titulo: "Saldos / Existencias Iniciales",
    descripcion: "Inventario inicial por código de producto, ubicación, lote y costo unitario.",
    obligatorios: "Obligatorios: codigo_producto, cantidad",
  },
]

function formatFecha(iso: string): string {
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return iso
  return dt.toLocaleString("es-HN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  })
}

export function CargasMasivasPage() {
  const { user } = useAuth()
  const roleCode = user?.role?.code ?? ""
  const isGerencia = Boolean(user?.is_admin || roleCode === "admin" || roleCode === "gerencia")

  const [tipo, setTipo] = useState<TipoImportacion>("productos")
  const [modoDuplicados, setModoDuplicados] = useState<ModoDuplicados>("omitir")
  const [archivo, setArchivo] = useState<File | null>(null)
  const [validacion, setValidacion] = useState<ValidacionResponse | null>(null)
  const [resultadoEjecucion, setResultadoEjecucion] = useState<EjecucionResponse | null>(null)
  const [historial, setHistorial] = useState<HistorialItem[]>([])
  const [soloErrores, setSoloErrores] = useState(false)

  const [loadingHistorial, setLoadingHistorial] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [validating, setValidating] = useState(false)
  const [executing, setExecuting] = useState(false)
  const [errorMsg, setErrorMsg] = useState("")
  const [successMsg, setSuccessMsg] = useState("")

  const cargarHistorial = useCallback(async () => {
    setLoadingHistorial(true)
    try {
      const data = await api<HistorialItem[]>("/api/importaciones/historial/")
      setHistorial(data)
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(err.message)
      }
    } finally {
      setLoadingHistorial(false)
    }
  }, [])

  useEffect(() => {
    if (isGerencia) {
      void cargarHistorial()
    }
  }, [isGerencia, cargarHistorial])

  const handleDescargarPlantilla = async (targetTipo: TipoImportacion = tipo) => {
    setErrorMsg("")
    setDownloading(true)
    try {
      await downloadAuthorized(
        `/api/importaciones/plantilla/${targetTipo}/`,
        `plantilla_${targetTipo}.xlsx`,
      )
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "No se pudo descargar la plantilla.")
    } finally {
      setDownloading(false)
    }
  }

  const handleArchivoChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] ?? null
    setArchivo(file)
    setValidacion(null)
    setResultadoEjecucion(null)
    setErrorMsg("")
    setSuccessMsg("")
  }

  const handleValidar = async (modoOverride?: ModoDuplicados) => {
    if (!archivo) {
      setErrorMsg("Selecciona un archivo .xlsx antes de validar.")
      return
    }
    setErrorMsg("")
    setSuccessMsg("")
    setResultadoEjecucion(null)
    setValidating(true)
    try {
      const form = new FormData()
      form.append("tipo", tipo)
      form.append("modo_duplicados", modoOverride ?? modoDuplicados)
      form.append("archivo", archivo)
      const data = await api<ValidacionResponse>("/api/importaciones/validar/", {
        method: "POST",
        body: form,
      })
      setValidacion(data)
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Error al validar el archivo Excel.")
      setValidacion(null)
    } finally {
      setValidating(false)
    }
  }

  const handleEjecutar = async () => {
    if (!archivo) {
      setErrorMsg("Selecciona un archivo .xlsx antes de confirmar la importación.")
      return
    }
    setErrorMsg("")
    setSuccessMsg("")
    setExecuting(true)
    try {
      const form = new FormData()
      form.append("tipo", tipo)
      form.append("modo_duplicados", modoDuplicados)
      form.append("archivo", archivo)
      const data = await api<EjecucionResponse>("/api/importaciones/ejecutar/", {
        method: "POST",
        body: form,
      })
      setResultadoEjecucion(data)
      setSuccessMsg(
        `Importación completada: ${data.resumen.insertados} insertados, ${data.resumen.actualizados} actualizados, ${data.resumen.omitidos} omitidos.`,
      )
      await cargarHistorial()
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "Error al ejecutar la importación.")
    } finally {
      setExecuting(false)
    }
  }

  if (!isGerencia) {
    return (
      <div className="page">
        <div className="panel">
          <h2>Acceso restringido</h2>
          <p>Solo Gerencia o Administración pueden acceder a Cargas Masivas.</p>
        </div>
      </div>
    )
  }

  const filasVisibles = validacion
    ? soloErrores
      ? validacion.filas.filter((f) => f.estado !== "valida")
      : validacion.filas
    : []

  const columnasPreview = validacion ? validacion.columnas.slice(0, 6) : []

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Cargas Masivas e Intercambio</h1>
          <p className="muted">
            Importación controlada de catálogos y saldos iniciales desde Excel (.xlsx) con vista previa y validación por fila.
          </p>
        </div>
      </div>

      {errorMsg ? (
        <div
          className="panel"
          style={{
            borderColor: "#fca5a5",
            backgroundColor: "#fef2f2",
            color: "#991b1b",
            marginBottom: "1rem",
          }}
        >
          <strong>Error:</strong> {errorMsg}
        </div>
      ) : null}

      {successMsg ? (
        <div
          className="panel"
          style={{
            borderColor: "#86efac",
            backgroundColor: "#f0fdf4",
            color: "#166534",
            marginBottom: "1rem",
          }}
        >
          <strong>Listo:</strong> {successMsg}
        </div>
      ) : null}

      {/* PASO 1: Seleccionar tipo y descargar plantilla */}
      <section className="panel" style={{ marginBottom: "1rem" }}>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.75rem",
            marginBottom: "0.9rem",
          }}
        >
          <div>
            <h2 style={{ margin: 0 }}>Paso 1 · Selecciona tipo y descarga plantilla</h2>
            <p className="muted" style={{ margin: "0.25rem 0 0" }}>
              Cada plantilla incluye los encabezados exactos y una fila de ejemplo.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={downloading}
            onClick={() => void handleDescargarPlantilla(tipo)}
          >
            {downloading ? "Descargando..." : `Descargar plantilla (${PLANTILLAS.find((p) => p.tipo === tipo)?.titulo})`}
          </button>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: "0.75rem",
          }}
        >
          {PLANTILLAS.map((item) => {
            const active = tipo === item.tipo
            return (
              <button
                key={item.tipo}
                type="button"
                onClick={() => {
                  setTipo(item.tipo)
                  setValidacion(null)
                  setResultadoEjecucion(null)
                  setErrorMsg("")
                  setSuccessMsg("")
                }}
                style={{
                  textAlign: "left",
                  padding: "0.85rem",
                  borderRadius: "10px",
                  border: active ? "2px solid var(--primary, #1e3a5f)" : "1px solid var(--border, #d8dee6)",
                  backgroundColor: active ? "#f0f6ff" : "#ffffff",
                  cursor: "pointer",
                }}
              >
                <div style={{ fontWeight: 700, marginBottom: "0.25rem", color: "#0f172a" }}>{item.titulo}</div>
                <div style={{ fontSize: "0.85rem", color: "#475569", marginBottom: "0.4rem" }}>{item.descripcion}</div>
                <div style={{ fontSize: "0.78rem", color: "#1e3a5f", fontWeight: 600 }}>{item.obligatorios}</div>
              </button>
            )
          })}
        </div>
      </section>

      {/* PASO 2: Subir archivo y vista previa (Dry-Run) */}
      <section className="panel" style={{ marginBottom: "1rem" }}>
        <h2 style={{ marginTop: 0 }}>Paso 2 · Subir Excel y Vista Previa (Sin guardar)</h2>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
            gap: "0.9rem",
            alignItems: "end",
          }}
        >
          <div>
            <label htmlFor="excel-upload" style={{ display: "block", fontWeight: 600, marginBottom: "0.35rem" }}>
              Archivo Excel (.xlsx)
            </label>
            <input
              id="excel-upload"
              type="file"
              accept=".xlsx"
              onChange={handleArchivoChange}
              style={{ width: "100%" }}
            />
          </div>

          <div>
            <label htmlFor="modo-duplicados" style={{ display: "block", fontWeight: 600, marginBottom: "0.35rem" }}>
              Si ya existe en base de datos
            </label>
            <select
              id="modo-duplicados"
              value={modoDuplicados}
              onChange={(e) => {
                const nextModo = e.target.value as ModoDuplicados
                setModoDuplicados(nextModo)
                if (archivo && validacion) {
                  void handleValidar(nextModo)
                }
              }}
              style={{ width: "100%", padding: "0.5rem", borderRadius: "8px", border: "1px solid #cbd5e1" }}
            >
              <option value="omitir">Omitir duplicados (solo insertar nuevos)</option>
              <option value="actualizar">Actualizar registros existentes por código/clave</option>
            </select>
          </div>

          <div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!archivo || validating}
              onClick={() => void handleValidar()}
              style={{ width: "100%" }}
            >
              {validating ? "Validando..." : "Validar archivo (Vista previa)"}
            </button>
          </div>
        </div>

        {validacion ? (
          <div style={{ marginTop: "1.1rem" }}>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
                gap: "0.75rem",
                marginBottom: "1rem",
              }}
            >
              <div className="panel" style={{ padding: "0.75rem", backgroundColor: "#f8fafc" }}>
                <div style={{ fontSize: "0.8rem", color: "#64748b" }}>Total filas</div>
                <div style={{ fontSize: "1.35rem", fontWeight: 700 }}>{validacion.resumen.total_filas}</div>
              </div>
              <div className="panel" style={{ padding: "0.75rem", backgroundColor: "#f0fdf4", borderColor: "#bbf7d0" }}>
                <div style={{ fontSize: "0.8rem", color: "#166534" }}>Válidas para importar</div>
                <div style={{ fontSize: "1.35rem", fontWeight: 700, color: "#166534" }}>{validacion.resumen.validas}</div>
              </div>
              <div className="panel" style={{ padding: "0.75rem", backgroundColor: "#fef2f2", borderColor: "#fecaca" }}>
                <div style={{ fontSize: "0.8rem", color: "#991b1b" }}>Con errores</div>
                <div style={{ fontSize: "1.35rem", fontWeight: 700, color: "#991b1b" }}>
                  {validacion.resumen.con_errores}
                </div>
              </div>
              <div className="panel" style={{ padding: "0.75rem", backgroundColor: "#fffbeb", borderColor: "#fde68a" }}>
                <div style={{ fontSize: "0.8rem", color: "#92400e" }}>Duplicados</div>
                <div style={{ fontSize: "1.35rem", fontWeight: 700, color: "#92400e" }}>
                  {validacion.resumen.duplicados}
                </div>
              </div>
            </div>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: "0.5rem",
                marginBottom: "0.6rem",
              }}
            >
              <strong>Detalle por fila ({filasVisibles.length})</strong>
              <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.9rem" }}>
                <input
                  type="checkbox"
                  checked={soloErrores}
                  onChange={(e) => setSoloErrores(e.target.checked)}
                />
                Mostrar solo filas con error o duplicadas
              </label>
            </div>

            <div className="table-wrap" style={{ maxHeight: "360px", overflowY: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th>Fila</th>
                    <th>Estado</th>
                    {columnasPreview.map((col) => (
                      <th key={col}>{col}</th>
                    ))}
                    <th>Observaciones</th>
                  </tr>
                </thead>
                <tbody>
                  {filasVisibles.length === 0 ? (
                    <tr>
                      <td colSpan={columnasPreview.length + 3} style={{ textAlign: "center" }}>
                        No hay filas para mostrar con el filtro actual.
                      </td>
                    </tr>
                  ) : (
                    filasVisibles.map((fila) => {
                      const isError = fila.estado === "error"
                      const isDup = fila.estado === "duplicado"
                      const rowBg = isError ? "#fef2f2" : isDup ? "#fffbeb" : undefined
                      const badgeBg = isError ? "#fee2e2" : isDup ? "#fef3c7" : "#dcfce7"
                      const badgeColor = isError ? "#991b1b" : isDup ? "#92400e" : "#166534"
                      const badgeText = isError
                        ? "Error"
                        : isDup
                          ? modoDuplicados === "actualizar"
                            ? "Actualizará"
                            : "Duplicado (omitir)"
                          : "Válida"

                      return (
                        <tr key={fila.fila} style={{ backgroundColor: rowBg }}>
                          <td style={{ fontWeight: 700 }}>#{fila.fila}</td>
                          <td>
                            <span
                              style={{
                                display: "inline-block",
                                padding: "0.15rem 0.5rem",
                                borderRadius: "999px",
                                fontSize: "0.78rem",
                                fontWeight: 700,
                                backgroundColor: badgeBg,
                                color: badgeColor,
                              }}
                            >
                              {badgeText}
                            </span>
                          </td>
                          {columnasPreview.map((col) => (
                            <td key={col}>{fila.datos[col] || "—"}</td>
                          ))}
                          <td style={{ color: isError ? "#991b1b" : "#475569", fontSize: "0.85rem" }}>
                            {fila.errores.length > 0
                              ? fila.errores.join(" ")
                              : isDup
                                ? "Registro ya existe en la base de datos."
                                : "Lista para importar."}
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </section>

      {/* PASO 3: Confirmar importación e Historial */}
      <section className="panel" style={{ marginBottom: "1rem" }}>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.75rem",
          }}
        >
          <div>
            <h2 style={{ margin: 0 }}>Paso 3 · Confirmar importación</h2>
            <p className="muted" style={{ margin: "0.25rem 0 0" }}>
              Solo se procesarán las filas válidas. Las filas con errores serán ignoradas de forma segura dentro de una transacción atómica.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!validacion || validacion.resumen.validas === 0 || executing}
            onClick={() => void handleEjecutar()}
          >
            {executing
              ? "Importando..."
              : `Confirmar e importar (${validacion ? validacion.resumen.validas : 0} filas)`}
          </button>
        </div>

        {resultadoEjecucion ? (
          <div
            style={{
              marginTop: "0.9rem",
              padding: "0.85rem",
              borderRadius: "8px",
              backgroundColor: "#f8fafc",
              border: "1px solid #cbd5e1",
              display: "flex",
              flexWrap: "wrap",
              gap: "1rem",
            }}
          >
            <span>
              <strong>Insertados:</strong> {resultadoEjecucion.resumen.insertados}
            </span>
            <span>
              <strong>Actualizados:</strong> {resultadoEjecucion.resumen.actualizados}
            </span>
            <span>
              <strong>Omitidos:</strong> {resultadoEjecucion.resumen.omitidos}
            </span>
            <span>
              <strong>Errores ignorados:</strong> {resultadoEjecucion.resumen.errores}
            </span>
          </div>
        ) : null}
      </section>

      {/* Historial de importaciones */}
      <section className="panel">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "0.75rem",
          }}
        >
          <h2 style={{ margin: 0 }}>Historial de Cargas Masivas</h2>
          <button
            type="button"
            className="btn"
            disabled={loadingHistorial}
            onClick={() => void cargarHistorial()}
          >
            {loadingHistorial ? "Actualizando..." : "Actualizar"}
          </button>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Fecha</th>
                <th>Usuario</th>
                <th>Tipo</th>
                <th>Archivo</th>
                <th>Insertados</th>
                <th>Actualizados</th>
                <th>Omitidos</th>
                <th>Errores</th>
              </tr>
            </thead>
            <tbody>
              {historial.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: "center" }}>
                    Aún no se han registrado cargas masivas.
                  </td>
                </tr>
              ) : (
                historial.map((h) => (
                  <tr key={h.id}>
                    <td>{formatFecha(h.fecha)}</td>
                    <td>{h.usuario_nombre}</td>
                    <td>{h.tipo_label}</td>
                    <td>{h.archivo}</td>
                    <td>{h.insertados}</td>
                    <td>{h.actualizados}</td>
                    <td>{h.omitidos}</td>
                    <td>{h.errores}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
