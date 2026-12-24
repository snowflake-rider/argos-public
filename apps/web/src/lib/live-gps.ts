export type LivePoint = { lat: number; lng: number; recorded_at_ms: number }
export type LiveSnapshot = {
  rider_id: number
  device: string
  status: "live" | "no_fix" | "stale" | "waiting" | "offline"
  point: LivePoint | null
  received_at_ms: number | null
  age_seconds: number | null
  stale_after_ms: number
}
export type LiveStatus =
  | LiveSnapshot["status"]
  | "connecting"
  | "unavailable"
  | "forbidden"
  | "expired"

export function validLiveSnapshot(data: LiveSnapshot) {
  return (
    typeof data?.device === "string" &&
    ["live", "no_fix", "stale", "waiting", "offline"].includes(data.status) &&
    Number.isFinite(data.stale_after_ms) &&
    data.stale_after_ms > 0 &&
    data.stale_after_ms <= 5000 &&
    (data.status !== "live" ||
      (data.point != null &&
        Number.isFinite(data.point.lat) &&
        Math.abs(data.point.lat) <= 90 &&
        Number.isFinite(data.point.lng) &&
        Math.abs(data.point.lng) <= 180))
  )
}

export function liveLifetimeMs(data: LiveSnapshot | null) {
  if (
    !data ||
    !validLiveSnapshot(data) ||
    (data.status !== "live" && data.status !== "no_fix") ||
    data.age_seconds === null ||
    !Number.isFinite(data.age_seconds) ||
    data.age_seconds < 0
  )
    return 0
  return Math.max(0, data.stale_after_ms - data.age_seconds * 1000)
}

export function currentLiveStatus(
  data: LiveSnapshot,
  elapsedMs: number
): LiveSnapshot["status"] {
  if (
    (data.status === "live" || data.status === "no_fix") &&
    elapsedMs >= liveLifetimeMs(data)
  )
    return "stale"
  return data.status
}

export const liveStatusText: Record<LiveStatus, string> = {
  connecting: "Connecting GPS…",
  live: "GPS live",
  no_fix: "Waiting for satellites",
  stale: "GPS signal delayed",
  waiting: "Waiting for Pi",
  offline: "Pi feed offline",
  unavailable: "Reconnecting GPS…",
  forbidden: "Rider access required",
  expired: "Sign in for live GPS",
}
