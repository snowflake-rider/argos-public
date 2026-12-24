import { useEffect, useRef, useState } from "react"
import { errorMessage, fetchAsUser } from "../lib/auth.ts"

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

export function validSensorPanel(data: Snapshot) {
  return (
    typeof data?.device === "string" &&
    Array.isArray(data.sensors) &&
    data.sensors.every(
      (sensor) =>
        typeof sensor?.id === "string" &&
        typeof sensor.name === "string" &&
        typeof sensor.status === "string" &&
        typeof sensor.available === "boolean" &&
        Number.isFinite(sensor.stale_after_ms) &&
        sensor.stale_after_ms > 0 &&
        (sensor.age_ms === null ||
          (Number.isFinite(sensor.age_ms) && sensor.age_ms >= 0)) &&
        (sensor.value === null || Number.isFinite(sensor.value)) &&
        (sensor.unit === null || typeof sensor.unit === "string")
    )
  )
}

export function currentSensor(sensor: Sensor, elapsed: number): Sensor {
  if (
    sensor.available &&
    sensor.age_ms !== null &&
    sensor.age_ms + elapsed < sensor.stale_after_ms
  )
    return sensor
  return {
    ...sensor,
    available: false,
    value: null,
    status: sensor.available ? "No recent reading" : sensor.status,
  }
}

export function useSensors(enabled: boolean) {
  const [reading, setReading] = useState<{
    data: Snapshot
    startedAt: number
  } | null>(null)
  const [now, setNow] = useState(() => performance.now())
  const [error, setError] = useState("")
  const terminal = useRef(false)
  useEffect(() => {
    if (!enabled || terminal.current) return
    let disposed = false
    let pending: AbortController | null = null
    async function poll() {
      if (disposed || terminal.current || document.hidden) return
      setNow(performance.now())
      if (pending) return
      const controller = new AbortController()
      pending = controller
      const timeout = window.setTimeout(() => controller.abort(), 9000)
      const startedAt = performance.now()
      try {
        const response = await fetchAsUser("/api/sensors", {
          cache: "no-store",
          signal: controller.signal,
        })
        if (pending !== controller) return
        if (!response.ok) {
          if ([401, 403, 404, 405, 501].includes(response.status)) {
            const message = await errorMessage(
              response,
              "Sensor readings are unavailable."
            )
            if (pending !== controller) return
            terminal.current = true
            setReading(null)
            setError(message)
            return
          }
          throw new Error()
        }
        const data: Snapshot = await response.json()
        if (!validSensorPanel(data)) throw new Error()
        if (pending === controller) {
          setReading({ data, startedAt })
          setError("")
          setNow(performance.now())
        }
      } catch {
        if (pending === controller) {
          setReading(null)
          setError("Sensor connection unavailable.")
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
      if (!terminal.current) setError("")
    }
    const wake = () => (document.hidden ? pause() : void poll())
    document.addEventListener("visibilitychange", wake)
    return () => {
      disposed = true
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", wake)
      pause()
    }
  }, [enabled])
  // A radar reading can expire between polls or while a request is pending.
  useEffect(() => {
    if (!reading) return
    let next = Infinity
    for (const sensor of reading.data.sensors) {
      if (!sensor.available || sensor.age_ms === null) continue
      const expires = reading.startedAt + sensor.stale_after_ms - sensor.age_ms
      if (expires > now) next = Math.min(next, expires)
    }
    if (!Number.isFinite(next)) return
    const timer = window.setTimeout(
      () => setNow(performance.now()),
      Math.ceil(next - performance.now())
    )
    return () => window.clearTimeout(timer)
  }, [reading, now])
  const elapsed = reading ? Math.max(0, now - reading.startedAt) : 0
  const sensors = (reading?.data.sensors ?? []).map((sensor) =>
    currentSensor(sensor, elapsed)
  )
  return {
    sensors,
    device: reading?.data.device ?? "Your Pi",
    error,
    uwb: sensors.find((sensor) => sensor.id === "uwb") ?? null,
  }
}
