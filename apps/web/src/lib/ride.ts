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
  status: "recording" | "paused" | "saved"
  revision: number
  started_at_ms: number
  stopped_at_ms: number | null
  elapsed_s: number
}
export type Trail = { raw: RawPoint[]; matched: MatchedPoint[] }
export type RidePage = Trail & {
  device: string
  ride: Ride | null
  cursor: string
  reset: boolean
  more: boolean
  window_start_ms: number
}

export type RideState = {
  ride: Ride | null
  trail: Trail
  loadingTrail: boolean
}

type RideCommand =
  | { action: "start"; id: string }
  | { action: "stop"; id: string; revision: number }

export type UnconfirmedChange = { before: Ride | null; command: RideCommand }
export type RideFailure = { stopPolling: boolean; discardChange: boolean }

// An unavailable recorder cannot confirm whether a previous attempt reached
// the Mac. An explicit conflict or missing ride requires a fresh read.
export function rideFailure(
  status: number,
  request: "read" | "write" | "retry"
): RideFailure | null {
  if (request !== "read" && (status === 404 || status === 409))
    return { stopPolling: false, discardChange: true }
  if ([401, 403, 404, 405, 501].includes(status))
    return { stopPolling: true, discardChange: request === "write" }
  return null
}

export function retryCommand(
  change: UnconfirmedChange | null,
  ride: Ride | null
) {
  if (
    !change ||
    change.before?.id !== ride?.id ||
    change.before?.revision !== ride?.revision ||
    change.before?.status !== ride?.status
  )
    return null
  return change.command
}

export function finishCommand(ride: Ride | null): RideCommand | null {
  if (!ride || ride.status === "saved") return null
  return { action: "stop", id: ride.id, revision: ride.revision }
}

export function applyPage(
  previous: RideState,
  page: RidePage,
  paged: boolean
): RideState {
  const append =
    paged &&
    !page.reset &&
    page.ride !== null &&
    previous.ride?.id === page.ride.id &&
    previous.ride.revision === page.ride.revision
  const trail = append ? previous.trail : { raw: [], matched: [] }
  const raw = mergePoints(trail.raw, page.raw, page.window_start_ms)
  const matched = mergePoints(trail.matched, page.matched, page.window_start_ms)
  // Keep the memoized map layer intact on polls with no new measurements.
  return {
    ride: page.ride,
    loadingTrail: page.more,
    trail:
      raw === trail.raw && matched === trail.matched ? trail : { raw, matched },
  }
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
  for (const point of incoming)
    if (point.recorded_at_ms >= since) points.set(point.id, point)
  return [...points.values()].sort(
    (a, b) => a.recorded_at_ms - b.recorded_at_ms
  )
}

// The Mac starts a separate segment after a pause. While a segment is
// loading across pages, never draw a shortcut through its missing vertices.
export function matchedLines(matched: MatchedPoint[]) {
  const groups = new Map<string, MatchedPoint[]>()
  for (const point of matched) {
    const group = groups.get(point.segment) ?? []
    group.push(point)
    groups.set(point.segment, group)
  }
  const lines: { id: string; positions: [number, number][] }[] = []
  for (const group of groups.values()) {
    let previous: number | undefined
    for (const point of group.sort((a, b) => a.index - b.index)) {
      if (previous === undefined || point.index !== previous + 1)
        lines.push({ id: point.id, positions: [] })
      lines[lines.length - 1].positions.push([point.lat, point.lng])
      previous = point.index
    }
  }
  return lines.filter((line) => line.positions.length > 1)
}

export function elapsedText(seconds: number) {
  const value = Math.max(0, Math.floor(seconds))
  return `${Math.floor(value / 3600)
    .toString()
    .padStart(2, "0")}:${Math.floor((value / 60) % 60)
    .toString()
    .padStart(2, "0")}:${(value % 60).toString().padStart(2, "0")}`
}

// A temporary proxy or older deployment can return a different JSON shape.
// Check the fields the map and controls consume before updating React state.
export function validRide(ride: Ride) {
  return (
    typeof ride?.id === "string" &&
    ride.id.length > 0 &&
    ["recording", "paused", "saved"].includes(ride.status) &&
    Number.isInteger(ride.revision) &&
    ride.revision >= 0 &&
    Number.isFinite(ride.elapsed_s) &&
    ride.elapsed_s >= 0
  )
}

export function validRidePage(page: RidePage, after: string) {
  const point = (p: RawPoint) =>
    typeof p?.id === "string" &&
    Number.isFinite(p.recorded_at_ms) &&
    Number.isFinite(p.lat) &&
    Math.abs(p.lat) <= 90 &&
    Number.isFinite(p.lng) &&
    Math.abs(p.lng) <= 180
  return (
    Array.isArray(page?.raw) &&
    page.raw.every(point) &&
    Array.isArray(page.matched) &&
    page.matched.every(
      (p) =>
        point(p) && typeof p.segment === "string" && Number.isInteger(p.index)
    ) &&
    (page.ride === null
      ? !page.raw.length && !page.matched.length && !page.more
      : validRide(page.ride)) &&
    Number.isFinite(page.window_start_ms) &&
    typeof page.reset === "boolean" &&
    typeof page.more === "boolean" &&
    typeof page.cursor === "string" &&
    /^[A-Za-z0-9_-]{0,4608}$/.test(page.cursor) &&
    (!page.more || (page.cursor !== "" && page.cursor !== after))
  )
}

const changeKey = "argos.pendingRide"
const snapshot = (ride: Ride | null) =>
  ride && [ride.id, ride.revision, ride.status]

// Store a retry reference only. A reload must read the current ride first,
// and only a new button press can cause a second POST.
export function saveChange(version: string, change: UnconfirmedChange | null) {
  try {
    const storage = window.sessionStorage
    if (!change) storage.removeItem(changeKey)
    else
      storage.setItem(
        changeKey,
        JSON.stringify({
          version,
          before: snapshot(change.before),
          start: change.command.action === "start" ? change.command.id : null,
        })
      )
  } catch {
    // The in-memory warning and retry still work when storage is disabled.
  }
}

export function restoreChange(
  version: string,
  ride: Ride | null
): UnconfirmedChange | null {
  try {
    const value = window.sessionStorage.getItem(changeKey)
    if (!value) return null
    const pending = JSON.parse(value)
    if (
      pending?.version === version &&
      JSON.stringify(pending.before) === JSON.stringify(snapshot(ride))
    ) {
      const finish = finishCommand(ride)
      if (finish && pending.start === null)
        return { before: ride, command: finish }
      if (
        !finish &&
        typeof pending.start === "string" &&
        /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
          pending.start
        )
      )
        return { before: ride, command: { action: "start", id: pending.start } }
    }
  } catch {
    // Malformed or unavailable data cannot authorize a retry.
  }
  saveChange(version, null)
  return null
}
