import type { LivePoint } from "@/lib/live-gps"

export type RawPoint = LivePoint & { id: string }
export type MatchedPoint = RawPoint & {
  segment: string
  index: number
  inferred: true
}
export type Ride = {
  id: string
  device: string
  status: "recording" | "saved"
  started_at_ms: number
  stopped_at_ms: number | null
  elapsed_s: number
}
export type Trail = { raw: RawPoint[]; matched: MatchedPoint[] }
export type RidePage = Trail & {
  ride: Ride | null
  cursor: string
  reset: boolean
  more: boolean
  window_start_ms: number
}

export function mergePoints<T extends RawPoint>(
  old: T[],
  incoming: T[],
  since: number
): T[] {
  if (!incoming.length && (!old.length || old[0].recorded_at_ms >= since))
    return old
  const points = new Map(
    old.filter((p) => p.recorded_at_ms >= since).map((p) => [p.id, p])
  )
  for (const point of incoming) points.set(point.id, point)
  return [...points.values()].sort(
    (a, b) => a.recorded_at_ms - b.recorded_at_ms
  )
}

export function elapsedText(seconds: number) {
  const value = Math.max(0, Math.floor(seconds))
  return `${Math.floor(value / 3600)
    .toString()
    .padStart(2, "0")}:${Math.floor((value / 60) % 60)
    .toString()
    .padStart(2, "0")}:${(value % 60).toString().padStart(2, "0")}`
}
