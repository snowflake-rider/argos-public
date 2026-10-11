import { useEffect, useState } from "react"

export type Sensor = {
  id: "gps" | "uwb" | "radar" | "lora"
  name: string
  available: boolean
  status: string
  value: number | null
  unit: string | null
  age_ms: number | null
  stale_after_ms: number
}
type Snapshot = {
  device: string
  observed_at_ms: number | null
  sensors: Sensor[]
}

export function useSensors() {
  const [reading, setReading] = useState<{
    data: Snapshot
    startedAt: number
  } | null>(null)
  const [now, setNow] = useState(() => performance.now())
  const [error, setError] = useState("")
  useEffect(() => {
    let disposed = false
    let terminal = false
    let pending: AbortController | null = null
    async function poll() {
      setNow(performance.now())
      if (disposed || pending || terminal || document.hidden) return
      pending = new AbortController()
      const timeout = window.setTimeout(() => pending?.abort(), 9000)
      const startedAt = performance.now()
      try {
        const response = await fetch("/api/sensors", {
          cache: "no-store",
          signal: pending.signal,
        })
        if (!response.ok) {
          terminal = response.status === 401 || response.status === 403
          throw new Error(
            terminal
              ? "Sign in with your registered rider account."
              : "Sensor connection unavailable."
          )
        }
        const data: Snapshot = await response.json()
        if (!disposed) {
          setReading({ data, startedAt })
          setError("")
          setNow(performance.now())
        }
      } catch (reason) {
        if (!disposed) {
          setReading(null)
          setError(
            reason instanceof Error
              ? reason.message
              : "Sensor connection unavailable."
          )
        }
      } finally {
        window.clearTimeout(timeout)
        pending = null
      }
    }
    void poll()
    const timer = window.setInterval(() => void poll(), 1000)
    const wake = () => {
      if (!document.hidden) void poll()
    }
    document.addEventListener("visibilitychange", wake)
    return () => {
      disposed = true
      window.clearInterval(timer)
      pending?.abort()
      document.removeEventListener("visibilitychange", wake)
    }
  }, [])
  const elapsed = reading ? Math.max(0, now - reading.startedAt) : 0
  const sensors = (reading?.data.sensors ?? []).map((sensor) => {
    const available =
      sensor.available &&
      sensor.age_ms !== null &&
      sensor.age_ms + elapsed < sensor.stale_after_ms
    return {
      ...sensor,
      available,
      value: available ? sensor.value : null,
      status: available || !sensor.available ? sensor.status : "Unavailable · no recent reading",
    }
  })
  return {
    sensors,
    device: reading?.data.device ?? "Your Pi",
    error,
    uwb: sensors.find((sensor) => sensor.id === "uwb") ?? null,
  }
}
