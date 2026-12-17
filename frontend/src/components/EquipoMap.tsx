import { useEffect, useRef } from "react"
import L from "leaflet"
import "leaflet/dist/leaflet.css"

export type Marca = {
  id: string
  lat: number
  lon: number
  cliente: string
  clienteId?: number | null
  detalle: string
}

function texto(value: string) {
  return value.replace(/[&<>"']/g, (char) => {
    const encoded: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }
    return encoded[char] ?? char
  })
}

export function EquipoMap({
  marcas,
  foco,
  onSelectCliente,
}: {
  marcas: Marca[]
  foco: string | null
  onSelectCliente?: (clienteId: number) => void
}) {
  const node = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layerRef = useRef<L.LayerGroup | null>(null)
  const onSelectRef = useRef(onSelectCliente)
  onSelectRef.current = onSelectCliente

  useEffect(() => {
    if (!node.current || mapRef.current) return
    const container = node.current
    const map = L.map(container, { scrollWheelZoom: false }).setView([15.481, -86.57], 12)
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 18,
    }).addTo(map)
    layerRef.current = L.layerGroup().addTo(map)
    mapRef.current = map
    const fit = () => map.invalidateSize()
    window.setTimeout(fit, 0)
    window.addEventListener("resize", fit)

    const handlePopupClick = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null
      const btn = target?.closest<HTMLButtonElement>(".equipo-popup-btn[data-cliente-id]")
      if (!btn) return
      const cid = Number(btn.dataset.clienteId)
      if (Number.isFinite(cid) && cid > 0 && onSelectRef.current) {
        onSelectRef.current(cid)
      }
    }
    container.addEventListener("click", handlePopupClick)

    return () => {
      container.removeEventListener("click", handlePopupClick)
      window.removeEventListener("resize", fit)
      map.remove()
      mapRef.current = null
      layerRef.current = null
    }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    const layer = layerRef.current
    if (!map || !layer) return
    layer.clearLayers()
    const bounds: [number, number][] = []
    for (const marca of marcas) {
      const marker = L.circleMarker([marca.lat, marca.lon], {
        radius: foco === marca.id ? 11 : 8,
        color: "#10284a",
        weight: 2,
        fillColor: foco === marca.id ? "#c4121a" : "#1b4f9c",
        fillOpacity: 0.92,
      })
      const profileAction = marca.clienteId
        ? `<br><button type="button" class="equipo-popup-btn" data-cliente-id="${marca.clienteId}">Ver perfil del cliente</button>`
        : ""
      marker.bindPopup(`<strong>${texto(marca.cliente)}</strong><br>${texto(marca.detalle)}${profileAction}`)
      marker.addTo(layer)
      bounds.push([marca.lat, marca.lon])
      if (foco === marca.id) marker.openPopup()
    }
    if (foco) {
      const chosen = marcas.find((marca) => marca.id === foco)
      if (chosen) map.setView([chosen.lat, chosen.lon], 15)
      return
    }
    if (bounds.length === 1) map.setView(bounds[0], 14)
    else if (bounds.length > 1) map.fitBounds(bounds, { padding: [28, 28] })
  }, [marcas, foco])

  return <div ref={node} className="equipo-map" role="img" aria-label="Mapa del equipo asignado" />
}
