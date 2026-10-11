import type { LivePoint } from "./live-gps.ts"

type UwbDistance = {
  available: boolean
  value: number | null
  unit: string | null
}

export type RiderDistance = { meters: number; source: "uwb" | "gps" }

function validPoint(point: LivePoint | null): point is LivePoint {
  return (
    point !== null &&
    Number.isFinite(point.lat) &&
    Math.abs(point.lat) <= 90 &&
    Number.isFinite(point.lng) &&
    Math.abs(point.lng) <= 180
  )
}

// Callers pass only fresh positions and sensor readings from the live hooks.
export function riderDistance(
  uwb: UwbDistance | null,
  self: LivePoint | null,
  partner: LivePoint | null
): RiderDistance | null {
  if (
    uwb?.available &&
    uwb.unit === "m" &&
    uwb.value !== null &&
    Number.isFinite(uwb.value) &&
    uwb.value >= 0
  )
    return { meters: uwb.value, source: "uwb" }

  if (!validPoint(self) || !validPoint(partner)) return null

  const radians = Math.PI / 180
  const latitudeDifference = (partner.lat - self.lat) * radians
  const longitudeDifference = (partner.lng - self.lng) * radians
  const haversine =
    Math.sin(latitudeDifference / 2) ** 2 +
    Math.cos(self.lat * radians) *
      Math.cos(partner.lat * radians) *
      Math.sin(longitudeDifference / 2) ** 2
  // Floating point rounding at antipodal positions can slightly exceed 1.
  const arc = 2 * Math.asin(Math.sqrt(Math.min(1, Math.max(0, haversine))))
  return { meters: 6_371_008.8 * arc, source: "gps" }
}
