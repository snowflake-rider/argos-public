import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import {
  ArrowDownUp,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Bike,
  ChevronUp,
  CircleArrowOutUpRight,
  CornerDownLeft,
  CornerDownRight,
  Flag,
  LocateFixed,
  MapPin,
  Plus,
  RotateCcw,
  Route,
  Satellite,
  TriangleAlert,
  UsersRound,
  X,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Separator } from "@/components/ui/separator"
import { Spinner } from "@/components/ui/spinner"
import { RouteMap } from "@/components/route-map"
import { GpsStatus } from "@/components/gps-status"
import { TrailLegend, UwbBadge } from "@/components/trail-layer"
import type { Trail } from "@/lib/ride"
import type { Teammate } from "@/lib/team"
import type { Sensor } from "@/hooks/use-sensors"
import type { useLiveGps } from "@/hooks/use-live-gps"
import { liveStatusText } from "@/lib/live-gps"
import {
  distanceText,
  durationText,
  examplePoints,
  fetchRoute,
  instruction,
  isRoundaboutExit,
  pointText,
  routeDrafts,
  routeModeText,
  UnsupportedRoutePlanning,
  type BicycleRoute,
  type Point,
  type RouteStep,
} from "@/lib/routing"

function TurnIcon({ step }: { step: RouteStep }) {
  if (isRoundaboutExit(step))
    return <CircleArrowOutUpRight aria-hidden="true" />
  if (step.type === "roundabout" || step.type === "rotary")
    return <RotateCcw aria-hidden="true" />
  const Icon =
    step.type === "arrive"
      ? Flag
      : step.modifier.includes("left")
        ? CornerDownLeft
        : step.modifier.includes("right")
          ? CornerDownRight
          : step.modifier === "uturn"
            ? RotateCcw
            : ArrowUp
  return <Icon aria-hidden="true" />
}

type Result = {
  key: string
  route: BicycleRoute | null
  error: string
  unsupported?: boolean
}

