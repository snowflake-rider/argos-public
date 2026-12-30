import { useCallback, useEffect, useRef, useState, type RefObject } from "react"
import {
  CircleDot,
  LocateFixed,
  Pause,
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
import { recordFitOptions } from "@/lib/record-map"
import type { useLiveGps } from "@/hooks/use-live-gps"
import type { useRide } from "@/hooks/use-ride"
import type { Sensor } from "@/hooks/use-sensors"
import { RiderDistance } from "@/components/rider-distance"
import "leaflet/dist/leaflet.css"

type Props = {
  riderName: string
  showTrail: boolean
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
  topBar,
  card,
}: Pick<Props, "live" | "recording"> & {
  following: boolean
  stopFollowing: () => void
  fitVersion: number
  focus: LivePoint[] | null
  topBar: RefObject<HTMLDivElement | null>
  card: RefObject<HTMLDivElement | null>
}) {
  const map = useMap()
  const pointsRef = useRef(recording.trail.raw)
  const fit = useCallback(
    (points: LivePoint[], showNames: boolean, maxZoom = 17) => {
      const bounds = map.getContainer().getBoundingClientRect()
      if (!points.length || !bounds.width || !bounds.height) return
      const top = topBar.current?.getBoundingClientRect().bottom ?? bounds.top
      const bottom = card.current?.getBoundingClientRect().top ?? bounds.bottom
      const options = recordFitOptions(
        bounds.width,
        bounds.height,
        Math.max(0, top - bounds.top),
        Math.max(0, bounds.bottom - bottom),
        showNames
      )
      map.fitBounds(latLngBounds(points.map((p) => [p.lat, p.lng])), {
        ...options,
        maxZoom,
      })
    },
    [map, topBar, card]
  )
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
      fit([live.point], true, Math.max(map.getZoom(), 17))
  }, [map, fit, following, live.point])
  useEffect(() => {
    if (focus) fit(focus, true)
  }, [fit, focus])
  useEffect(() => {
    if (fitVersion) fit(pointsRef.current, false)
  }, [fit, fitVersion])
  return null
}

export default function RecordView({
  riderName,
  showTrail,
  live,
  recording,
  uwb,
  teammate,
}: Props) {
  const [following, setFollowing] = useState(true)
  const [fitVersion, setFitVersion] = useState(0)
  const [focus, setFocus] = useState<LivePoint[] | null>(null)
  const topBar = useRef<HTMLDivElement>(null)
  const card = useRef<HTMLDivElement>(null)
  const active = recording.ride?.status === "recording"
  const paused = recording.ride?.status === "paused"
  const canFinish = active || paused
  const unavailable = !recording.ready && Boolean(recording.error)
  // Only the Mac knows how much time was spent paused on the iPhone.
  const seconds = recording.ride?.elapsed_s ?? 0
  let title = "Ready to ride?"
  let description = "Press Start. Your Pi supplies the points as you ride."
  if (unavailable) {
    title = "Recording unavailable"
    description = recording.error
  } else if (paused) {
    title = "Ride paused"
    description = "Resume on your iPhone, or finish and save here."
  } else if (active) {
    title = "Recording your ride"
    description =
      live.status === "live"
        ? "Capturing Pi GPS. The road path updates as estimates arrive."
        : "Waiting for the next GPS point."
  } else if (recording.ride) {
    title = "Ride saved"
    description = "Saved on your Mac. Start a new ride whenever you’re ready."
  }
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
              topBar={topBar}
              card={card}
              live={live}
              recording={recording}
              focus={focus}
              following={following}
              stopFollowing={() => setFollowing(false)}
              fitVersion={fitVersion}
            />
            {showTrail && <TrailLayer trail={recording.trail} />}
            <LiveMarker point={live.point} name={riderName} />
            <TeammateMarker member={teammate} direction="right" />
          </MapContainer>
          <div ref={topBar} className="explorer-topbar">
            <div className="explorer-status">
              <Badge variant="map">
                <Satellite data-icon="inline-start" />
                <span role="status">{liveStatusText[live.status]}</span>
              </Badge>
              <RiderDistance teammate={teammate} uwb={uwb} />
            </div>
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
              disabled={
                !recording.ready ||
                recording.loadingTrail ||
                !recording.trail.raw.length
              }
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
          <Card ref={card} className="record-control">
            <CardHeader>
              <div className="record-heading">
                <CardTitle id="record-title">{title}</CardTitle>
                {canFinish && !unavailable && (
                  <Badge variant="secondary">
                    {paused ? (
                      <Pause data-icon="inline-start" />
                    ) : (
                      <CircleDot data-icon="inline-start" />
                    )}
                    {paused ? "Paused" : "REC"}
                  </Badge>
                )}
              </div>
              <CardDescription
                role="status"
                className={
                  !unavailable && !recording.loadingTrail
                    ? "record-tip"
                    : undefined
                }
              >
                {recording.loadingTrail && !unavailable
                  ? "Loading ride points…"
                  : description}
              </CardDescription>
            </CardHeader>
            <CardContent hidden={unavailable}>
              <dl className="record-metrics" aria-busy={recording.loadingTrail}>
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
              {!unavailable && recording.error && (
                <Alert variant="destructive">
                  <AlertTitle>Recording connection</AlertTitle>
                  <AlertDescription>{recording.error}</AlertDescription>
                </Alert>
              )}
            </CardContent>
            <CardFooter hidden={unavailable}>
              <Button
                size="map"
                className="w-full"
                disabled={recording.busy || !recording.ready}
                onClick={() =>
                  void (canFinish ? recording.stop() : recording.start())
                }
              >
                {canFinish ? (
                  <Square data-icon="inline-start" />
                ) : (
                  <CircleDot data-icon="inline-start" />
                )}
                {recording.busy
                  ? "Saving…"
                  : !recording.ready
                    ? "Connecting…"
                    : paused
                      ? "Finish & save"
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
