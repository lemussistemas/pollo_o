import { useCallback, useEffect, useState } from "react"

import { ApiError, api } from "../api.ts"
import { SmartNumberInput } from "./SmartNumberInput.tsx"

type UbicacionOption = {
  id: number
  codigo: string
  nombre: string
  tipo: string
}

type ConteoLinea = {
  id: number
  producto_id: number
  producto_codigo: string
  producto_nombre: string
  unidad: string
  lote: string
  fecha_vencimiento: string | null
  existencia_sistema: string | null
  existencia_fisica: string | null
  diferencia: string | null
  costo_unitario: string | null
  valor_diferencia: string | null
  nota: string
}

type ConteoItem = {
  id: number
  codigo: string
  ubicacion_id: number
  ubicacion_nombre: string
  fecha: string
  estado: "borrador" | "en_conteo" | "conciliado" | "anulado"
  estado_label: string
  modo_ciego: boolean
  ciego_activo: boolean
  conteo_cerrado: boolean
  nota: string
  comentario_aprobacion: string
  creado_por_nombre: string
  cerrado_conteo_por_nombre: string
  aprobado_por_nombre: string
  total_sobrante_valor: string | null
  total_faltante_valor: string | null
  lineas_total: number
  lineas_contadas: number
  lineas: ConteoLinea[]
}

function money(val: string | number | null) {
  if (val === null || val === undefined) return "—"
  return Number(val || 0).toLocaleString("es-HN", { style: "currency", currency: "HNL" })
}

