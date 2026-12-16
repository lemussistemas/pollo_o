import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import { ApiError, api } from "../api.ts"
import { Modal } from "./Modal.tsx"

type Cuenta = {
  id: number
  codigo: string
  nombre: string
  tipo: string
  tipo_label: string
  naturaleza: string
  naturaleza_label: string
  es_movimiento: boolean
  padre_id: number | null
  padre_codigo: string
  nivel: number
  activo: boolean
  notas: string
}

type Regla = {
  id: number
  clave: string
  nombre: string
  categoria: string
  descripcion: string
  cuenta_debe_id: number | null
  cuenta_debe_label: string
  cuenta_haber_id: number | null
  cuenta_haber_label: string
  activo: boolean
}

const CATEGORIAS: Record<string, string> = {
  "": "Todas",
  ventas: "Ventas",
  notas: "Notas y Anulaciones",
  compras: "Compras",
  cxc: "Cobros CxC",
  cxp: "Pagos CxP",
  inventario: "Mermas y Ajustes",
}

export function CatalogoReglasPanel({ mode }: { mode: "catalogo" | "reglas" }) {
  const [cuentas, setCuentas] = useState<Cuenta[]>([])
  const [tipos, setTipos] = useState<{ code: string; label: string }[]>([])
  const [naturalezas, setNaturalezas] = useState<{ code: string; label: string }[]>([])
  const [reglas, setReglas] = useState<Regla[]>([])
  const [cuentasMov, setCuentasMov] = useState<Cuenta[]>([])
  const [puedeEditar, setPuedeEditar] = useState(false)

  const [filtroTipo, setFiltroTipo] = useState("")
  const [filtroCat, setFiltroCat] = useState("")
  const [busqueda, setBusqueda] = useState("")

  const [modalOpen, setModalOpen] = useState(false)
  const [codigo, setCodigo] = useState("")
  const [nombre, setNombre] = useState("")
  const [tipo, setTipo] = useState("activo")
  const [naturaleza, setNaturaleza] = useState("deudora")
  const [esMovimiento, setEsMovimiento] = useState(true)
  const [padreId, setPadreId] = useState("")
  const [notas, setNotas] = useState("")

  const [drafts, setDrafts] = useState<Record<number, { debe: string; haber: string; activo: boolean }>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [aviso, setAviso] = useState("")

  const cargar = useCallback(async () => {
    setError("")
    try {
      if (mode === "catalogo") {
        const res = await api<{
          cuentas: Cuenta[]
          tipos: { code: string; label: string }[]
          naturalezas: { code: string; label: string }[]
          puede_editar: boolean
        }>("/api/contabilidad/catalogo/")
        setCuentas(res.cuentas)
        setTipos(res.tipos)
        setNaturalezas(res.naturalezas)
        setPuedeEditar(res.puede_editar)
      } else {
        const res = await api<{
          reglas: Regla[]
          cuentas_movimiento: Cuenta[]
          puede_editar: boolean
        }>("/api/contabilidad/reglas/")
        setReglas(res.reglas)
        setCuentasMov(res.cuentas_movimiento)
        setPuedeEditar(res.puede_editar)
        const nextDrafts: Record<number, { debe: string; haber: string; activo: boolean }> = {}
        for (const r of res.reglas) {
          nextDrafts[r.id] = {
            debe: r.cuenta_debe_id ? String(r.cuenta_debe_id) : "",
            haber: r.cuenta_haber_id ? String(r.cuenta_haber_id) : "",
            activo: r.activo,
          }
        }
        setDrafts(nextDrafts)
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cargar la configuración contable.")
    }
  }, [mode])

  useEffect(() => {
    void cargar()
  }, [cargar])

  async function crearCuenta(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError("")
    setAviso("")
    try {
      await api("/api/contabilidad/catalogo/", {
        method: "POST",
        body: JSON.stringify({
          codigo: codigo.trim(),
          nombre: nombre.trim(),
          tipo,
          naturaleza,
          es_movimiento: esMovimiento,
          padre_id: padreId ? Number(padreId) : null,
          notas: notas.trim(),
        }),
      })
      setModalOpen(false)
      setCodigo("")
      setNombre("")
      setNotas("")
      setAviso("Cuenta contable agregada correctamente.")
      await cargar()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo crear la cuenta.")
    } finally {
      setBusy(false)
    }
  }

  async function toggleCuentaActiva(c: Cuenta) {
    setBusy(true)
    setError("")
    try {
      await api(`/api/contabilidad/catalogo/${c.id}/`, {
        method: "PATCH",
        body: JSON.stringify({ activo: !c.activo }),
      })
      await cargar()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo actualizar la cuenta.")
    } finally {
      setBusy(false)
    }
  }

  async function guardarRegla(reglaId: number) {
    const draft = drafts[reglaId]
    if (!draft) return
    setBusy(true)
    setError("")
    setAviso("")
    try {
      await api(`/api/contabilidad/reglas/${reglaId}/`, {
        method: "PATCH",
        body: JSON.stringify({
          cuenta_debe_id: draft.debe ? Number(draft.debe) : null,
          cuenta_haber_id: draft.haber ? Number(draft.haber) : null,
          activo: draft.activo,
        }),
      })
      setAviso("Regla de contabilización guardada.")
      await cargar()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar la regla.")
    } finally {
      setBusy(false)
    }
  }

  const cuentasAgrupacion = cuentas.filter((c) => !c.es_movimiento && c.activo)
  const cuentasFiltradas = cuentas.filter((c) => {
    if (filtroTipo && c.tipo !== filtroTipo) return false
    if (busqueda.trim()) {
      const q = busqueda.trim().toLowerCase()
      return c.codigo.toLowerCase().includes(q) || c.nombre.toLowerCase().includes(q)
    }
    return true
  })

  const reglasFiltradas = reglas.filter((r) => {
    if (filtroCat && r.categoria !== filtroCat) return false
    if (busqueda.trim()) {
      const q = busqueda.trim().toLowerCase()
      return r.nombre.toLowerCase().includes(q) || r.clave.toLowerCase().includes(q)
    }
    return true
  })

  return (
    <div className="stack">
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {aviso ? <p className="notice">{aviso}</p> : null}

      {mode === "catalogo" ? (
        <>
          <div className="filters">
            <label>
              Buscar cuenta
              <input
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Código o nombre..."
              />
            </label>
            <label>
              Tipo
              <select value={filtroTipo} onChange={(e) => setFiltroTipo(e.target.value)}>
                <option value="">Todos</option>
                {tipos.map((t) => (
                  <option key={t.code} value={t.code}>
                    {t.label}
                  </option>
                ))}
              </select>
            </label>
            {puedeEditar ? (
              <div style={{ display: "flex", alignItems: "flex-end" }}>
                <button type="button" onClick={() => setModalOpen(true)}>
                  + Nueva Cuenta
                </button>
              </div>
            ) : null}
          </div>

          <div className="table-wrap">
            <table>
              <caption>Catálogo Contable Jerárquico (Honduras) — Solo cuentas de movimiento reciben asientos</caption>
              <thead>
                <tr>
                  <th>Código</th>
                  <th>Cuenta</th>
                  <th>Tipo</th>
                  <th>Naturaleza</th>
                  <th>Clase</th>
                  <th>Estado</th>
                  {puedeEditar ? <th>Acción</th> : null}
                </tr>
              </thead>
              <tbody>
                {cuentasFiltradas.map((c) => (
                  <tr key={c.id} style={!c.es_movimiento ? { backgroundColor: "#f8fafc", fontWeight: 600 } : undefined}>
                    <td>{c.codigo}</td>
                    <td style={{ paddingLeft: `${Math.max(0, c.nivel - 1) * 1.1 + 0.5}rem` }}>{c.nombre}</td>
                    <td>{c.tipo_label}</td>
                    <td>{c.naturaleza_label}</td>
                    <td>{c.es_movimiento ? "Movimiento" : "Agrupación"}</td>
                    <td>
                      <span className={`pill ${c.activo ? "ok" : "bad"}`}>{c.activo ? "Activa" : "Inactiva"}</span>
                    </td>
                    {puedeEditar ? (
                      <td>
                        <button
                          type="button"
                          className="ghost"
                          disabled={busy}
                          onClick={() => void toggleCuentaActiva(c)}
                        >
                          {c.activo ? "Desactivar" : "Activar"}
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Nueva Cuenta Contable" maxWidthClass="max-w-lg">
            <form onSubmit={(e) => void crearCuenta(e)} className="stack">
              <label>
                Código contable
                <input value={codigo} onChange={(e) => setCodigo(e.target.value)} placeholder="Ej. 1102.07" required />
              </label>
              <label>
                Nombre de la cuenta
                <input value={nombre} onChange={(e) => setNombre(e.target.value)} placeholder="Ej. Banco Ficohsa" required />
              </label>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 200px), 1fr))", gap: "0.75rem" }}>
                <label>
                  Tipo
                  <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
                    {tipos.map((t) => (
                      <option key={t.code} value={t.code}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Naturaleza
                  <select value={naturaleza} onChange={(e) => setNaturaleza(e.target.value)}>
                    {naturalezas.map((n) => (
                      <option key={n.code} value={n.code}>
                        {n.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                Cuenta padre (agrupación)
                <select value={padreId} onChange={(e) => setPadreId(e.target.value)}>
                  <option value="">(Nivel raíz)</option>
                  {cuentasAgrupacion.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.codigo} · {c.nombre}
                    </option>
                  ))}
                </select>
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                <input type="checkbox" checked={esMovimiento} onChange={(e) => setEsMovimiento(e.target.checked)} />
                Es cuenta de movimiento (recibe asientos)
              </label>
              <label>
                Notas
                <input value={notas} onChange={(e) => setNotas(e.target.value)} placeholder="Opcional" />
              </label>
              <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.5rem" }}>
                <button type="button" className="ghost" onClick={() => setModalOpen(false)}>
                  Cancelar
                </button>
                <button type="submit" disabled={busy}>
                  {busy ? "Guardando..." : "Guardar cuenta"}
                </button>
              </div>
            </form>
          </Modal>
        </>
      ) : (
        <>
          <div className="filters">
            <label>
              Buscar evento
              <input value={busqueda} onChange={(e) => setBusqueda(e.target.value)} placeholder="Evento o clave..." />
            </label>
            <label>
              Categoría
              <select value={filtroCat} onChange={(e) => setFiltroCat(e.target.value)}>
                {Object.entries(CATEGORIAS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="table-wrap">
            <table>
              <caption>Reglas de Contabilización Automática — Vinculación de Eventos Operativos</caption>
              <thead>
                <tr>
                  <th>Categoría</th>
                  <th>Evento</th>
                  <th>Cuenta Debe</th>
                  <th>Cuenta Haber</th>
                  <th>Activa</th>
                  {puedeEditar ? <th>Guardar</th> : null}
                </tr>
              </thead>
              <tbody>
                {reglasFiltradas.map((r) => {
                  const d = drafts[r.id] || {
                    debe: r.cuenta_debe_id ? String(r.cuenta_debe_id) : "",
                    haber: r.cuenta_haber_id ? String(r.cuenta_haber_id) : "",
                    activo: r.activo,
                  }
                  return (
                    <tr key={r.id}>
                      <td>{CATEGORIAS[r.categoria] || r.categoria}</td>
                      <td>
                        <strong>{r.nombre}</strong>
                        <div className="muted" style={{ fontSize: "0.78rem" }}>
                          {r.descripcion || r.clave}
                        </div>
                      </td>
                      <td>
                        <select
                          disabled={!puedeEditar}
                          value={d.debe}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [r.id]: { ...d, debe: e.target.value } }))
                          }
                        >
                          <option value="">-- Sin asignar --</option>
                          {cuentasMov.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.codigo} · {c.nombre}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <select
                          disabled={!puedeEditar}
                          value={d.haber}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [r.id]: { ...d, haber: e.target.value } }))
                          }
                        >
                          <option value="">-- Sin asignar --</option>
                          {cuentasMov.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.codigo} · {c.nombre}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <input
                          type="checkbox"
                          disabled={!puedeEditar}
                          checked={d.activo}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [r.id]: { ...d, activo: e.target.checked } }))
                          }
                        />
                      </td>
                      {puedeEditar ? (
                        <td>
                          <button type="button" disabled={busy} onClick={() => void guardarRegla(r.id)}>
                            Guardar
                          </button>
                        </td>
                      ) : null}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
