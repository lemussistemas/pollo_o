import { useEffect, useMemo, useRef, useState } from "react"
import type { KeyboardEvent } from "react"

import { api, resolveError, resolverCodigoBarra } from "../api.ts"
import { ErrorAlert } from "./ErrorAlert.tsx"
import type { ErrorAlertValue } from "./ErrorAlert.tsx"
import { ProductCombobox } from "./ProductCombobox.tsx"
import { SmartNumberInput } from "./SmartNumberInput.tsx"
import type {
  BodegaUbicacion,
  EstadoTemperatura,
  IngresoRapidoLoteResponse,
  ReglaCodigoPesoVariable,
} from "../types.ts"

export type OpcionProductoBodega = {
  id: number
  nombre: string
  codigo: string
  codigo_barra?: string
  codigos_barra?: {
    id: number
    codigo: string
    tipo_empaque: string
    factor_conversion: string
    es_principal: boolean
  }[]
  reglas_peso_variable?: ReglaCodigoPesoVariable[]
  unidad: string
  unidad_label: string
  controla_lote: boolean
  bodega_asignada_id?: number | null
  bodega_asignada_tipo?: string
}

type CajaEscaneada = {
  codigo_barra: string
  peso_etiqueta: string
  peso_real: string
  estado_temperatura: EstadoTemperatura | null
}

type IngresoRapidoCajasPanelProps = {
  ubicaciones: BodegaUbicacion[]
  productos: OpcionProductoBodega[]
  initialUbicacionId?: string
  initialProductoId?: string
  onCancel: () => void
  onSuccess: (summaryMessage: string) => Promise<void> | void
}

function toNum(val: string): number {
  const n = Number(val)
  return Number.isFinite(n) ? n : 0
}

