import { useEffect, useState } from "react"
import {
  currentLiveStatus,
  type LiveSnapshot,
  type LiveStatus,
} from "@/lib/live-gps"

type Reading = { data: LiveSnapshot; polledAt: number } | null

export function useLiveGps() {
  const [reading, setReading] = useState<Reading>(null)
  const [failure, setFailure] = useState<LiveStatus>("connecting")
  const [now, setNow] = useState(() => performance.now())
  useEffect(() => {
    let disposed = false
    let terminal = false
    let pending: AbortController | null = null
    async function poll() {
      setNow(performance.now())
      if (disposed || pending || terminal || document.hidden) return
      const controller = new AbortController()
      pending = controller
      const startedAt = performance.now()
      const timeout = window.setTimeout(() => controller.abort(), 5000)
      try {
        const response = await fetch("/api/gps/live", {
          signal: controller.signal,
          cache: "no-store",
        })
        if (disposed) return
        if (!response.ok) {
          const status =
            response.status === 401
              ? "expired"
              : response.status === 403
                ? "forbidden"
                : "unavailable"
          terminal = status === "expired" || status === "forbidden"
          setReading(null)
          setFailure(status)
          return
        }
        const data: LiveSnapshot = await response.json()
        if (!disposed) {
          // Include request travel time in freshness rather than rejuvenating an old fix.
          setReading({ data, polledAt: startedAt })
          setNow(performance.now())
        }
      } catch {
        if (!disposed) {
          setReading(null)
          setFailure("unavailable")
        }
      } finally {
        window.clearTimeout(timeout)
        pending = null
      }
    }
    void poll()
    const timer = window.setInterval(() => void poll(), 1000)
    const visibility = () => {
      if (!document.hidden) void poll()
    }
    document.addEventListener("visibilitychange", visibility)
    return () => {
      disposed = true
      window.clearInterval(timer)
      pending?.abort()
      document.removeEventListener("visibilitychange", visibility)
    }
  }, [])
  const elapsed = reading ? Math.max(0, now - reading.polledAt) : 0
  const status = reading ? currentLiveStatus(reading.data, elapsed) : failure
  return {
    status,
    point: status === "live" ? (reading?.data.point ?? null) : null,
    device: reading?.data.device ?? "Your Pi",
    receivedAt: reading?.data.received_at_ms ?? null,
    ageSeconds:
      reading?.data.age_seconds != null
        ? reading.data.age_seconds + elapsed / 1000
        : null,
  }
}
