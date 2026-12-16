import { useCallback, useEffect, useRef, useState } from "react"
import L from "leaflet"
import "leaflet/dist/leaflet.css"

import { ApiError, api } from "../api.ts"
import type { ClienteOpciones } from "../types.ts"

export type ClienteMapaPin = {
  id: number
  codigo: string
  nombre: string
  telefono: string
  direccion: string
  zona: string
  zona_label: string
  ruta: string
  ruta_label: string
  vendedor_id: number | null
  vendedor_nombre: string
  categoria_precio: number
  categoria_label: string
  latitud: number
  longitud: number
  ultima_compra: string | null
  volumen_vendido: string
  cantidad_compras: number
}

type ClienteMapaPayload = {
  total_clientes: number
  con_gps: number
  sin_gps: number
  results: ClienteMapaPin[]
}

const CAT_COLORS: Record<number, string> = {
  1: "#1b4f9c",
  2: "#0d9488",
  3: "#d97706",
  4: "#9333ea",
  5: "#c4121a",
}

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, (char) => {
    const encoded: Record<string, string> = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }
    return encoded[char] ?? char
  })
}

function formatLempiras(val: string | number) {
  const n = Number(val || 0)
  return `L ${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function ClientesMap({ opciones }: { opciones?: ClienteOpciones | null }) {
  const [zona, setZona] = useState("")
  const [categoria, setCategoria] = useState("")
  const [vendedorId, setVendedorId] = useState("")
  const [q, setQ] = useState("")
  const [data, setData] = useState<ClienteMapaPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState("")
  const [localOpciones, setLocalOpciones] = useState<ClienteOpciones | null>(opciones ?? null)

  const nodeRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layerRef = useRef<L.LayerGroup | null>(null)

  useEffect(() => {
    if (opciones) {
      setLocalOpciones(opciones)
      return
    }
    api<ClienteOpciones>("/api/clientes/opciones/")
      .then(setLocalOpciones)
      .catch(() => {})
  }, [opciones])

  const loadPins = useCallback(async () => {
    setLoading(true)
    setError("")
    try {
      const qs = new URLSearchParams()
      if (zona) qs.set("zona", zona)
      if (categoria) qs.set("categoria", categoria)
      if (vendedorId) qs.set("vendedor_id", vendedorId)
      if (q.trim()) qs.set("q", q.trim())
      const payload = await api<ClienteMapaPayload>(`/api/clientes/mapa/${qs.toString() ? `?${qs}` : ""}`)
      setData(payload)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "No se pudo cargar el mapa de clientes.")
    } finally {
      setLoading(false)
    }
  }, [zona, categoria, vendedorId, q])

  useEffect(() => {
    loadPins()
  }, [loadPins])

  useEffect(() => {
    if (!nodeRef.current || mapRef.current) return
    const map = L.map(nodeRef.current, { scrollWheelZoom: true }).setView([15.481, -86.57], 12)
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 19,
    }).addTo(map)
    layerRef.current = L.layerGroup().addTo(map)
    mapRef.current = map
    const fit = () => map.invalidateSize()
    window.setTimeout(fit, 50)
    window.addEventListener("resize", fit)
    return () => {
      window.removeEventListener("resize", fit)
      map.remove()
      mapRef.current = null
      layerRef.current = null
    }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    const layer = layerRef.current
    if (!map || !layer || !data) return
    layer.clearLayers()
    const bounds: [number, number][] = []
    for (const pin of data.results) {
      const color = CAT_COLORS[pin.categoria_precio] ?? "#1b4f9c"
      const marker = L.circleMarker([pin.latitud, pin.longitud], {
        radius: 8,
        color: "#0f172a",
        weight: 2,
        fillColor: color,
        fillOpacity: 0.9,
      })
      const ultima = pin.ultima_compra || "Sin compras"
      const vendedor = pin.vendedor_nombre || "Sin vendedor"
      const popupHtml = `
        <div style="min-width:190px;font-size:13px;line-height:1.4">
          <div style="font-weight:700;color:#0f172a">${escapeHtml(pin.nombre)}</div>
          <div style="color:#475569;font-size:12px">${escapeHtml(pin.codigo)} · ${escapeHtml(pin.categoria_label)}</div>
          <hr style="margin:6px 0;border:none;border-top:1px solid #e2e8f0" />
          <div><strong>Última compra:</strong> ${escapeHtml(ultima)}</div>
          <div><strong>Volumen vendido:</strong> ${escapeHtml(formatLempiras(pin.volumen_vendido))} (${pin.cantidad_compras})</div>
          <div><strong>Zona:</strong> ${escapeHtml(pin.zona_label || "-")}</div>
          <div><strong>Vendedor:</strong> ${escapeHtml(vendedor)}</div>
        </div>
      `
      marker.bindPopup(popupHtml)
      marker.addTo(layer)
      bounds.push([pin.latitud, pin.longitud])
    }
    if (bounds.length === 1) {
      map.setView(bounds[0], 14)
    } else if (bounds.length > 1) {
      map.fitBounds(bounds, { padding: [30, 30] })
    }
  }, [data])

  return (
    <section className="panel stack" style={{ gap: "0.9rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <h2 style={{ margin: 0 }}>Mapa de Clientes (OpenStreetMap)</h2>
          <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.85rem" }}>
            {data
              ? `${data.con_gps} cliente(s) con GPS en mapa · ${data.sin_gps} sin coordenadas`
              : "Cargando ubicaciones…"}
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap", fontSize: "0.78rem" }}>
          {[1, 2, 3, 4, 5].map((cat) => (
            <span key={cat} style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem" }}>
              <span
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: "50%",
                  background: CAT_COLORS[cat],
                  display: "inline-block",
                }}
              />
              Cat {cat}
            </span>
          ))}
        </div>
      </div>

      <div className="filters">
        <label>
          Buscar
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Nombre, código o teléfono" />
        </label>
        <label>
          Zona
          <select value={zona} onChange={(e) => setZona(e.target.value)}>
            <option value="">Todas</option>
            {(localOpciones?.zonas ?? []).map((z) => (
              <option key={z.code} value={z.code}>
                {z.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Categoría
          <select value={categoria} onChange={(e) => setCategoria(e.target.value)}>
            <option value="">Todas</option>
            {[1, 2, 3, 4, 5].map((c) => (
              <option key={c} value={String(c)}>
                Cat {c}
              </option>
            ))}
          </select>
        </label>
        <label>
          Vendedor
          <select value={vendedorId} onChange={(e) => setVendedorId(e.target.value)}>
            <option value="">Todos</option>
            <option value="sin_vendedor">Sin vendedor</option>
            {(localOpciones?.vendedores ?? []).map((v) => (
              <option key={v.id} value={String(v.id)}>
                {v.full_name}
              </option>
            ))}
          </select>
        </label>
        <div style={{ display: "flex", alignItems: "flex-end" }}>
          <button type="button" className="secondary" onClick={loadPins} disabled={loading}>
            {loading ? "Cargando…" : "Actualizar"}
          </button>
        </div>
      </div>

      {error && <p className="error">{error}</p>}

      <div
        ref={nodeRef}
        style={{ width: "100%", height: "460px", borderRadius: 10, border: "1px solid #cbd5e1", zIndex: 1 }}
        role="img"
        aria-label="Mapa de clientes con coordenadas GPS"
      />
    </section>
  )
}
