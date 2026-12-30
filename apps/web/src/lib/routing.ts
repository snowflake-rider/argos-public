import { errorMessage, fetchAsUser } from "./auth.ts"

export type Point = { lat: number; lng: number; label: string }
export type RouteStep = {
  name: string
  type: string
  // Older Mac endpoints did not pass on the OSRM travel mode.
  mode?: "cycling" | "pushing bike"
  modifier: string
  distance_m: number
  bearing: number
  exit: number
  location: [number, number]
}
export type BicycleRoute = {
  profile: "bicycle"
  source: "mac-osrm" | "pi0805"
  distance_m: number
  duration_s: number
  geometry: { type: "LineString"; coordinates: [number, number][] }
  waypoints: [number, number][]
  steps: RouteStep[]
}

export const examplePoints: [Point, Point] = [
  { lat: 37.650984, lng: 126.770795, label: "Ilsan Lake Park · Parking 4" },
  { lat: 37.657503, lng: 126.766874, label: "Hosu-ro · Janghang-dong" },
]

export function pointText(point: Point) {
  return `${point.lat.toFixed(6)}, ${point.lng.toFixed(6)}`
}

export function parsePoint(value: string): Point | null {
  const parts = value.split(",")
  if (parts.length !== 2 || parts.some((part) => !part.trim())) return null
  const [lat, lng] = parts.map(Number)
  if (
    !Number.isFinite(lat) ||
    !Number.isFinite(lng) ||
    Math.abs(lat) > 90 ||
    Math.abs(lng) > 180
  )
    return null
  return { lat, lng, label: "Custom location" }
}

export function routeDrafts(
  drafts: string[],
  points: [Point, Point],
  reverse = false
) {
  const order = reverse ? [1, 0] : [0, 1]
  const values = order.map((index) => drafts[index])
  const [a, b] = order.map((index) => {
    const parsed = parsePoint(drafts[index])
    return parsed && pointText(parsed) === pointText(points[index])
      ? points[index]
      : parsed
  })
  const endpoints: [Point, Point] | null = a && b ? [a, b] : null
  return { drafts: values, points: endpoints, invalid: [!a, !b] }
}

export function distanceText(metres: number) {
  return metres < 1000
    ? `${Math.max(0, Math.round(metres))} m`
    : `${(metres / 1000).toFixed(1)} km`
}

export function durationText(seconds: number) {
  const minutes = Math.max(1, Math.round(seconds / 60))
  return minutes < 60
    ? `${minutes} min`
    : `${Math.floor(minutes / 60)} hr${minutes % 60 ? ` ${minutes % 60} min` : ""}`
}

export function isRoundaboutExit(step: RouteStep) {
  return step.type === "exit roundabout" || step.type === "exit rotary"
}

export function routeModeText(steps: RouteStep[]) {
  if (steps.some((step) => step.mode === "pushing bike"))
    return "Includes walking"
  if (steps.some((step) => step.mode === undefined))
    return "Travel mode unavailable"
  return "Cycling"
}

export function instruction(step: RouteStep, previous?: RouteStep) {
  const turn = turnText(step)
  if (step.type === "arrive") return turn
  if (step.mode === "pushing bike")
    return previous?.mode === "pushing bike"
      ? `Keep walking your bike. ${turn}`
      : `Dismount and walk your bike. ${turn}`
  if (step.mode === "cycling" && previous?.mode === "pushing bike")
    return `Resume cycling. ${turn}`
  return turn
}

function turnText(step: RouteStep) {
  const road = step.name ? ` onto ${step.name}` : ""
  const direction = step.modifier.replaceAll("_", " ")
  if (step.type === "depart") {
    const compass = [
      "north",
      "northeast",
      "east",
      "southeast",
      "south",
      "southwest",
      "west",
      "northwest",
    ]
    return `Head ${compass[Math.round(step.bearing / 45) % 8]}${step.name ? ` on ${step.name}` : ""}`
  }
  if (step.type === "arrive") return "Arrive at your destination"
  if (isRoundaboutExit(step)) return `Exit the roundabout${road}`
  if (step.type === "roundabout" || step.type === "rotary")
    return step.exit
      ? `At the roundabout, take exit ${step.exit}${road}`
      : "Enter the roundabout"
  if (direction === "uturn") return `Make a U-turn${road}`
  if (step.type === "fork") return `Keep ${direction || "straight"}${road}`
  if (step.type === "merge")
    return `Merge${direction ? ` ${direction}` : ""}${road}`
  if (step.type === "on ramp" || step.type === "off ramp")
    return `Take the ramp${direction ? ` ${direction}` : ""}${road}`
  if (direction && direction !== "straight") return `Turn ${direction}${road}`
  return `Continue${step.name ? ` on ${step.name}` : " straight"}`
}

export class UnsupportedRoutePlanning extends Error {}

function validRoute(data: BicycleRoute) {
  const coordinate = (pair: number[]) =>
    Array.isArray(pair) &&
    pair.length === 2 &&
    pair.every(Number.isFinite) &&
    Math.abs(pair[0]) <= 180 &&
    Math.abs(pair[1]) <= 90
  return (
    data?.profile === "bicycle" &&
    Number.isFinite(data.duration_s) &&
    Number.isFinite(data.distance_m) &&
    Array.isArray(data.geometry?.coordinates) &&
    data.geometry.coordinates.length > 1 &&
    data.geometry.coordinates.every(coordinate) &&
    Array.isArray(data.steps) &&
    data.steps.length > 0 &&
    data.steps.every(
      (step) =>
        typeof step?.type === "string" &&
        (step.mode === undefined ||
          step.mode === "cycling" ||
          step.mode === "pushing bike") &&
        typeof step.name === "string" &&
        typeof step.modifier === "string" &&
        [step.bearing, step.distance_m, step.exit].every(
          (n) => Number.isFinite(n) && n >= 0
        ) &&
        coordinate(step.location)
    )
  )
}

export async function fetchRoute(
  points: [Point, Point],
  signal: AbortSignal
): Promise<BicycleRoute> {
  const [origin, destination] = points
  const query = new URLSearchParams({
    origin_lat: String(origin.lat),
    origin_lon: String(origin.lng),
    destination_lat: String(destination.lat),
    destination_lon: String(destination.lng),
  })
  const failure = "Could not calculate the route. Please try again."
  const response = await fetchAsUser(`/api/route?${query}`, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(18_000)]),
    cache: "no-store",
  })
  if ([404, 405, 501].includes(response.status))
    throw new UnsupportedRoutePlanning(
      await errorMessage(response, "Route planning is unavailable.")
    )
  if (!response.ok) throw new Error(await errorMessage(response, failure))
  const result = await response.json().catch(() => null)
  if (!validRoute(result)) throw new Error(failure)
  return result as BicycleRoute
}
