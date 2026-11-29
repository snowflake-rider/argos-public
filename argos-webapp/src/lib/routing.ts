export type Point = { lat: number; lng: number; label: string }
export type RouteStep = {
  name: string
  type: string
  modifier: string
  distance_m: number
  bearing: number
  exit: number
  location: [number, number]
}
export type BicycleRoute = {
  profile: "bicycle"
  source: "pi0805"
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

export function instruction(step: RouteStep) {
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
  const response = await fetch(`/api/route?${query}`, {
    signal,
    cache: "no-store",
  })
  const result = await response.json()
  if (!response.ok)
    throw new Error(
      result.error || "Could not calculate the route. Please try again."
    )
  return result as BicycleRoute
}
