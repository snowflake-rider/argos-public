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

export function currentLiveStatus(
  data: LiveSnapshot,
  elapsedMs: number
): LiveSnapshot["status"] {
  if (
    (data.status === "live" || data.status === "no_fix") &&
    (data.age_seconds === null ||
      data.age_seconds * 1000 + elapsedMs >= data.stale_after_ms)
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