export function IngresoRapidoCajasPanel({
  ubicaciones,
  productos,
  initialUbicacionId = "",
  initialProductoId = "",
  onCancel,
  onSuccess,
}: IngresoRapidoCajasPanelProps) {
  const [bodegaId, setBodegaId] = useState(initialUbicacionId)
  const [productoId, setProductoId] = useState(initialProductoId)
  const [estadoTemperatura, setEstadoTemperatura] = useState<EstadoTemperatura>("CONGELADO")
  const [lote, setLote] = useState("")
  const [vence, setVence] = useState("")
  const [nota, setNota] = useState("")
  const [pesoEtiquetaDefault, setPesoEtiquetaDefault] = useState("10")
  const [pesoRealDefault, setPesoRealDefault] = useState("")
  const [metaCajas, setMetaCajas] = useState("")

  const [scanCode, setScanCode] = useState("")
  const [scanWarning, setScanWarning] = useState("")
  const [scanInfo, setScanInfo] = useState("")
  const [resolvingScan, setResolvingScan] = useState(false)
  const [items, setItems] = useState<CajaEscaneada[]>([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<ErrorAlertValue>(null)

  const scanInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    scanInputRef.current?.focus()
  }, [])

  const selectedProd = useMemo(
    () => productos.find((p) => String(p.id) === productoId) || null,
    [productos, productoId],
  )

  const selectedUbicacion = useMemo(
    () => ubicaciones.find((u) => String(u.id) === bodegaId) || null,
    [ubicaciones, bodegaId],
  )

  const isUnidad = selectedProd?.unidad === "unidad"
  const isSeco =
    selectedUbicacion?.tipo === "bodega_seca" ||
    selectedProd?.bodega_asignada_tipo === "bodega_seca"

  function handleSelectProduct(nextId: string) {
    const prevIsUnidad = selectedProd?.unidad === "unidad"
    setProductoId(nextId)
    const found = productos.find((p) => String(p.id) === nextId)
    const nextIsUnidad = found?.unidad === "unidad"
    if (found?.bodega_asignada_id) {
      setBodegaId(String(found.bodega_asignada_id))
    }
    if (nextIsUnidad !== prevIsUnidad) {
      setPesoEtiquetaDefault(nextIsUnidad ? "1" : "10")
      setPesoRealDefault("")
    }
    if (nextId) {
      window.setTimeout(() => {
        scanInputRef.current?.focus()
      }, 0)
    }
  }

  async function handleScanKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== "Enter") return
    event.preventDefault()
    event.stopPropagation()

    const codigo = scanCode.trim()
    if (!codigo || resolvingScan) return

    if (items.some((item) => item.codigo_barra.toLowerCase() === codigo.toLowerCase())) {
      setScanWarning(`Código ya escaneado en este lote (${codigo}).`)
      setScanInfo("")
      setScanCode("")
      scanInputRef.current?.focus()
      return
    }

    setScanCode("")
    setScanWarning("")
    setScanInfo("")
    setError(null)
    setResolvingScan(true)

    let pesoEtiquetaItem = pesoEtiquetaDefault.trim()
    let pesoRealItem = pesoRealDefault.trim() !== "" ? pesoRealDefault.trim() : pesoEtiquetaDefault.trim()
    let infoMsg = ""

    try {
      const res = await resolverCodigoBarra(codigo)
      if (
        res.encontrado &&
        res.tipo_match === "peso_variable" &&
        res.peso_detectado &&
        (!productoId || String(res.producto.id) === productoId)
      ) {
        if (!productoId) {
          handleSelectProduct(String(res.producto.id))
        }
        pesoEtiquetaItem = res.peso_detectado
        if (pesoRealDefault.trim() === "") {
          pesoRealItem = res.peso_detectado
        }
        infoMsg = `Regla "${res.regla_nombre || "Peso variable"}": peso detectado ${Number(res.peso_detectado).toFixed(3)} ${res.producto.unidad === "libra" ? "lb" : "un"}.`
      }
    } catch {
      // Si falla la resolución remota, continúa con los pesos por defecto del lote
    } finally {
      setResolvingScan(false)
    }

    const etqNum = toNum(pesoEtiquetaItem)
    const realNum = toNum(pesoRealItem)

    if (realNum <= 0 && etqNum <= 0) {
      setScanWarning(
        isUnidad
          ? "Indica una cantidad por bulto o cantidad real mayor a cero en la plantilla."
          : "Indica un peso etiqueta o peso real mayor a cero en la plantilla.",
      )
      scanInputRef.current?.focus()
      return
    }

    setScanInfo(infoMsg)
    setItems((prev) => {
      if (prev.some((item) => item.codigo_barra.toLowerCase() === codigo.toLowerCase())) {
        return prev
      }
      return [
        {
          codigo_barra: codigo,
          peso_etiqueta: pesoEtiquetaItem || "0",
          peso_real: pesoRealItem || "0",
          estado_temperatura: isSeco ? null : estadoTemperatura,
        },
        ...prev,
      ]
    })
    window.setTimeout(() => {
      scanInputRef.current?.focus()
    }, 0)
  }

  function updateItemPesoReal(index: number, nextVal: string) {
    setItems((prev) =>
      prev.map((item, idx) => (idx === index ? { ...item, peso_real: nextVal } : item)),
    )
  }

  function removeItem(index: number) {
    setItems((prev) => prev.filter((_, idx) => idx !== index))
    scanInputRef.current?.focus()
  }

  const totals = useMemo(() => {
    let totalEtiqueta = 0
    let totalReal = 0
    for (const item of items) {
      totalEtiqueta += toNum(item.peso_etiqueta)
      totalReal += toNum(item.peso_real)
    }
    const diferencia = totalReal - totalEtiqueta
    return {
      totalEtiqueta,
      totalReal,
      diferencia,
    }
  }, [items])

  const metaNum = metaCajas.trim() !== "" ? Number(metaCajas) : 0

  async function handleSubmit() {
    setError(null)
    setScanWarning("")

    if (items.length === 0) {
      setError("Escanea al menos un bulto antes de registrar el lote.")
      return
    }
    if (!productoId) {
      setError("Selecciona un producto antes de guardar el lote.")
      return
    }
    if (selectedProd?.controla_lote && !lote.trim()) {
      setError("Ingresa el número de lote para este producto.")
      return
    }
    if (selectedProd?.controla_lote && !vence) {
      setError("Selecciona la fecha de vencimiento para este producto.")
      return
    }
    const invalidBox = items.find((item) => toNum(item.peso_real) <= 0 && toNum(item.peso_etiqueta) <= 0)
    if (invalidBox) {
      setError(`El bulto ${invalidBox.codigo_barra} debe tener una cantidad mayor a cero.`)
      return
    }

    setSaving(true)
    try {
      const payload = {
        bodega_id: bodegaId ? Number(bodegaId) : null,
        producto_id: Number(productoId),
        tipo_movimiento: "ingreso",
        estado_temperatura: isSeco ? null : estadoTemperatura,
        lote: lote.trim(),
        fecha_vencimiento: vence || null,
        nota: nota.trim(),
        items: items.map((item) => ({
          codigo_barra: item.codigo_barra,
          peso_etiqueta: item.peso_etiqueta.trim() !== "" ? item.peso_etiqueta.trim() : null,
          peso_real: item.peso_real.trim() !== "" ? item.peso_real.trim() : null,
          estado_temperatura: isSeco ? null : item.estado_temperatura,
        })),
      }
      const res = await api<IngresoRapidoLoteResponse>("/api/bodega/movimientos/ingreso-rapido/", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      const totalRealNum = Number(res.total_peso_real || 0)
      if (isUnidad) {
        const totalUnTxt = Number.isInteger(totalRealNum) ? totalRealNum.toFixed(0) : totalRealNum.toFixed(2)
        await onSuccess(`Ingreso rápido registrado: ${res.cajas_registradas} bultos (${totalUnTxt} UN).`)
      } else {
        const difNum = Number(res.diferencia_total || 0)
        const difTxt = difNum === 0 ? "0.00" : `${difNum > 0 ? "+" : ""}${difNum.toFixed(2)}`
        await onSuccess(
          `Ingreso rápido registrado: ${res.cajas_registradas} bultos (${totalRealNum.toFixed(2)} lbs reales, dif. ${difTxt} lbs).`,
        )
      }
    } catch (cause: unknown) {
      setError(resolveError(cause, "No se pudo registrar el ingreso rápido."))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="stack">
      <ErrorAlert error={error} onDismiss={() => setError(null)} />

      {/* Plantilla fija */}
      <div className="filter-grid">
        <label>
          Bodega destino
          <select value={bodegaId} onChange={(e) => setBodegaId(e.target.value)}>
            <option value="">Bodega Normal (predeterminada)</option>
            {ubicaciones.map((u) => (
              <option key={u.id} value={u.id}>
                {u.nombre}
                {u.tipo === "bodega_seca" ? " (Solo Pollolandia)" : ""}
              </option>
            ))}
          </select>
        </label>

        <div style={{ display: "grid", gap: "0.3rem" }}>
          <label htmlFor="warehouse-rapido-product">Producto *</label>
          <ProductCombobox
            id="warehouse-rapido-product"
            productos={productos}
            value={productoId}
            onChange={(nextId) => handleSelectProduct(nextId)}
            placeholder="Buscar por código, nombre o código de barras…"
            required
          />
        </div>

        {isSeco ? (
          <label>
            Estado térmico
            <input value="Ambiente / Seco" readOnly disabled />
          </label>
        ) : (
          <label>
            Estado térmico
            <select
              value={estadoTemperatura}
              onChange={(e) => setEstadoTemperatura(e.target.value as EstadoTemperatura)}
            >
              <option value="CONGELADO">Congelado</option>
              <option value="DESCONGELADO">Descongelado</option>
              <option value="FRESCO">Fresco</option>
            </select>
          </label>
        )}

        <label>
          Lote {selectedProd?.controla_lote ? "*" : "(opcional)"}
          <input
            value={lote}
            onChange={(e) => setLote(e.target.value)}
            placeholder="Ej. L-2026-01"
            required={Boolean(selectedProd?.controla_lote)}
          />
        </label>

        <label>
          Vence {selectedProd?.controla_lote ? "*" : "(opcional)"}
          <input
            type="date"
            value={vence}
            onChange={(e) => setVence(e.target.value)}
            required={Boolean(selectedProd?.controla_lote)}
          />
        </label>

        <label>
          Nota / Referencia
          <input
            value={nota}
            onChange={(e) => setNota(e.target.value)}
            placeholder="Proveedor, factura u observación"
          />
        </label>

        <label>
          {isUnidad ? "Cantidad por bulto/paquete (UN)" : "Peso etiqueta por bulto (default)"}
          <SmartNumberInput
            decimals={3}
            min={0}
            value={pesoEtiquetaDefault}
            onChange={setPesoEtiquetaDefault}
            placeholder={isUnidad ? "Ej. 1" : "Ej. 10"}
          />
        </label>

        <label>
          {isUnidad ? "Cantidad real (opcional)" : "Peso real por bulto (opcional)"}
          <SmartNumberInput
            decimals={3}
            min={0}
            value={pesoRealDefault}
            onChange={setPesoRealDefault}
            placeholder={isUnidad ? "Vacío = usa cantidad por bulto" : "Vacío = usa peso etiqueta"}
          />
        </label>

        <label>
          Meta de bultos esperada (opcional)
          <SmartNumberInput
            decimals={0}
            min={1}
            value={metaCajas}
            onChange={setMetaCajas}
            placeholder="Ej. 10"
          />
        </label>
      </div>

      {/* Campo de escaneo continuo */}
      <div
        style={{
          padding: "0.75rem",
          borderRadius: "var(--radius-sm, 8px)",
          border: "2px solid var(--accent, #2563eb)",
          background: "var(--surface-alt, #f8fafc)",
        }}
      >
        <label style={{ display: "block", fontWeight: 600 }}>
          Escanear código de bulto / paquete (pistola USB/Bluetooth — Enter para agregar)
          <input
            ref={scanInputRef}
            autoFocus
            value={scanCode}
            onChange={(e) => setScanCode(e.target.value)}
            onKeyDown={handleScanKeyDown}
            placeholder="Apunta el escáner y presiona Enter…"
            style={{ marginTop: "0.35rem", fontSize: "1.05rem" }}
          />
        </label>
        {scanInfo ? (
          <p style={{ color: "#15803d", fontWeight: 600, margin: "0.4rem 0 0", fontSize: "0.875rem" }}>
            ✓ {scanInfo}
          </p>
        ) : null}
        {scanWarning ? (
          <p style={{ color: "#dc2626", fontWeight: 600, margin: "0.4rem 0 0", fontSize: "0.875rem" }}>
            {scanWarning}
          </p>
        ) : null}
      </div>

      {/* Barra resumen en tiempo real */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
          gap: "0.5rem",
          padding: "0.65rem 0.75rem",
          borderRadius: "var(--radius-sm, 8px)",
          background: "var(--surface-alt, #f1f5f9)",
          border: "1px solid var(--border, #e2e8f0)",
          fontSize: "0.875rem",
        }}
      >
        <div>
          <span className="muted">Bultos escaneados</span>
          <div style={{ fontWeight: 700, fontSize: "1rem" }}>
            {items.length}
            {metaNum > 0 ? ` / ${metaNum} bultos` : ""}
          </div>
        </div>
        {isUnidad ? (
          <div>
            <span className="muted">Total unidades (UN)</span>
            <div style={{ fontWeight: 700, fontSize: "1rem" }}>
              {Number.isInteger(totals.totalReal) ? totals.totalReal.toFixed(0) : totals.totalReal.toFixed(2)} UN
            </div>
          </div>
        ) : (
          <>
            <div>
              <span className="muted">Total Peso Etiqueta (lbs)</span>
              <div style={{ fontWeight: 700, fontSize: "1rem" }}>{totals.totalEtiqueta.toFixed(2)}</div>
            </div>
            <div>
              <span className="muted">Total Peso Real (lbs)</span>
              <div style={{ fontWeight: 700, fontSize: "1rem" }}>{totals.totalReal.toFixed(2)}</div>
            </div>
            <div>
              <span className="muted">Diferencia / Merma (lbs)</span>
              <div
                style={{
                  fontWeight: 700,
                  fontSize: "1rem",
                  color: totals.diferencia < 0 ? "#dc2626" : totals.diferencia > 0 ? "#16a34a" : "inherit",
                }}
              >
                {totals.diferencia > 0 ? "+" : ""}
                {totals.diferencia.toFixed(2)}
              </div>
            </div>
          </>
        )}
      </div>

      {/* Lista en vivo editable */}
      {items.length > 0 ? (
        <div className="table-wrap" style={{ maxHeight: 240, overflowY: "auto" }}>
          <table className="table" style={{ fontSize: "0.85rem" }}>
            <thead>
              <tr>
                <th>#</th>
                <th>Código de barra</th>
                <th>{isUnidad ? "Cant. esperada (UN)" : "Peso etiqueta"}</th>
                <th>{isUnidad ? "Cant. real (UN)" : "Peso real"}</th>
                <th>{isUnidad ? "Diferencia" : "Dif. / Merma"}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((item, idx) => {
                const dif = toNum(item.peso_real) - toNum(item.peso_etiqueta)
                return (
                  <tr key={item.codigo_barra}>
                    <td>{items.length - idx}</td>
                    <td>
                      <code>{item.codigo_barra}</code>
                    </td>
                    <td>{toNum(item.peso_etiqueta).toFixed(2)}</td>
                    <td style={{ width: 110 }}>
                      <SmartNumberInput
                        decimals={3}
                        min={0.001}
                        value={item.peso_real}
                        onChange={(val) => updateItemPesoReal(idx, val)}
                        style={{ width: "95px", padding: "0.2rem 0.4rem" }}
                        aria-label={`Peso real de ${item.codigo_barra}`}
                      />
                    </td>
                    <td
                      style={{
                        fontWeight: 600,
                        color: dif < 0 ? "#dc2626" : dif > 0 ? "#16a34a" : "inherit",
                      }}
                    >
                      {dif > 0 ? "+" : ""}
                      {dif.toFixed(2)}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={() => removeItem(idx)}
                        style={{ padding: "0.2rem 0.5rem" }}
                      >
                        Quitar
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="muted" style={{ textAlign: "center", margin: "0.25rem 0" }}>
          Aún no hay bultos escaneados. Escanea el primer código arriba para comenzar.
        </p>
      )}

      {/* Guardado seguro */}
      <div className="actions" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="button button-quiet" onClick={onCancel}>
          Cancelar
        </button>
        <button type="button" className="button" disabled={saving || items.length === 0} onClick={() => void handleSubmit()}>
          {saving
            ? "Registrando…"
            : isUnidad
              ? `Registrar ${items.length} bultos (${Number.isInteger(totals.totalReal) ? totals.totalReal.toFixed(0) : totals.totalReal.toFixed(2)} UN)`
              : `Registrar ${items.length} bultos (${totals.totalReal.toFixed(2)} lbs reales)`}
        </button>
      </div>
    </div>
  )
}
