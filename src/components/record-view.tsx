import { useEffect, useRef, useState } from "react"
import {
  CircleDot,
  LocateFixed,
  Satellite,
  Square,
  Route,
  UsersRound,
} from "lucide-react"
import { MapContainer, TileLayer, useMap, useMapEvents } from "react-leaflet"
import { latLngBounds } from "leaflet"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  CardFooter,
} from "@/components/ui/card"
import {
  LiveMarker,
  TrailLayer,
  TrailLegend,
  TeammateMarker,
} from "@/components/trail-layer"
import { liveStatusText, type LivePoint } from "@/lib/live-gps"
import type { Teammate } from "@/lib/team"
import { elapsedText } from "@/lib/ride"
import type { useLiveGps } from "@/hooks/use-live-gps"
import type { useRide } from "@/hooks/use-ride"
import type { Sensor } from "@/hooks/use-sensors"
import { RiderDistance } from "@/components/rider-distance"
import "leaflet/dist/leaflet.css"

type Props = {
  riderName: string
  live: ReturnType<typeof useLiveGps>
  recording: ReturnType<typeof useRide>
  uwb: Sensor | null
  teammate: Teammate | null
}

function RecordMapBehavior({
  live,
  recording,
  following,
  stopFollowing,
  fitVersion,
  focus,
}: Pick<Props, "live" | "recording"> & {
  following: boolean
  stopFollowing: () => void
  fitVersion: number
  focus: LivePoint[] | null
}) {
  const map = useMap()
  const pointsRef = useRef(recording.trail.raw)
  useEffect(() => {
    pointsRef.current = recording.trail.raw
  }, [recording.trail.raw])
  useMapEvents({ dragstart: stopFollowing })
  useEffect(() => {
    const observer = new ResizeObserver(() => map.invalidateSize())
    observer.observe(map.getContainer())
    return () => observer.disconnect()
  }, [map])
  useEffect(() => {
    if (following && live.point)
      map.setView(
        [live.point.lat, live.point.lng],
        Math.max(map.getZoom(), 17),
        { animate: false }
      )
  }, [map, following, live.point])
  useEffect(() => {
    if (!focus?.length) return
    if (focus.length === 1) {
      map.setView([focus[0].lat, focus[0].lng], 17, { animate: false })
    } else {
      map.fitBounds(
        latLngBounds(focus.map((point) => [point.lat, point.lng])),
        {
          paddingTopLeft: [100, 240],
          paddingBottomRight: [100, 370],
          maxZoom: 17,
          animate: false,
        }
      )
    }
  }, [map, focus])
  useEffect(() => {
    if (!fitVersion || !map.getSize().x) return
    const points = pointsRef.current
    if (points.length)
      map.fitBounds(latLngBounds(points.map((p) => [p.lat, p.lng])), {
        paddingTopLeft: [36, 150],
        paddingBottomRight: [36, 370],
        maxZoom: 17,
        animate: false,
      })
  }, [map, fitVersion])
  return null
}

