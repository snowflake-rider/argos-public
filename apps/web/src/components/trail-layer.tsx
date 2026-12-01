import { memo, useMemo } from "react"
import { CircleMarker, Marker, Polyline, Tooltip } from "react-leaflet"
import { divIcon } from "leaflet"
import type { Trail } from "@/lib/ride"
import type { LivePoint } from "@/lib/live-gps"
import type { Teammate } from "@/lib/team"
import type { Sensor } from "@/hooks/use-sensors"
import { Badge } from "@/components/ui/badge"
import { Radio } from "lucide-react"

const liveIcon = divIcon({
  className: "gps-position",
  html: "<span></span>",
  iconSize: [44, 44],
  iconAnchor: [22, 22],
})

export function LiveMarker({
  point,
  name,
}: {
  point: LivePoint | null
  name?: string
}) {
  if (!point) return null
  return (
    <Marker
      position={[point.lat, point.lng]}
      icon={liveIcon}
      zIndexOffset={1000}
      title={
        name
          ? `${name} · Your live GPS position`
          : "Your Pi's live GPS position"
      }
    >
      <Tooltip
        permanent={Boolean(name)}
        direction={name ? "left" : "top"}
        offset={name ? [-16, 0] : [0, -16]}
      >
        {name ? `${name} · You` : "Measured Pi GPS"}
      </Tooltip>
    </Marker>
  )
}

export function TeammateMarker({
  member,
  direction = "top",
}: {
  member: Teammate | null
  direction?: "top" | "right"
}) {
  if (!member?.point) return null
  return (
    <CircleMarker
      center={[member.point.lat, member.point.lng]}
      radius={9}
      pathOptions={{
        color: "#fff",
        weight: 3,
        fillColor: "#a1478b",
        fillOpacity: 1,
      }}
    >
      <Tooltip
        permanent
        direction={direction}
        offset={direction === "right" ? [12, 0] : [0, -10]}
      >
        {member.name} · Live GPS
      </Tooltip>
    </CircleMarker>
  )
}

export const TrailLayer = memo(function TrailLayer({
  trail,
}: {
  trail: Trail
}) {
  const { raw, matched } = trail
  const segments = useMemo(() => {
    const groups = new Map<string, typeof matched>()
    for (const point of matched) {
      const group = groups.get(point.segment) ?? []
      group.push(point)
      groups.set(point.segment, group)
    }
    return [...groups.entries()]
      .map(([id, points]) => ({
        id,
        positions: points
          .sort((a, b) => a.index - b.index)
          .map((p): [number, number] => [p.lat, p.lng]),
      }))
      .filter((s) => s.positions.length > 1)
  }, [matched])
  return (
    <>
      {segments.map((s) => (
        <Polyline
          key={s.id}
          positions={s.positions}
          pathOptions={{ color: "#197954", weight: 6, opacity: 0.9 }}
          interactive={false}
        />
      ))}
      {raw.map((p) => (
        <CircleMarker
          key={p.id}
          center={[p.lat, p.lng]}
          radius={3}
          pathOptions={{
            color: "#fff",
            weight: 1,
            fillColor: "#2563eb",
            fillOpacity: 0.9,
          }}
          interactive={false}
        />
      ))}
    </>
  )
})

export function TrailLegend() {
  return (
    <div className="trail-legend" aria-label="Map legend">
      <span>
        <i className="trail-key-raw" aria-hidden="true" />
        Pi GPS
      </span>
      <span>
        <i className="trail-key-estimated" aria-hidden="true" />
        OSRM estimate
      </span>
    </div>
  )
}

export function UwbBadge({ uwb }: { uwb: Sensor | null }) {
  return (
    <Badge variant="map">
      <Radio data-icon="inline-start" />
      <span>
        {uwb?.available && uwb.value !== null
          ? `${uwb.status} · ${uwb.value.toFixed(2)} m`
          : "UWB unavailable"}
      </span>
    </Badge>
  )
}
