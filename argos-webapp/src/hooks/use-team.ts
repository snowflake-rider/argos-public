import { useEffect, useState } from "react"
import { currentLiveStatus, type LiveStatus } from "@/lib/live-gps"
import type { TeamSnapshot, Teammate } from "@/lib/team"

export function useTeam() {
  const [reading, setReading] = useState<{
    data: TeamSnapshot
    polledAt: number
  } | null>(null)
  const [failure, setFailure] = useState<LiveStatus | null>("connecting")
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
        const response = await fetch("/api/team", {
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
          if (terminal) setReading(null)
          setFailure(status)
          return
        }
        const data: TeamSnapshot = await response.json()
        if (!disposed) {
          setReading({ data, polledAt: startedAt })
          setFailure(null)
          setNow(performance.now())
        }
      } catch {
        if (!disposed) setFailure("unavailable")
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
  const members: Teammate[] = (reading?.data.members ?? []).map(
    ({ gps, ...member }) => {
      const status =
        failure ?? (gps ? currentLiveStatus(gps, elapsed) : "unavailable")
      return {
        ...member,
        status,
        point: status === "live" ? (gps?.point ?? null) : null,
        receivedAt: gps?.received_at_ms ?? null,
      }
    }
  )
  return { team: reading?.data.team ?? null, members, failure }
}
