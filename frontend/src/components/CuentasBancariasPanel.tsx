import { useCallback, useEffect, useState } from "react"
import type { FormEvent } from "react"

import {
  ApiError,
  actualizarCuentaBancaria,
  api,
  crearCuentaBancaria,
  eliminarCuentaBancaria,
  fetchCuentasBancarias,
} from "../api.ts"
import { BANCOS_HONDURAS } from "../constants/bancos.ts"
import type { CuentaBancaria } from "../types.ts"
import { Modal } from "./Modal.tsx"

type CuentaContableOpt = {
  id: number
  codigo: string
  nombre: string
  tipo: string
  es_movimiento: boolean
  activo: boolean
}

type Props = {
  onChanged?: () => void
}

export function CuentasBancariasPanel({ onChanged }: Props) {
  const [cuentas, setCuentas] = useState<CuentaBancaria[]>([])
  const [cuentasContables, setCuentasContables] = useState<CuentaContableOpt[]>([])
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState("")

  const [showModal, setShowModal] = useState(false)
  const [editing, setEditing] = useState<CuentaBancaria | null>(null)
  const [nombre, setNombre] = useState("")
  const [banco, setBanco] = useState<string>(BANCOS_HONDURAS[0].code)
  const [numeroCuenta, setNumeroCuenta] = useState("")
  const [moneda, setMoneda] = useState("HNL")
  const [cuentaContableId, setCuentaContableId] = useState("")
  const [activa, setActiva] = useState(true)

  const load = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const res = await fetchCuentasBancarias({ todas: true })
      setCuentas(res.cuentas || [])
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudieron cargar las cuentas bancarias.")
    } finally {
      setLoading(false)
    }
  }, [])

  const loadCatalogoContable = useCallback(async () => {
    try {
      const res = await api<{ cuentas: CuentaContableOpt[] }>(
        "/api/contabilidad/catalogo/?solo_movimiento=1&solo_activas=1",
      )
      setCuentasContables(res.cuentas || [])
    } catch {
      setCuentasContables([])
    }
  }, [])

  useEffect(() => {
    void load()
    void loadCatalogoContable()
  }, [load, loadCatalogoContable])

  function openNew() {
    setEditing(null)
    setNombre("")
    setBanco(BANCOS_HONDURAS[0].code)
    setNumeroCuenta("")
    setMoneda("HNL")
    setCuentaContableId("")
    setActiva(true)
    setError("")
    setShowModal(true)
  }

  function openEdit(cb: CuentaBancaria) {
    setEditing(cb)
    setNombre(cb.nombre)
    setBanco(cb.banco)
    setNumeroCuenta(cb.numero_cuenta)
    setMoneda(cb.moneda || "HNL")
    setCuentaContableId(cb.cuenta_contable_id ? String(cb.cuenta_contable_id) : "")
    setActiva(cb.activa)
    setError("")
    setShowModal(true)
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!nombre.trim()) {
      setError("Indica el nombre de la cuenta bancaria.")
      return
    }
    if (!numeroCuenta.trim()) {
      setError("Indica el número de cuenta.")
      return
    }
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const payload = {
        nombre: nombre.trim(),
        banco,
        numero_cuenta: numeroCuenta.trim(),
        moneda,
        cuenta_contable_id: cuentaContableId ? Number(cuentaContableId) : null,
        activa,
      }
      if (editing) {
        await actualizarCuentaBancaria(editing.id, payload)
        setSuccess(`Cuenta "${payload.nombre}" actualizada.`)
      } else {
        await crearCuentaBancaria(payload)
        setSuccess(`Cuenta "${payload.nombre}" creada correctamente.`)
      }
      setShowModal(false)
      await load()
      onChanged?.()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo guardar la cuenta bancaria.")
    } finally {
      setSaving(false)
    }
  }

  async function onToggleActiva(cb: CuentaBancaria) {
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      await actualizarCuentaBancaria(cb.id, { activa: !cb.activa })
      setSuccess(
        !cb.activa ? `Cuenta "${cb.nombre}" activada.` : `Cuenta "${cb.nombre}" desactivada.`,
      )
      await load()
      onChanged?.()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo cambiar el estado de la cuenta.")
    } finally {
      setSaving(false)
    }
  }

  async function onDelete(cb: CuentaBancaria) {
    if (!window.confirm(`¿Eliminar o desactivar la cuenta bancaria "${cb.nombre}"?`)) return
    setSaving(true)
    setError("")
    setSuccess("")
    try {
      const res = await eliminarCuentaBancaria(cb.id)
      setSuccess(res.detail || "Cuenta actualizada.")
      await load()
      onChanged?.()
    } catch (cause: unknown) {
      setError(cause instanceof ApiError ? cause.message : "No se pudo eliminar la cuenta.")
    } finally {
      setSaving(false)
    }
  }

  const cuentasBancariasContables = cuentasContables.filter(
    (c) => c.codigo.startsWith("1102") || c.tipo === "activo",
  )
  const opcionesContables = cuentasBancariasContables.length > 0 ? cuentasBancariasContables : cuentasContables

  return (
    <section className="panel stack">
      <div className="page-head" style={{ marginBottom: "0.25rem" }}>
        <div>
          <h2 style={{ margin: 0 }}>Cuentas Bancarias del Depósito</h2>
          <p className="perm-help" style={{ margin: "0.2rem 0 0" }}>
            Administra las cuentas propias donde se reciben transferencias, depósitos, vouchers POS y cheques de clientes.
          </p>
        </div>
        <div className="actions">
          <button type="button" className="button button-quiet" onClick={() => void load()} disabled={loading}>
            {loading ? "Cargando…" : "Actualizar"}
          </button>
          <button type="button" className="button" onClick={openNew}>
            + Nueva cuenta bancaria
          </button>
        </div>
      </div>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {success ? <p className="success-banner">{success}</p> : null}

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Nombre</th>
              <th>Banco</th>
              <th>Número de cuenta</th>
              <th>Moneda</th>
              <th>Cuenta contable</th>
              <th>Estado</th>
              <th>Acciones</th>
            </tr>
          </thead>
          <tbody>
            {cuentas.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  {loading
                    ? "Cargando cuentas bancarias…"
                    : "No hay cuentas bancarias registradas. Pulsa '+ Nueva cuenta bancaria' para agregar una."}
                </td>
              </tr>
            ) : (
              cuentas.map((cb) => (
                <tr key={cb.id}>
                  <td>
                    <strong>{cb.nombre}</strong>
                  </td>
                  <td>{cb.banco_label}</td>
                  <td className="code-mono">{cb.numero_cuenta}</td>
                  <td>
                    <span className="badge-pill badge-info">{cb.moneda}</span>
                  </td>
                  <td>
                    {cb.cuenta_contable_id ? (
                      <span>
                        <span className="code-mono">{cb.cuenta_contable_codigo}</span> · {cb.cuenta_contable_nombre}
                      </span>
                    ) : (
                      <span className="muted">Automática según banco</span>
                    )}
                  </td>
                  <td>
                    <span className={cb.activa ? "badge-pill badge-ok" : "badge-pill badge-muted"}>
                      {cb.activa ? "Activa" : "Inactiva"}
                    </span>
                  </td>
                  <td>
                    <div className="table-actions">
                      <button type="button" className="button button-quiet button-sm" onClick={() => openEdit(cb)}>
                        Editar
                      </button>
                      <button
                        type="button"
                        className="button button-quiet button-sm"
                        disabled={saving}
                        onClick={() => void onToggleActiva(cb)}
                      >
                        {cb.activa ? "Desactivar" : "Activar"}
                      </button>
                      <button
                        type="button"
                        className="button button-quiet button-sm"
                        disabled={saving}
                        onClick={() => void onDelete(cb)}
                      >
                        Eliminar
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <Modal
        open={showModal}
        onClose={() => setShowModal(false)}
        title={editing ? `Editar cuenta: ${editing.nombre}` : "Nueva cuenta bancaria del depósito"}
        maxWidthClass="max-w-lg"
      >
        <form className="stack" onSubmit={onSubmit} noValidate>
          <label>
            Nombre descriptivo *
            <input
              value={nombre}
              onChange={(e) => setNombre(e.target.value)}
              placeholder="Ej. BAC Lempiras Principal"
              required
            />
          </label>
          <div className="filter-grid">
            <label>
              Banco *
              <select value={banco} onChange={(e) => setBanco(e.target.value)}>
                {BANCOS_HONDURAS.map((b) => (
                  <option key={b.code} value={b.code}>
                    {b.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Moneda *
              <select value={moneda} onChange={(e) => setMoneda(e.target.value)}>
                <option value="HNL">HNL (Lempiras)</option>
                <option value="USD">USD (Dólares)</option>
              </select>
            </label>
          </div>
          <label>
            Número de cuenta *
            <input
              value={numeroCuenta}
              onChange={(e) => setNumeroCuenta(e.target.value)}
              placeholder="Ej. 7410001234"
              required
            />
          </label>
          <label>
            Cuenta contable asociada (opcional)
            <select value={cuentaContableId} onChange={(e) => setCuentaContableId(e.target.value)}>
              <option value="">Automática según banco</option>
              {opcionesContables.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.codigo} · {c.nombre}
                </option>
              ))}
            </select>
          </label>
          <label className="checkbox-inline">
            <input type="checkbox" checked={activa} onChange={(e) => setActiva(e.target.checked)} />
            Cuenta activa (disponible en cobros y abonos)
          </label>
          <div className="actions" style={{ justifyContent: "flex-end" }}>
            <button type="button" className="button button-quiet" onClick={() => setShowModal(false)}>
              Cancelar
            </button>
            <button type="submit" className="button" disabled={saving}>
              {saving ? "Guardando…" : editing ? "Guardar cambios" : "Crear cuenta"}
            </button>
          </div>
        </form>
      </Modal>
    </section>
  )
}