export default function RecordView({
  riderName,
  live,
  recording,
  uwb,
  teammate,
}: Props) {
  const [following, setFollowing] = useState(true)
  const [fitVersion, setFitVersion] = useState(0)
  const [focus, setFocus] = useState<LivePoint[] | null>(null)
  const active = recording.ride?.status === "recording"
  const [clock, setClock] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const seconds = recording.ride
    ? active
      ? Math.max(
          recording.ride.elapsed_s,
          (clock - recording.ride.started_at_ms) / 1000
        )
      : recording.ride.elapsed_s
    : 0
  return (
    <main
      className="route-explorer record-explorer"
      aria-labelledby="record-title"
    >
      <div className="planner-workspace">
        <section className="planner-map-region" aria-label="Recorded ride map">
          <MapContainer
            center={[37.65425, 126.772092]}
            zoom={16}
            zoomControl={false}
            preferCanvas
            className="route-map"
            aria-label="Ride map with measured Pi GPS points and estimated OSRM road path"
          >
            <TileLayer
              url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
              maxZoom={19}
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors'
            />
            <RecordMapBehavior
              live={live}
              recording={recording}
              focus={focus}
              following={following}
              stopFollowing={() => setFollowing(false)}
              fitVersion={fitVersion}
            />
            <TrailLayer trail={recording.trail} />
            <LiveMarker point={live.point} name={riderName} />
            <TeammateMarker member={teammate} direction="right" />
          </MapContainer>
          <div className="explorer-topbar">
            <div className="explorer-status">
              <Badge variant="map">
                <Satellite data-icon="inline-start" />
                <span role="status">{liveStatusText[live.status]}</span>
              </Badge>
            </div>
            <RiderDistance
              name={riderName}
              teammate={teammate}
              point={live.point}
              uwb={uwb}
            />
            <TrailLegend />
          </div>
          <div className="explorer-map-actions record-map-actions">
            <Button
              variant={following && live.point ? "default" : "map"}
              size="map-icon"
              disabled={!live.point}
              aria-label="Follow my Pi"
              aria-pressed={following && Boolean(live.point)}
              onClick={() => {
                setFocus(null)
                setFollowing(!following)
              }}
            >
              <LocateFixed />
            </Button>
            {teammate && (
              <Button
                variant="map"
                size="map-icon"
                disabled={!teammate.point}
                aria-label={
                  live.point && teammate.point
                    ? "Show both riders"
                    : `Locate ${teammate.name}`
                }
                title={
                  live.point && teammate.point
                    ? "Show both riders"
                    : `Locate ${teammate.name}`
                }
                onClick={() => {
                  if (!teammate.point) return
                  setFollowing(false)
                  setFocus(
                    live.point ? [live.point, teammate.point] : [teammate.point]
                  )
                }}
              >
                <UsersRound />
              </Button>
            )}
            <Button
              variant="map"
              size="map-icon"
              disabled={!recording.trail.raw.length}
              aria-label="Fit recorded ride"
              onClick={() => {
                setFollowing(false)
                setFocus(null)
                setFitVersion((v) => v + 1)
              }}
            >
              <Route />
            </Button>
          </div>
          <Card className="record-control">
            <CardHeader>
              <div className="record-heading">
                <CardTitle id="record-title">
                  {active
                    ? "Recording your ride"
                    : recording.ride
                      ? "Ride saved"
                      : "Ready to ride?"}
                </CardTitle>
                {active && (
                  <Badge variant="secondary">
                    <CircleDot data-icon="inline-start" />
                    REC
                  </Badge>
                )}
              </div>
              <CardDescription>
                {active
                  ? live.status === "live"
                    ? "Capturing Pi GPS. The road path updates as estimates arrive."
                    : "Waiting for GPS. Valid points will appear automatically."
                  : recording.ride
                    ? "Saved on your Mac. Start a new ride whenever you’re ready."
                    : "Press Start. Your Pi supplies the points as you ride."}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="record-metrics">
                <div>
                  <dt>Time</dt>
                  <dd>{elapsedText(seconds)}</dd>
                </div>
                <div>
                  <dt>GPS points</dt>
                  <dd>{recording.trail.raw.length}</dd>
                </div>
                <div>
                  <dt>Estimates</dt>
                  <dd>{recording.trail.matched.length}</dd>
                </div>
              </dl>
              {recording.error && (
                <Alert variant="destructive">
                  <AlertTitle>Recording connection</AlertTitle>
                  <AlertDescription>{recording.error}</AlertDescription>
                </Alert>
              )}
            </CardContent>
            <CardFooter>
              <Button
                size="map"
                className="w-full"
                disabled={recording.busy || !recording.ready}
                onClick={() =>
                  void (active ? recording.stop() : recording.start())
                }
              >
                {active ? (
                  <Square data-icon="inline-start" />
                ) : (
                  <CircleDot data-icon="inline-start" />
                )}
                {recording.busy
                  ? "Saving…"
                  : !recording.ready
                    ? "Connecting…"
                    : active
                      ? "Stop & save"
                      : "Start recording"}
              </Button>
            </CardFooter>
          </Card>
        </section>
      </div>
    </main>
  )
}
