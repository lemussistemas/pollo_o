import { useEffect, useState } from "react"
import type { FormEvent } from "react"
import { Navigate } from "react-router-dom"

import { ApiError, api } from "../api.ts"
import { useAuth } from "../auth/useAuth.ts"
import { Modal } from "../components/Modal.tsx"
import type {
  AccessLevel,
  MatrizUbicacionesResponse,
  PermisoUbicacionItem,
  Role,
  User,
} from "../types.ts"

const ACCESS_OPTIONS: { value: AccessLevel; label: string }[] = [
  { value: "none", label: "Sin acceso" },
  { value: "view", label: "Consulta" },
  { value: "own", label: "Solo lo propio" },
  { value: "operate", label: "Operar" },
  { value: "full", label: "Completo" },
]

type Draft = {
  id: number | null
  username: string
  password: string
  confirm: string
  first_name: string
  last_name: string
  email: string
  phone: string
  role_id: string
  vehiculo_asignado: string
  is_active: boolean
}

const EMPTY: Draft = {
  id: null,
  username: "",
  password: "",
  confirm: "",
  first_name: "",
  last_name: "",
  email: "",
  phone: "",
  role_id: "",
  vehiculo_asignado: "",
  is_active: true,
}

function draftFrom(user: User): Draft {
  return {
    id: user.id,
    username: user.username,
    password: "",
    confirm: "",
    first_name: user.first_name,
    last_name: user.last_name,
    email: user.email,
    phone: user.phone,
    role_id: user.role ? String(user.role.id) : "",
    vehiculo_asignado: (user as { vehiculo_asignado?: number | null }).vehiculo_asignado
      ? String((user as { vehiculo_asignado?: number | null }).vehiculo_asignado)
      : "",
    is_active: user.is_active,
  }
}