export function ConteoFisicoPanel({
  ubicaciones,
  onConciliado,
}: {
  ubicaciones: UbicacionOption[]
  onConciliado?: () => void
}) {
  const [conteos, setConteos] = useState<ConteoItem[]>([])
  const [puedeAprobar, setPuedeAprobar] = useState(false)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [ubicacionId, setUbicacionId] = useState<string>("")
  const [modoCiego, setModoCiego] = useState(true)
  const [notaNuevo, setNotaNuevo] = useState("")
  const [capturas, setCapturas] = useState<Record<number, string>>({})
  const [notasLinea, setNotasLinea] = useState<Record<number, string>>({})
  const [comentarioAprob, setComentarioAprob] = useState("")
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  const cargar = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api<{ puede_aprobar: boolean; conteos: ConteoItem[] }>("/api/bodega/conteos-fisicos/")
      setPuedeAprobar(Boolean(res.puede_aprobar))
      const lista = res.conteos || []
      setConteos(lista)
      if (lista.length > 0 && !selectedId) {
        setSelectedId(lista[0].id)
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar los conteos físicos.")
    } finally {
      setLoading(false)
    }
  }, [selectedId])

  useEffect(() => {
    void cargar()
  }, [cargar])

  useEffect(() => {
    if (!ubicacionId && ubicaciones.length > 0) {
      setUbicacionId(String(ubicaciones[0].id))
    }
  }, [ubicaciones, ubicacionId])

  const selected = conteos.find((c) => c.id === selectedId) ?? null

  useEffect(() => {
    if (!selected) return
    const cap: Record<number, string> = {}
    const nts: Record<number, string> = {}
    for (const l of selected.lineas) {
      cap[l.id] = l.existencia_fisica !== null ? String(Number(l.existencia_fisica)) : ""
      nts[l.id] = l.nota || ""
    }
    setCapturas(cap)
    setNotasLinea(nts)
    setComentarioAprob("")
  }, [selected?.id, selected?.estado, selected?.conteo_cerrado])

  async function onCrearConteo(e: React.FormEvent) {
    e.preventDefault()
    if (!ubicacionId) {
      setError("Selecciona una ubicación/bodega para iniciar el conteo.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ conteo: ConteoItem }>("/api/bodega/conteos-fisicos/", {
        method: "POST",
        body: JSON.stringify({
          ubicacion_id: Number(ubicacionId),
          modo_ciego: modoCiego,
          iniciar_inmediato: true,
          nota: notaNuevo.trim(),
        }),
      })
      setNotaNuevo("")
      setSuccess(`Conteo ${res.conteo.codigo} creado en ${res.conteo.ubicacion_nombre}.`)
      setSelectedId(res.conteo.id)
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error creando el conteo físico.")
    } finally {
      setSaving(false)
    }
  }

  async function onGuardarCapturas() {
    if (!selected) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const lineas = selected.lineas
        .filter((l) => (capturas[l.id] ?? "").trim() !== "")
        .map((l) => ({
          linea_id: l.id,
          existencia_fisica: capturas[l.id],
          nota: notasLinea[l.id] || "",
        }))
      if (lineas.length === 0) {
        setError("Ingresa al menos una cantidad física para guardar.")
        setSaving(false)
        return
      }
      const res = await api<{ conteo: ConteoItem }>(
        `/api/bodega/conteos-fisicos/${selected.id}/registrar-conteo/`,
        {
          method: "POST",
          body: JSON.stringify({ lineas }),
        },
      )
      setSuccess(`Conteo ${res.conteo.codigo} guardado (${res.conteo.lineas_contadas}/${res.conteo.lineas_total} líneas).`)
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Error al guardar el conteo.")
    } finally {
      setSaving(false)
    }
  }

  async function onCerrarConteo() {
    if (!selected) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const lineas = selected.lineas
        .filter((l) => (capturas[l.id] ?? "").trim() !== "")
        .map((l) => ({
          linea_id: l.id,
          existencia_fisica: capturas[l.id],
          nota: notasLinea[l.id] || "",
        }))
      if (lineas.length > 0) {
        await api(`/api/bodega/conteos-fisicos/${selected.id}/registrar-conteo/`, {
          method: "POST",
          body: JSON.stringify({ lineas }),
        })
      }
      const res = await api<{ conteo: ConteoItem }>(
        `/api/bodega/conteos-fisicos/${selected.id}/cerrar-conteo/`,
        { method: "POST", body: JSON.stringify({}) },
      )
      setSuccess(`Conteo ${res.conteo.codigo} cerrado. Diferencias reveladas para aprobación de Gerencia.`)
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cerrar el conteo.")
    } finally {
      setSaving(false)
    }
  }

  async function onConciliar() {
    if (!selected) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await api<{ conteo: ConteoItem }>(
        `/api/bodega/conteos-fisicos/${selected.id}/conciliar/`,
        {
          method: "POST",
          body: JSON.stringify({ comentario: comentarioAprob.trim() }),
        },
      )
      setSuccess(`Conteo ${res.conteo.codigo} conciliado: inventario, Kárdex y partida contable actualizados.`)
      await cargar()
      if (onConciliado) onConciliado()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo conciliar el conteo.")
    } finally {
      setSaving(false)
    }
  }

  async function onAnular() {
    if (!selected) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await api(`/api/bodega/conteos-fisicos/${selected.id}/anular/`, { method: "POST", body: JSON.stringify({}) })
      setSuccess(`Conteo ${selected.codigo} anulado.`)
      await cargar()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo anular el conteo.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="stack">
      {error ? <p className="alert-error">{error}</p> : null}
      {success ? <p className="alert-ok">{success}</p> : null}

      <section className="panel">
        <div className="panel-head">
          <div>
            <p className="eyebrow">Módulo 04 · Hoja de conteo ciego multi-ubicación</p>
            <h2>Nuevo Conteo Físico</h2>
          </div>
        </div>
        <form className="filter-grid" onSubmit={onCrearConteo} noValidate>
          <label>
            Ubicación / Bodega
            <select value={ubicacionId} onChange={(e) => setUbicacionId(e.target.value)} required>
              {ubicaciones.map((u) => (
                <option key={u.id} value={String(u.id)}>
                  {u.nombre}
                </option>
              ))}
            </select>
          </label>
          <label>
            Modalidad
            <select value={modoCiego ? "ciego" : "abierto"} onChange={(e) => setModoCiego(e.target.value === "ciego")}>
              <option value="ciego">Conteo Ciego (oculta existencia sistema)</option>
              <option value="abierto">Conteo Abierto (muestra sistema)</option>
            </select>
          </label>
          <label>
            Nota / Referencia
            <input
              value={notaNuevo}
              onChange={(e) => setNotaNuevo(e.target.value)}
              placeholder="Ej. Conteo semanal Cuarto Frío..."
            />
          </label>
          <div style={{ display: "flex", alignItems: "flex-end" }}>
            <button type="submit" className="button button-primary" disabled={saving}>
              {saving ? "Creando..." : "+ Iniciar Conteo"}
            </button>
          </div>
        </form>
      </section>

      <div className="split-grid" style={{ display: "grid", gridTemplateColumns: "minmax(260px, 1fr) minmax(320px, 2.2fr)", gap: "1rem" }}>
        <section className="panel">
          <div className="panel-head">
            <h3>Hojas recientes ({conteos.length})</h3>
            <button type="button" className="button button-quiet" onClick={() => void cargar()} disabled={loading}>
              Actualizar
            </button>
          </div>
          <div className="stack">
            {conteos.length === 0 ? <p className="muted">No hay conteos físicos registrados.</p> : null}
            {conteos.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => setSelectedId(c.id)}
                className={selected?.id === c.id ? "card-select active" : "card-select"}
                style={{
                  textAlign: "left",
                  padding: "0.75rem",
                  borderRadius: 10,
                  border: selected?.id === c.id ? "2px solid #0f766e" : "1px solid #e2e8f0",
                  background: selected?.id === c.id ? "#f0fdfa" : "#fff",
                  cursor: "pointer",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                  <strong className="code-mono">{c.codigo}</strong>
                  <span
                    className={
                      c.estado === "conciliado"
                        ? "badge-pill badge-ok"
                        : c.estado === "anulado"
                          ? "badge-pill badge-danger"
                          : "badge-pill badge-warn"
                    }
                  >
                    {c.estado_label}
                  </span>
                </div>
                <div style={{ fontSize: "0.9rem", fontWeight: 600, marginTop: "0.2rem" }}>{c.ubicacion_nombre}</div>
                <div className="muted" style={{ fontSize: "0.8rem" }}>
                  {c.fecha} · {c.lineas_contadas}/{c.lineas_total} contadas {c.ciego_activo ? "· Ciego" : ""}
                </div>
              </button>
            ))}
          </div>
        </section>

        <section className="panel">
          {!selected ? (
            <p className="muted">Selecciona una hoja de conteo para capturar o conciliar.</p>
          ) : (
            <div className="stack">
              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "0.75rem", alignItems: "center" }}>
                <div>
                  <p className="eyebrow">
                    {selected.codigo} · {selected.ubicacion_nombre} · {selected.fecha}
                  </p>
                  <h2 style={{ margin: 0 }}>{selected.estado_label}</h2>
                  <p className="muted" style={{ margin: "0.25rem 0 0" }}>
                    Creado por: {selected.creado_por_nombre || "—"}
                    {selected.aprobado_por_nombre ? ` · Conciliado por: ${selected.aprobado_por_nombre}` : ""}
                  </p>
                </div>
                {selected.ciego_activo ? (
                  <span className="badge-pill badge-info">Modo Ciego Activo (sistema oculto)</span>
                ) : (
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                    <span className="badge-pill badge-ok">Sobrantes: {money(selected.total_sobrante_valor)}</span>
                    <span className="badge-pill badge-danger">Faltantes: {money(selected.total_faltante_valor)}</span>
                  </div>
                )}
              </div>

              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Producto</th>
                      <th>Lote</th>
                      {!selected.ciego_activo ? <th className="num">Sistema</th> : null}
                      <th className="num">Conteo Físico</th>
                      {!selected.ciego_activo ? <th className="num">Diferencia</th> : null}
                      {!selected.ciego_activo ? <th className="num">Valor Dif.</th> : null}
                      <th>Nota</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selected.lineas.map((l) => {
                      const diffNum = Number(l.diferencia || 0)
                      const editable =
                        (selected.estado === "borrador" || selected.estado === "en_conteo") && !selected.conteo_cerrado
                      return (
                        <tr key={l.id}>
                          <td>
                            <strong>{l.producto_nombre}</strong>
                            <div className="muted" style={{ fontSize: "0.78rem" }}>
                              {l.producto_codigo} · {l.unidad}
                            </div>
                          </td>
                          <td className="code-mono">{l.lote || "—"}</td>
                          {!selected.ciego_activo ? <td className="num">{l.existencia_sistema ?? "—"}</td> : null}
                          <td className="num" style={{ minWidth: 110 }}>
                            {editable ? (
                              <SmartNumberInput
                                decimals={3}
                                min={0}
                                value={capturas[l.id] ?? ""}
                                onChange={(val) => setCapturas((prev) => ({ ...prev, [l.id]: val }))}
                                placeholder="0.000"
                                style={{ width: "100%", textAlign: "right" }}
                              />
                            ) : (
                              <strong>{l.existencia_fisica ?? "—"}</strong>
                            )}
                          </td>
                          {!selected.ciego_activo ? (
                            <td className="num">
                              <span
                                className={
                                  diffNum > 0
                                    ? "badge-pill badge-ok"
                                    : diffNum < 0
                                      ? "badge-pill badge-danger"
                                      : "muted"
                                }
                              >
                                {diffNum > 0 ? `+${l.diferencia}` : l.diferencia}
                              </span>
                            </td>
                          ) : null}
                          {!selected.ciego_activo ? (
                            <td className="num">{money(l.valor_diferencia)}</td>
                          ) : null}
                          <td>
                            {editable ? (
                              <input
                                value={notasLinea[l.id] ?? ""}
                                onChange={(e) => setNotasLinea((prev) => ({ ...prev, [l.id]: e.target.value }))}
                                placeholder="Obs..."
                              />
                            ) : (
                              l.nota || "—"
                            )}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {(selected.estado === "borrador" || selected.estado === "en_conteo") && !selected.conteo_cerrado ? (
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                  <button type="button" className="button button-quiet" onClick={onGuardarCapturas} disabled={saving}>
                    Guardar avance
                  </button>
                  <button type="button" className="button button-primary" onClick={onCerrarConteo} disabled={saving}>
                    Cerrar conteo y revelar diferencias
                  </button>
                  <button type="button" className="button button-danger" onClick={onAnular} disabled={saving}>
                    Anular hoja
                  </button>
                </div>
              ) : null}

              {selected.estado === "en_conteo" && selected.conteo_cerrado ? (
                <div className="stack" style={{ borderTop: "1px solid #e2e8f0", paddingTop: "0.75rem" }}>
                  <label>
                    Comentario de aprobación / conciliación (Gerencia)
                    <input
                      value={comentarioAprob}
                      onChange={(e) => setComentarioAprob(e.target.value)}
                      placeholder="Observación de Gerencia al conciliar inventario..."
                    />
                  </label>
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                    {puedeAprobar ? (
                      <button type="button" className="button button-primary" onClick={onConciliar} disabled={saving}>
                        Aprobar y Conciliar Inventario
                      </button>
                    ) : (
                      <span className="badge-pill badge-warn">
                        Esperando aprobación y conciliación de Gerencia (segregación de funciones).
                      </span>
                    )}
                    <button type="button" className="button button-danger" onClick={onAnular} disabled={saving}>
                      Anular hoja
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
