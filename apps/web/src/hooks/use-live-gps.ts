import { useEffect, useRef, useState } from "react"
import { fetchAsUser } from "../lib/auth.ts"
import {
  currentLiveStatus,
  liveLifetimeMs,
  validLiveSnapshot,
  type LiveSnapshot,
  type LiveStatus,
} from "@/lib/live-gps"

export function useGpsFeed<T>(
  path: "/api/gps/live" | "/api/team",
  fixes: (data: T) => (LiveSnapshot | null)[],
  enabled: boolean
) {
  const [reading, setReading] = useState<{
    data: T
    polledAt: number
    positions: (LiveSnapshot | null)[]
  } | null>(null)
  const [failure, setFailure] = useState<LiveStatus | null>("connecting")
  const [now, setNow] = useState(() => performance.now())
  const terminal = useRef(false)
  useEffect(() => {
    if (!enabled || terminal.current) return
    let pending: AbortController | null = null
    async function poll() {
      if (terminal.current || document.hidden) return
      setNow(performance.now())
      if (pending) return
      const controller = new AbortController()
      pending = controller
      const startedAt = performance.now()
      const timeout = window.setTimeout(() => controller.abort(), 5000)
      try {
        const response = await fetchAsUser(path, {
          signal: controller.signal,
          cache: "no-store",
        })
        if (pending !== controller) return
        if (!response.ok) {
          const status =
            response.status === 401
              ? "expired"
              : response.status === 403
                ? "forbidden"
                : "unavailable"
          terminal.current = status === "expired" || status === "forbidden"
          if (terminal.current || path === "/api/gps/live") setReading(null)
          setFailure(status)
          return
        }
        const data: T = await response.json()
        const positions = fixes(data)
        if (
          positions.some((point) => point !== null && !validLiveSnapshot(point))
        )
          throw new Error()
        if (pending === controller) {
          // Account for the time spent waiting for this response.
          setReading({ data, polledAt: startedAt, positions })
          setFailure(null)
          setNow(performance.now())
        }
      } catch {
        if (pending === controller) {
          if (path === "/api/gps/live") setReading(null)
          setFailure("unavailable")
        }
      } finally {
        window.clearTimeout(timeout)
        if (terminal.current) window.clearInterval(timer)
        if (pending === controller) pending = null
      }
    }
    const timer = window.setInterval(() => void poll(), 1000)
    void poll()
    function pause() {
      pending?.abort()
      pending = null
      setReading(null)
      if (!terminal.current) setFailure("connecting")
    }
    const visibility = () => (document.hidden ? pause() : void poll())
    document.addEventListener("visibilitychange", visibility)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", visibility)
      pause()
    }
  }, [enabled, path, fixes])

  // A fix can expire while the next one-second poll is still in flight.
  const deadlines = reading
    ? reading.positions.map((gps) => reading.polledAt + liveLifetimeMs(gps))
    : []
  const next = Math.min(...deadlines.filter((deadline) => deadline > now))
  useEffect(() => {
    if (!Number.isFinite(next)) return
    const timer = window.setTimeout(
      () => setNow(performance.now()),
      Math.ceil(next - performance.now())
    )
    return () => window.clearTimeout(timer)
  }, [next, now])

  const elapsed = reading ? Math.max(0, now - reading.polledAt) : 0
  return { data: reading?.data, elapsed, failure }
}

const ownFix = (gps: LiveSnapshot) => [gps]

export function useLiveGps(enabled: boolean) {
  const { data, failure, elapsed } = useGpsFeed(
    "/api/gps/live",
    ownFix,
    enabled
  )
  const status =
    failure ?? (data ? currentLiveStatus(data, elapsed) : "connecting")
  return {
    status,
    point: status === "live" ? (data?.point ?? null) : null,
    device: data?.device ?? "Your Pi",
    receivedAt: data?.received_at_ms ?? null,
    ageSeconds:
      data?.age_seconds != null ? data.age_seconds + elapsed / 1000 : null,
  }
}
