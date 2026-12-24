import { memo, useEffect, useRef } from "react"
import {
  divIcon,
  type FitBoundsOptions,
  type Map as LeafletMap,
  type Marker as LeafletMarker,
} from "leaflet"
import {
  MapContainer,
  Marker,
  Polyline,
  ScaleControl,
  TileLayer,
  Tooltip,
  useMap,
  useMapEvents,
  ZoomControl,
} from "react-leaflet"
import type { BicycleRoute, Point } from "@/lib/routing"
import type { LivePoint } from "@/lib/live-gps"
import type { Trail } from "@/lib/ride"
import {
  TrailLayer,
  LiveMarker,
  TeammateMarker,
} from "@/components/trail-layer"
import type { Teammate } from "@/lib/team"
import "leaflet/dist/leaflet.css"

const pinIcons = ["A", "B"].map((letter) =>
  divIcon({
    className: "route-pin",
    html: `<span>${letter}</span>`,
    iconSize: [36, 44],
    iconAnchor: [18, 44],
  })
)

function fitOptions(map: LeafletMap): FitBoundsOptions {
  const height = map.getSize().y
  return {
    paddingTopLeft: [36, Math.min(150, height * 0.22)],
    paddingBottomRight: [36, Math.min(260, height * 0.32)],
    maxZoom: 16,
    animate: false,
  }
}

type Props = {
  trail: Trail | null
  points: [Point, Point]
  route: BicycleRoute | null
  picking: 0 | 1 | null
  onMove: (index: 0 | 1, point: Point) => void
  fitVersion: number
  focus: [number, number] | null
  livePoint: LivePoint | null
  teammate: Teammate | null
  following: boolean
  onStopFollowing: () => void
}

function RoutePin({
  point,
  index,
  onMove,
}: {
  point: Point
  index: 0 | 1
  onMove: Props["onMove"]
}) {
  const ref = useRef<LeafletMarker>(null)
  return (
    <Marker
      key={point.label}
      ref={ref}
      position={[point.lat, point.lng]}
      icon={pinIcons[index]}
      draggable
      title={`${index === 0 ? "Start" : "Destination"}: ${point.label}. Drag to move.`}
      autoPan
      eventHandlers={{
        dragend: () => {
          const location = ref.current?.getLatLng()
          if (location)
            onMove(index, {
              lat: location.lat,
              lng: location.lng,
              label: "Selected on map",
            })
        },
      }}
    >
      <Tooltip direction="top" offset={[0, -42]}>
        {index === 0 ? "Start" : "Destination"} · {point.label}
      </Tooltip>
    </Marker>
  )
}

function MapBehavior({
  points,
  route,
  picking,
  onMove,
  fitVersion,
  focus,
  livePoint,
  following,
  onStopFollowing,
}: Props) {
  const liveRef = useRef(livePoint)
  const followingRef = useRef(following)
  const focusRef = useRef(focus)
  useEffect(() => {
    liveRef.current = livePoint
  }, [livePoint])
  useEffect(() => {
    followingRef.current = following
  }, [following])
  useEffect(() => {
    focusRef.current = focus
  }, [focus])
  const map = useMapEvents({
    dragstart: onStopFollowing,
    click: ({ latlng }) => {
      if (picking !== null)
        onMove(picking, {
          lat: latlng.lat,
          lng: latlng.lng,
          label: "Selected on map",
        })
    },
  })
  useEffect(() => {
    const positions: [number, number][] = route
      ? route.geometry.coordinates.map(([lng, lat]) => [lat, lng])
      : points.map((p) => [p.lat, p.lng])
    let fitted = false
    const fit = () => {
      if ((followingRef.current && liveRef.current) || focusRef.current) {
        fitted = true
        return
      }
      if (map.getSize().x > 0 && map.getSize().y > 0) {
        map.fitBounds(positions, fitOptions(map))
        fitted = true
      }
    }
    fit()
    const observer = new ResizeObserver(() => {
      map.invalidateSize()
      // A hidden tab needs its first fit; later resizes keep the rider's focus.
      if (!fitted) fit()
    })
    observer.observe(map.getContainer())
    return () => observer.disconnect()
  }, [map, points, route, fitVersion])
  useEffect(() => {
    if (following && livePoint)
      map.setView([livePoint.lat, livePoint.lng], Math.max(map.getZoom(), 16), {
        animate: false,
      })
  }, [map, livePoint, following])
  useEffect(() => {
    if (focus) map.setView([focus[1], focus[0]], 18, { animate: false })
  }, [map, focus])
  useEffect(() => {
    map.getContainer().style.cursor = picking === null ? "" : "crosshair"
  }, [map, picking])
  return null
}

const RouteLine = memo(function RouteLine({ route }: { route: BicycleRoute }) {
  const map = useMap()
  const positions: [number, number][] = route.geometry.coordinates.map(
    ([lng, lat]) => [lat, lng]
  )
  return (
    <>
      <Polyline
        positions={positions}
        pathOptions={{ color: "#ffffff", weight: 9, opacity: 0.9 }}
        interactive={false}
      />
      <Polyline
        positions={positions}
        pathOptions={{
          color: "#8b79b7",
          weight: 4,
          opacity: 0.7,
          dashArray: "8 8",
        }}
        eventHandlers={{
          click: () => map.fitBounds(positions, fitOptions(map)),
        }}
      />
    </>
  )
})

export function RouteMap(props: Props) {
  return (
    <MapContainer
      center={[37.65425, 126.772092]}
      zoom={16}
      zoomControl={false}
      preferCanvas
      className="route-map"
      aria-label="Bicycle route map. Drag markers A and B, or use the coordinate fields to move them."
    >
      <TileLayer
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        maxZoom={19}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors · <a href="https://www.openstreetmap.org/fixthemap" target="_blank" rel="noreferrer">Fix the map</a>'
      />
      <ZoomControl position="bottomright" />
      <ScaleControl position="bottomleft" imperial={false} />
      <MapBehavior {...props} />
      {props.route && <RouteLine route={props.route} />}
      {props.trail && <TrailLayer trail={props.trail} />}
      <RoutePin point={props.points[0]} index={0} onMove={props.onMove} />
      <RoutePin point={props.points[1]} index={1} onMove={props.onMove} />
      <LiveMarker point={props.livePoint} />
      <TeammateMarker member={props.teammate} />
    </MapContainer>
  )
}
