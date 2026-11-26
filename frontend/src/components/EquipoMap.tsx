import { useEffect, useRef } from "react"
import L from "leaflet"
import "leaflet/dist/leaflet.css"

export type Marca = {
  id: string
  lat: number
  lon: number
  cliente: string
  detalle: string
}

function texto(value: string) {
  return value.replace(/[&<>"']/g, (char) => {
    const encoded: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }
    return encoded[char] ?? char
  })
}

export function EquipoMap({ marcas, foco }: { marcas: Marca[]; foco: string | null }) {
  const node = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layerRef = useRef<L.LayerGroup | null>(null)

  useEffect(() => {
    if (!node.current || mapRef.current) return
    const map = L.map(node.current, { scrollWheelZoom: false }).setView([15.481, -86.57], 12)
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 18,
    }).addTo(map)
    layerRef.current = L.layerGroup().addTo(map)
    mapRef.current = map
    const fit = () => map.invalidateSize()
    window.setTimeout(fit, 0)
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
      marker.bindPopup(`<strong>${texto(marca.cliente)}</strong><br>${texto(marca.detalle)}`)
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