export function UsersPage() {
  const { user: actor, can, refreshUser } = useAuth()
  const isAdmin = Boolean(actor?.is_admin || actor?.role?.code === "admin")
  const canManage = can("usuarios.gestionar", "operate")
  const allowed = can("usuarios.ver") || canManage
  const [users, setUsers] = useState<User[]>([])
  const [roles, setRoles] = useState<Role[]>([])
  const [flota, setFlota] = useState<{ id: number; nombre: string; placa?: string }[]>([])
  const [draft, setDraft] = useState<Draft>(EMPTY)
  const [showForm, setShowForm] = useState(false)
  const [permTarget, setPermTarget] = useState<User | null>(null)
  const [permDraft, setPermDraft] = useState<Record<string, AccessLevel>>({})
  const [query, setQuery] = useState("")
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [pending, setPending] = useState(false)
  const [activeTab, setActiveTab] = useState<"usuarios" | "ubicaciones">("usuarios")
  const [matriz, setMatriz] = useState<MatrizUbicacionesResponse | null>(null)
  const [locDrafts, setLocDrafts] = useState<Record<number, PermisoUbicacionItem[]>>({})
  const [resetLinkModal, setResetLinkModal] = useState<{
    username: string
    reset_url: string
    token: string
    expira_en: string
  } | null>(null)

  async function loadMatriz() {
    if (!isAdmin && actor?.role?.code !== "gerencia") return
    try {
      const res = await api<MatrizUbicacionesResponse>("/api/usuarios/permisos-ubicacion/matriz/")
      setMatriz(res)
      const drafts: Record<number, PermisoUbicacionItem[]> = {}
      for (const u of res.usuarios) {
        drafts[u.id] = (u.permisos_ubicacion ?? []).map((p) => ({
          ubicacion_id: p.ubicacion_id,
          punto_venta_id: p.punto_venta_id,
          puede_ver: p.puede_ver,
          puede_operar: p.puede_operar,
        }))
      }
      setLocDrafts(drafts)
    } catch {
      // Silencioso si no tiene acceso
    }
  }

  async function load() {
    const [nextUsers, nextRoles] = await Promise.all([
      api<User[]>("/api/usuarios/"),
      api<Role[]>("/api/roles/"),
    ])
    setUsers(nextUsers)
    setRoles(nextRoles)
  }

  useEffect(() => {
    if (!allowed) return
    let cancel = false
    Promise.all([
      api<User[]>("/api/usuarios/"),
      api<Role[]>("/api/roles/"),
      api<{ flota?: { id: number; nombre: string; placa?: string }[] }>("/api/distribucion/chequeos/").catch(() => ({
        flota: [],
      })),
    ])
      .then(([nextUsers, nextRoles, chequeos]) => {
        if (cancel) return
        setUsers(nextUsers)
        setRoles(nextRoles)
        setFlota(chequeos.flota ?? [])
      })
      .catch((cause: unknown) => {
        if (cancel) return
        setError(cause instanceof ApiError ? cause.message : "No se pudieron cargar los usuarios.")
      })
    return () => {
      cancel = true
    }
  }, [allowed])

  function update<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }))
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setNotice("")
    if (draft.password !== draft.confirm) {
      setError("La confirmación de la contraseña no coincide.")
      return
    }
    if (!draft.id && draft.password.length < 8) {
      setError("La contraseña necesita al menos 8 caracteres.")
      return
    }
    setPending(true)
    const payload: Record<string, unknown> = {
      first_name: draft.first_name,
      last_name: draft.last_name,
      email: draft.email,
      phone: draft.phone,
      role_id: Number(draft.role_id),
      vehiculo_asignado: draft.vehiculo_asignado ? Number(draft.vehiculo_asignado) : null,
      is_active: draft.is_active,
    }
    if (draft.password) payload.password = draft.password
    try {
      if (draft.id) {
        const updated = await api<User>(`/api/usuarios/${draft.id}/`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        })
        if (updated.id === actor?.id) await refreshUser()
        setNotice(`Se actualizó a ${updated.full_name}.`)
        setDraft(draftFrom(updated))
      } else {
        const created = await api<User>("/api/usuarios/", {
          method: "POST",
          body: JSON.stringify({ ...payload, username: draft.username }),
        })
        setNotice(`Se creó el usuario ${created.username}.`)
        setDraft(EMPTY)
      }
      await load()
      setShowForm(false)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar el usuario.")
    } finally {
      setPending(false)
    }
  }

  function openPermsModal(target: User) {
    setError("")
    setNotice("")
    const map: Record<string, AccessLevel> = {}
    for (const p of target.permissions) {
      map[p.code] = p.level
    }
    setPermDraft(map)
    setPermTarget(target)
  }

  async function onSavePerms(e: FormEvent) {
    e.preventDefault()
    if (!permTarget) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      const updated = await api<User>(`/api/usuarios/${permTarget.id}/permisos/`, {
        method: "PUT",
        body: JSON.stringify({ permissions: permDraft }),
      })
      if (updated.id === actor?.id) await refreshUser()
      setNotice(`Permisos actualizados para ${updated.full_name}.`)
      setPermTarget(null)
      await load()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron guardar los permisos del usuario.")
    } finally {
      setPending(false)
    }
  }

  async function onResetPerms() {
    if (!permTarget) return
    setPending(true)
    setError("")
    setNotice("")
    try {
      const updated = await api<User>(`/api/usuarios/${permTarget.id}/permisos/`, {
        method: "PUT",
        body: JSON.stringify({ reset_to_role: true }),
      })
      if (updated.id === actor?.id) await refreshUser()
      setNotice(`Permisos de ${updated.full_name} restablecidos a su rol base.`)
      setPermTarget(null)
      await load()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron restablecer los permisos.")
    } finally {
      setPending(false)
    }
  }

  async function onDeleteUser(target: User) {
    if (!window.confirm(`¿Eliminar permanentemente al usuario "${target.username}" (${target.full_name})?`)) {
      return
    }
    setPending(true)
    setError("")
    setNotice("")
    try {
      await api(`/api/usuarios/${target.id}/`, { method: "DELETE" })
      setNotice(`Usuario ${target.username} eliminado correctamente.`)
      await load()
      await loadMatriz()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo eliminar el usuario.")
    } finally {
      setPending(false)
    }
  }

  function getLocState(userId: number, kind: "ubicacion" | "pdv", targetId: number) {
    const items = locDrafts[userId] ?? []
    const found = items.find((i) =>
      kind === "ubicacion" ? i.ubicacion_id === targetId : i.punto_venta_id === targetId,
    )
    return {
      ver: Boolean(found?.puede_ver || found?.puede_operar),
      operar: Boolean(found?.puede_operar),
    }
  }

  function toggleLocPerm(
    userId: number,
    kind: "ubicacion" | "pdv",
    targetId: number,
    field: "ver" | "operar",
    checked: boolean,
  ) {
    setLocDrafts((prev) => {
      const current = [...(prev[userId] ?? [])]
      const idx = current.findIndex((i) =>
        kind === "ubicacion" ? i.ubicacion_id === targetId : i.punto_venta_id === targetId,
      )
      const existing: PermisoUbicacionItem =
        idx >= 0
          ? { ...current[idx] }
          : {
              ubicacion_id: kind === "ubicacion" ? targetId : null,
              punto_venta_id: kind === "pdv" ? targetId : null,
              puede_ver: false,
              puede_operar: false,
            }
      if (field === "operar") {
        existing.puede_operar = checked
        if (checked) existing.puede_ver = true
      } else {
        existing.puede_ver = checked
        if (!checked) existing.puede_operar = false
      }
      const next = current.filter((_, i) => i !== idx)
      if (existing.puede_ver || existing.puede_operar) {
        next.push(existing)
      }
      return { ...prev, [userId]: next }
    })
  }

  async function saveLocationPerms(userId: number, limpiar = false) {
    setPending(true)
    setError("")
    setNotice("")
    try {
      const payload = limpiar ? { limpiar: true } : { permisos: locDrafts[userId] ?? [] }
      const updated = await api<User>(`/api/usuarios/${userId}/permisos-ubicacion/`, {
        method: "PUT",
        body: JSON.stringify(payload),
      })
      if (updated.id === actor?.id) await refreshUser()
      setNotice(
        limpiar
          ? `Se eliminaron las restricciones por ubicación de ${updated.full_name}.`
          : `Permisos por ubicación guardados para ${updated.full_name}.`,
      )
      await load()
      await loadMatriz()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron guardar los permisos por ubicación.")
    } finally {
      setPending(false)
    }
  }

  async function onGenerateResetLink(target: User) {
    setPending(true)
    setError("")
    setNotice("")
    try {
      const res = await api<{
        username: string
        token: string
        reset_url: string
        expira_en: string
        smtp_sent: boolean
      }>(`/api/usuarios/${target.id}/generar-enlace-recuperacion/`, {
        method: "POST",
        body: JSON.stringify({}),
      })
      setResetLinkModal(res)
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo generar el enlace de recuperación.")
    } finally {
      setPending(false)
    }
  }

  if (!allowed) return <Navigate to="/" replace />

  const needle = query.trim().toLowerCase()
  const visible = users.filter((item) => {
    if (!needle) return true
    const haystack = `${item.username} ${item.full_name} ${item.role?.name ?? ""}`.toLowerCase()
    return haystack.includes(needle)
  })
  const selectedRole = roles.find((role) => String(role.id) === draft.role_id)

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Accesos</p>
          <h1>Usuarios</h1>
          <p className="lede">Cada persona tiene un solo rol. El mismo usuario servirá luego en la tablet del vendedor.</p>
        </div>
      </header>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? <p className="ok">{notice}</p> : null}

      {(isAdmin || actor?.role?.code === "gerencia") ? (
        <div className="tabs-bar">
          <button
            type="button"
            className={activeTab === "usuarios" ? "tab-btn active" : "tab-btn"}
            onClick={() => setActiveTab("usuarios")}
          >
            Usuarios y Roles
          </button>
          <button
            type="button"
            className={activeTab === "ubicaciones" ? "tab-btn active" : "tab-btn"}
            onClick={() => {
              setActiveTab("ubicaciones")
              void loadMatriz()
            }}
          >
            Matriz de Permisos por Ubicación
          </button>
        </div>
      ) : null}

      {activeTab === "ubicaciones" ? (
        <section className="card">
          <div className="page-head" style={{ marginBottom: "0.75rem" }}>
            <div>
              <h2>Matriz de Permisos por Ubicación</h2>
              <p className="muted">
                Si un usuario no tiene restricciones asignadas, accede según su rol. Al asignar al menos una ubicación o punto de venta, el servidor restringe estrictamente sus consultas y operaciones a lo marcado.
              </p>
            </div>
            <button type="button" className="button button-quiet" onClick={() => void loadMatriz()}>
              Actualizar matriz
            </button>
          </div>
          {!matriz ? (
            <p className="muted">Cargando matriz de ubicaciones…</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Usuario</th>
                    <th>Rol</th>
                    {matriz.ubicaciones.map((u) => (
                      <th key={`u-${u.id}`}>{u.nombre}</th>
                    ))}
                    {matriz.puntos_venta.map((pv) => (
                      <th key={`pv-${pv.id}`}>PDV: {pv.name}</th>
                    ))}
                    {isAdmin ? <th>Acciones</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {matriz.usuarios.map((u) => {
                    const globalRole = Boolean(u.is_admin || u.role?.code === "admin" || u.role?.code === "gerencia")
                    return (
                      <tr key={u.id}>
                        <td>
                          <strong>{u.full_name}</strong>
                          <div className="cell-sub">{u.username}</div>
                        </td>
                        <td>{u.role?.name ?? "Sin rol"}</td>
                        {matriz.ubicaciones.map((ub) => {
                          const st = getLocState(u.id, "ubicacion", ub.id)
                          return (
                            <td key={`u-${u.id}-${ub.id}`}>
                              {globalRole ? (
                                <span className="pill">Global</span>
                              ) : (
                                <div style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.78rem" }}>
                                  <label style={{ display: "flex", alignItems: "center", gap: "0.25rem" }}>
                                    <input
                                      type="checkbox"
                                      disabled={!isAdmin}
                                      checked={st.ver}
                                      onChange={(e) => toggleLocPerm(u.id, "ubicacion", ub.id, "ver", e.target.checked)}
                                    />
                                    Ver
                                  </label>
                                  <label style={{ display: "flex", alignItems: "center", gap: "0.25rem" }}>
                                    <input
                                      type="checkbox"
                                      disabled={!isAdmin}
                                      checked={st.operar}
                                      onChange={(e) => toggleLocPerm(u.id, "ubicacion", ub.id, "operar", e.target.checked)}
                                    />
                                    Operar
                                  </label>
                                </div>
                              )}
                            </td>
                          )
                        })}
                        {matriz.puntos_venta.map((pv) => {
                          const st = getLocState(u.id, "pdv", pv.id)
                          return (
                            <td key={`pv-${u.id}-${pv.id}`}>
                              {globalRole ? (
                                <span className="pill">Global</span>
                              ) : (
                                <div style={{ display: "flex", flexDirection: "column", gap: "0.2rem", fontSize: "0.78rem" }}>
                                  <label style={{ display: "flex", alignItems: "center", gap: "0.25rem" }}>
                                    <input
                                      type="checkbox"
                                      disabled={!isAdmin}
                                      checked={st.ver}
                                      onChange={(e) => toggleLocPerm(u.id, "pdv", pv.id, "ver", e.target.checked)}
                                    />
                                    Ver
                                  </label>
                                  <label style={{ display: "flex", alignItems: "center", gap: "0.25rem" }}>
                                    <input
                                      type="checkbox"
                                      disabled={!isAdmin}
                                      checked={st.operar}
                                      onChange={(e) => toggleLocPerm(u.id, "pdv", pv.id, "operar", e.target.checked)}
                                    />
                                    Operar
                                  </label>
                                </div>
                              )}
                            </td>
                          )
                        })}
                        {isAdmin ? (
                          <td>
                            {globalRole ? (
                              <span className="muted">Sin restricciones</span>
                            ) : (
                              <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
                                <button
                                  type="button"
                                  className="button"
                                  disabled={pending}
                                  onClick={() => void saveLocationPerms(u.id, false)}
                                >
                                  Guardar
                                </button>
                                <button
                                  type="button"
                                  className="button button-quiet"
                                  disabled={pending}
                                  onClick={() => void saveLocationPerms(u.id, true)}
                                >
                                  Sin restricciones
                                </button>
                              </div>
                            )}
                          </td>
                        ) : null}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
      <div className={canManage ? "users-layout" : "users-layout single"}>
        <section>
          <div className="toolbar">
            <label className="search">
              Buscar
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Nombre, usuario o rol" />
            </label>
            {canManage ? (
              <button
                type="button"
                className="button button-secondary"
                onClick={() => {
                  setDraft(EMPTY)
                  setShowForm(true)
                }}
              >
                Nuevo usuario
              </button>
            ) : (
              <p className="section-note">Puedes consultar la lista. Solo gerencia crea y edita usuarios.</p>
            )}
          </div>
          <div className="table-wrap">
            <table>
              <caption>Personas con acceso</caption>
              <thead>
                <tr>
                  <th>Nombre</th>
                  <th>Usuario</th>
                  <th>Rol</th>
                  <th>Estado</th>
                  {canManage ? <th></th> : null}
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => (
                  <tr key={item.id} className={item.is_active ? undefined : "muted-row"}>
                    <td>
                      {item.full_name}
                      {item.phone ? <span className="cell-sub">{item.phone}</span> : null}
                    </td>
                    <td>{item.username}</td>
                    <td>
                      {item.role?.name ?? "Sin rol"}
                      {item.custom_permissions && Object.keys(item.custom_permissions).length > 0 ? (
                        <span className="badge-pill badge-warn" style={{ marginLeft: "0.4rem" }}>
                          Permisos personalizados
                        </span>
                      ) : null}
                    </td>
                    <td>{item.is_active ? "Activo" : "Inactivo"}</td>
                    {canManage ? (
                      <td>
                        <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={() => {
                              setDraft(draftFrom(item))
                              setShowForm(true)
                            }}
                          >
                            Editar
                          </button>
                          {isAdmin && !item.is_admin ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={() => openPermsModal(item)}
                            >
                              Permisos
                            </button>
                          ) : null}
                          {isAdmin && item.is_active ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              disabled={pending}
                              onClick={() => void onGenerateResetLink(item)}
                            >
                              Recuperación
                            </button>
                          ) : null}
                          {isAdmin && item.id !== actor?.id ? (
                            <button
                              type="button"
                              className="button button-quiet"
                              style={{ color: "#b91c1c" }}
                              disabled={pending}
                              onClick={() => void onDeleteUser(item)}
                            >
                              Eliminar
                            </button>
                          ) : null}
                        </div>
                      </td>
                    ) : null}
                  </tr>
                ))}
                {visible.length === 0 ? (
                  <tr>
                    <td colSpan={canManage ? 5 : 4}>Nadie coincide con esa búsqueda.</td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </section>
        <Modal
          open={showForm && canManage}
          onClose={() => setShowForm(false)}
          title={draft.id ? "Editar usuario" : "Nuevo usuario"}
          maxWidthClass="max-w-xl"
        >
          <form className="user-form" onSubmit={onSubmit}>
            <label>
              Usuario
              <input
                value={draft.username}
                onChange={(event) => update("username", event.target.value)}
                required
                disabled={draft.id !== null}
                autoComplete="off"
              />
            </label>
            <div className="split">
              <label>
                Nombre
                <input
                  value={draft.first_name}
                  onChange={(event) => update("first_name", event.target.value)}
                  required
                />
              </label>
              <label>
                Apellido
                <input
                  value={draft.last_name}
                  onChange={(event) => update("last_name", event.target.value)}
                  required
                />
              </label>
            </div>
            <label>
              Rol
              <select value={draft.role_id} onChange={(event) => update("role_id", event.target.value)} required>
                <option value="">Elige un rol</option>
                {roles.map((role) => (
                  <option key={role.id} value={role.id}>
                    {role.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Camión asignado (Vendedor / Rutero)
              <select
                value={draft.vehiculo_asignado}
                onChange={(event) => update("vehiculo_asignado", event.target.value)}
              >
                <option value="">Sin camión fijo</option>
                {flota.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.nombre}
                    {v.placa ? ` (${v.placa})` : ""}
                  </option>
                ))}
              </select>
            </label>
            {selectedRole ? <p className="section-note">{selectedRole.summary}</p> : null}
            {selectedRole?.code === "vendedor" ? (
              <p className="section-note">Este usuario es el que va a entrar en la tablet con impresora.</p>
            ) : null}
            <label>
              Teléfono
              <input value={draft.phone} onChange={(event) => update("phone", event.target.value)} />
            </label>
            <label>
              Correo
              <input
                type="email"
                value={draft.email}
                onChange={(event) => update("email", event.target.value)}
              />
            </label>
            <label>
              {draft.id ? "Nueva contraseña" : "Contraseña"}
              <input
                type="password"
                autoComplete="new-password"
                value={draft.password}
                onChange={(event) => update("password", event.target.value)}
                required={!draft.id}
                placeholder={draft.id ? "Déjala en blanco para no cambiarla" : ""}
              />
            </label>
            <label>
              Confirmar contraseña
              <input
                type="password"
                autoComplete="new-password"
                value={draft.confirm}
                onChange={(event) => update("confirm", event.target.value)}
                required={!draft.id || draft.password.length > 0}
              />
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={draft.is_active}
                onChange={(event) => update("is_active", event.target.checked)}
              />
              Usuario activo
            </label>
            <p className="section-note">Tiene que quedar al menos una persona activa en gerencia.</p>
            <button className="button" type="submit" disabled={pending}>
              {pending ? "Guardando…" : "Guardar"}
            </button>
          </form>
        </Modal>

        <Modal
          open={Boolean(permTarget)}
          title={permTarget ? `Permisos de ${permTarget.full_name} (@${permTarget.username})` : "Permisos de usuario"}
          onClose={() => setPermTarget(null)}
        >
          {permTarget ? (
            <form className="form" onSubmit={onSavePerms}>
              <p className="perm-help" style={{ marginTop: 0 }}>
                Rol base: <strong>{permTarget.role?.name ?? "Sin rol"}</strong>. Cambia cualquier permiso para personalizar el acceso individual de este usuario.
              </p>
              <div className="table-scroll" style={{ maxHeight: "55vh", overflowY: "auto", border: "1px solid #e2e8f0", borderRadius: 8, padding: "0.5rem" }}>
                <table>
                  <thead>
                    <tr>
                      <th>Módulo / Permiso</th>
                      <th>Nivel asignado</th>
                    </tr>
                  </thead>
                  <tbody>
                    {permTarget.permissions.map((perm) => (
                      <tr key={perm.code}>
                        <td>
                          <strong>{perm.name}</strong>
                          <div className="perm-help">{perm.module_label} · {perm.description}</div>
                        </td>
                        <td>
                          <select
                            value={permDraft[perm.code] ?? perm.level}
                            onChange={(e) =>
                              setPermDraft((prev) => ({
                                ...prev,
                                [perm.code]: e.target.value as AccessLevel,
                              }))
                            }
                          >
                            {ACCESS_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="actions" style={{ justifyContent: "space-between", marginTop: "0.75rem" }}>
                <button type="button" className="button button-quiet" disabled={pending} onClick={() => void onResetPerms()}>
                  Restablecer a su rol
                </button>
                <div style={{ display: "flex", gap: "0.5rem" }}>
                  <button type="button" className="button button-quiet" onClick={() => setPermTarget(null)}>
                    Cancelar
                  </button>
                  <button type="submit" className="button" disabled={pending}>
                    {pending ? "Guardando…" : "Guardar permisos"}
                  </button>
                </div>
              </div>
            </form>
          ) : null}
        </Modal>
      </div>
      )}

      <Modal
        open={Boolean(resetLinkModal)}
        title={resetLinkModal ? `Enlace de recuperación: ${resetLinkModal.username}` : "Enlace de recuperación"}
        onClose={() => setResetLinkModal(null)}
      >
        {resetLinkModal ? (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <p className="muted" style={{ margin: 0 }}>
              Comparte este enlace o token temporal con el usuario. Expira el{" "}
              <strong>{new Date(resetLinkModal.expira_en).toLocaleString()}</strong>.
            </p>
            <label>
              Enlace seguro
              <input type="text" readOnly value={resetLinkModal.reset_url} onFocus={(e) => e.target.select()} />
            </label>
            <label>
              Token directo
              <input type="text" readOnly value={resetLinkModal.token} onFocus={(e) => e.target.select()} />
            </label>
            <div className="actions" style={{ justifyContent: "flex-end" }}>
              <button
                type="button"
                className="button"
                onClick={() => {
                  void navigator.clipboard?.writeText(resetLinkModal.reset_url)
                  setNotice("Enlace de recuperación copiado al portapapeles.")
                }}
              >
                Copiar enlace
              </button>
              <button type="button" className="button button-quiet" onClick={() => setResetLinkModal(null)}>
                Cerrar
              </button>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  )
}