export default function RoutePlanner({
  live,
  trail,
  uwb,
  teammate,
}: {
  live: ReturnType<typeof useLiveGps>
  trail: Trail | null
  uwb: Sensor | null
  teammate: Teammate | null
}) {
  const [panelOpen, setPanelOpen] = useState(false)
  const panelHeading = useRef<HTMLHeadingElement>(null)
  const planButton = useRef<HTMLButtonElement>(null)
  const [points, setPoints] = useState<[Point, Point]>(examplePoints)
  const [drafts, setDrafts] = useState(examplePoints.map(pointText))
  const [invalid, setInvalid] = useState<boolean[]>([false, false])
  const [picking, setPicking] = useState<0 | 1 | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [fitVersion, setFitVersion] = useState(0)
  const [focus, setFocus] = useState<[number, number] | null>(null)
  const [selectedStep, setSelectedStep] = useState<number | null>(null)
  const [following, setFollowing] = useState(true)
  const stopFollowing = useCallback(() => setFollowing(false), [])
  const key = `${points.map(pointText).join(";")}:${attempt}`
  const route = result?.key === key ? result.route : null
  const travel = route ? routeModeText(route.steps) : "Cycling"
  const unsupported = result?.unsupported === true
  const error = unsupported || result?.key === key ? result.error : ""
  const loading = !unsupported && result?.key !== key

  useEffect(() => {
    if (panelOpen) panelHeading.current?.focus({ preventScroll: true })
  }, [panelOpen])

  function closePanel() {
    setPanelOpen(false)
    planButton.current?.focus({ preventScroll: true })
  }

  useEffect(() => {
    if (unsupported) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      fetchRoute(points, controller.signal)
        .then((route) => {
          if (!controller.signal.aborted) setResult({ key, route, error: "" })
        })
        .catch((reason) => {
          if (!controller.signal.aborted)
            setResult({
              key,
              route: null,
              unsupported: reason instanceof UnsupportedRoutePlanning,
              error:
                reason instanceof Error
                  ? reason.message
                  : "Could not calculate this route.",
            })
        })
    }, 400)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [points, key, unsupported])

  const movePoint = useCallback(
    (index: 0 | 1, point: Point) => {
      setFollowing(false)
      setPoints((current) =>
        index === 0 ? [point, current[1]] : [current[0], point]
      )
      setDrafts((current) =>
        current.map((value, i) => (i === index ? pointText(point) : value))
      )
      setInvalid((current) =>
        current.map((value, i) => (i === index ? false : value))
      )
      setPicking(null)
      setSelectedStep(null)
      setFocus(null)
      if (picking !== null) setPanelOpen(true)
    },
    [picking]
  )

  function applyDrafts(reverse = false) {
    const next = routeDrafts(drafts, points, reverse)
    setDrafts(next.drafts)
    setInvalid(next.invalid)
    if (!next.points) return
    setFollowing(false)
    setPoints(next.points)
    setPicking(null)
    setFocus(null)
    setSelectedStep(null)
    setAttempt((current) => current + 1)
    if (!reverse) closePanel()
  }

  function calculate(event: FormEvent) {
    event.preventDefault()
    applyDrafts()
  }

  function reset() {
    setFollowing(false)
    setPoints(examplePoints)
    setDrafts(examplePoints.map(pointText))
    setInvalid([false, false])
    setPicking(null)
    setFocus(null)
    setSelectedStep(null)
    setAttempt((current) => current + 1)
    setFitVersion((current) => current + 1)
  }

  return (
    <main className="route-explorer" aria-label="Routes">
      <div className="planner-workspace">
        <aside
          id="route-planning-panel"
          className="planner-panel"
          aria-label="Route planning controls"
          hidden={!panelOpen}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault()
              closePanel()
            }
          }}
        >
          <div className="planner-intro">
            <div className="flex items-center justify-between gap-3">
              <h1 id="planner-title" ref={panelHeading} tabIndex={-1}>
                Plan your ride.
              </h1>
              <Button
                variant="ghost"
                size="icon"
                aria-label="Close route planner"
                onClick={closePanel}
              >
                <X />
              </Button>
            </div>
            <p className="planner-description">
              A good ride starts with a little curiosity.
            </p>
          </div>

          <section className="planner-live" aria-label="Live Pi GPS">
            <GpsStatus live={live} />
          </section>

          <form onSubmit={calculate} className="planner-form">
            <FieldGroup>
              {([0, 1] as const).map((index) => (
                <Field key={index} data-invalid={invalid[index]}>
                  <div className="flex items-center justify-between gap-2">
                    <FieldLabel htmlFor={`point-${index}`}>
                      <span className="point-letter" aria-hidden="true">
                        {index === 0 ? "A" : "B"}
                      </span>
                      {index === 0 ? "Starting point" : "Destination"}
                    </FieldLabel>
                    <Button
                      type="button"
                      variant={picking === index ? "secondary" : "ghost"}
                      size="sm"
                      aria-pressed={picking === index}
                      onClick={() => {
                        setFollowing(false)
                        setPicking(picking === index ? null : index)
                        setPanelOpen(false)
                        document
                          .getElementById("route-map-region")
                          ?.scrollIntoView({ block: "nearest" })
                      }}
                    >
                      <MapPin data-icon="inline-start" />
                      {picking === index ? "Cancel" : "Pick on map"}
                    </Button>
                  </div>
                  <Input
                    id={`point-${index}`}
                    aria-invalid={invalid[index]}
                    aria-describedby={`point-help-${index}`}
                    spellCheck={false}
                    value={drafts[index]}
                    onChange={(event) =>
                      setDrafts((current) =>
                        current.map((text, i) =>
                          i === index ? event.target.value : text
                        )
                      )
                    }
                  />
                  {invalid[index] ? (
                    <FieldError id={`point-help-${index}`}>
                      Use latitude, longitude. For example: 37.650984,
                      126.770795.
                    </FieldError>
                  ) : (
                    <FieldDescription id={`point-help-${index}`}>
                      {drafts[index] === pointText(points[index])
                        ? points[index].label
                        : "Latitude, longitude"}
                    </FieldDescription>
                  )}
                </Field>
              ))}
            </FieldGroup>
            <div className="flex gap-2">
              <Button
                className="flex-1"
                size="lg"
                type="submit"
                disabled={unsupported}
              >
                <Route data-icon="inline-start" />
                Plan route
              </Button>
              <Button
                variant="outline"
                size="lg"
                type="button"
                onClick={() => applyDrafts(true)}
                aria-label="Reverse start and destination"
              >
                <ArrowDownUp data-icon="inline-start" />
                Reverse
              </Button>
            </div>
            <p className="planner-hint">
              Drag the pins, pick on the map, or enter coordinates.
            </p>
          </form>

          <Separator />

          <section
            className="planner-result"
            aria-label="Calculated route"
            aria-busy={loading}
          >
            <div className="route-result-heading">
              <h2>Your route</h2>
              <Button variant="ghost" size="sm" onClick={reset}>
                <RotateCcw data-icon="inline-start" />
                Lake Park example
              </Button>
            </div>
            <div aria-live="polite" aria-atomic="true">
              {loading && (
                <p className="route-pending">
                  <Spinner />
                  Finding your bicycle route…
                </p>
              )}
              {route && (
                <div className="route-metrics">
                  <div>
                    <strong>{durationText(route.duration_s)}</strong>
                    <span>Estimated ride</span>
                  </div>
                  <div>
                    <strong>{distanceText(route.distance_m)}</strong>
                    <span>Total distance</span>
                  </div>
                </div>
              )}
            </div>
            {error && (
              <Alert variant="destructive">
                <TriangleAlert />
                <AlertTitle>Route unavailable</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
                {!unsupported && (
                  <Button
                    variant="outline"
                    onClick={() => setAttempt((current) => current + 1)}
                  >
                    Try again
                  </Button>
                )}
              </Alert>
            )}
            {route && (
              <>
                <div className="route-directions-heading">
                  <h3>Directions</h3>
                  <span>{route.steps.length} steps</span>
                </div>
                <ol className="route-directions">
                  {route.steps.map((step, index) => (
                    <li key={index}>
                      <button
                        type="button"
                        className="route-step"
                        aria-pressed={selectedStep === index}
                        onClick={() => {
                          setFollowing(false)
                          setSelectedStep(index)
                          setFocus([...step.location])
                          closePanel()
                          document
                            .getElementById("route-map-region")
                            ?.scrollIntoView({ block: "nearest" })
                        }}
                      >
                        <span className="route-step-icon">
                          <TurnIcon step={step} />
                        </span>
                        <span className="route-step-copy">
                          <span>
                            {instruction(step, route.steps[index - 1])}
                          </span>
                          {step.type !== "arrive" && (
                            <small>{distanceText(step.distance_m)}</small>
                          )}
                        </span>
                        <ArrowRight
                          className="route-step-arrow"
                          aria-hidden="true"
                        />
                      </button>
                    </li>
                  ))}
                </ol>
              </>
            )}
          </section>

          <footer className="planner-footer">
            <span>Pi GPS · Routing by OSRM on your Mac</span>
            <span>South Korea bicycle map</span>
          </footer>
        </aside>

        <section
          id="route-map-region"
          className="planner-map-region"
          aria-label="Route map"
        >
          <RouteMap
            trail={trail}
            points={points}
            route={route}
            picking={picking}
            onMove={movePoint}
            fitVersion={fitVersion}
            focus={focus}
            livePoint={live.point}
            teammate={teammate}
            following={following}
            onStopFollowing={stopFollowing}
          />
          <div className="explorer-topbar">
            <div className="flex gap-2">
              <Button
                variant="map"
                size="map"
                className="min-w-0 flex-1 justify-start"
                onClick={() => setPanelOpen(true)}
                aria-controls="route-planning-panel"
                aria-expanded={panelOpen}
              >
                <MapPin data-icon="inline-start" />
                <span className="truncate">Where to?</span>
              </Button>
              <Button
                ref={planButton}
                size="map"
                onClick={() => setPanelOpen((value) => !value)}
                aria-controls="route-planning-panel"
                aria-expanded={panelOpen}
              >
                <Plus data-icon="inline-start" />
                Plan
              </Button>
            </div>
            <div className="explorer-status">
              <Badge variant="map">
                <Bike data-icon="inline-start" />
                {travel}
              </Badge>
              <Badge variant="map">
                <Satellite data-icon="inline-start" />
                <span role="status">{liveStatusText[live.status]}</span>
              </Badge>
              <UwbBadge uwb={uwb} />
            </div>
            <TrailLegend />
          </div>
          <div className="explorer-map-actions">
            <Button
              variant={following && live.point ? "default" : "map"}
              size="map-icon"
              disabled={!live.point}
              aria-label="Follow my Pi"
              title="Follow my Pi"
              aria-pressed={following && Boolean(live.point)}
              onClick={() => {
                setFocus(null)
                setFollowing((value) => !value)
              }}
            >
              <LocateFixed />
            </Button>
            {teammate && (
              <Button
                variant="map"
                size="map-icon"
                disabled={!teammate.point}
                aria-label={`Locate ${teammate.name}`}
                title={`Locate ${teammate.name}`}
                onClick={() => {
                  if (!teammate.point) return
                  setFollowing(false)
                  setFocus([teammate.point.lng, teammate.point.lat])
                }}
              >
                <UsersRound />
              </Button>
            )}
            <Button
              variant="map"
              size="map-icon"
              aria-label="Fit route"
              title="Fit route"
              onClick={() => {
                setFollowing(false)
                setFocus(null)
                setSelectedStep(null)
                setFitVersion((current) => current + 1)
              }}
            >
              <Route />
            </Button>
          </div>
          {picking !== null && (
            <div className="map-pick-prompt" role="status">
              <MapPin className="size-4" aria-hidden="true" />
              <span>
                Tap the map to set your{" "}
                {picking === 0 ? "starting point" : "destination"}.
              </span>
              <Button
                size="icon"
                variant="ghost"
                aria-label="Cancel choosing a point"
                onClick={() => setPicking(null)}
              >
                <ArrowLeft />
              </Button>
            </div>
          )}
          {!panelOpen && picking === null && (
            <Button
              variant="route-preview"
              onClick={() => setPanelOpen(true)}
              aria-label="Open route details"
              aria-controls="route-planning-panel"
              aria-expanded={false}
            >
              <span className="route-preview-icon">
                <Bike />
              </span>
              <span className="route-preview-copy">
                <strong>
                  {points[0].label === examplePoints[0].label &&
                  points[1].label === examplePoints[1].label
                    ? "Lake Park ride"
                    : "Your cycling route"}
                </strong>
                <span>
                  {route
                    ? `${durationText(route.duration_s)} · ${distanceText(route.distance_m)} · ${travel}`
                    : loading
                      ? "Finding your bicycle route…"
                      : unsupported
                        ? "Route planning unavailable"
                        : "Tap to plan your ride"}
                </span>
              </span>
              <ChevronUp />
            </Button>
          )}
        </section>
      </div>
    </main>
  )
}
