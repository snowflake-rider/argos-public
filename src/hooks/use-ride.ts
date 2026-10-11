import { useCallback, useEffect, useRef, useState } from "react"
import { mergePoints, type Ride, type RidePage, type Trail } from "@/lib/ride"

export function useRide() {
  const [ride, setRide] = useState<Ride | null>(null)
  const [trail, setTrail] = useState<Trail>({ raw: [], matched: [] })
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const revision = useRef(0)
  const cursor = useRef("")
  const rideId = useRef<string | null>(null)
  const startId = useRef<string | null>(null)
  const pending = useRef(false)
  const refresh = useRef<() => void>(() => {})

  useEffect(() => {
    let disposed = false
    let terminal = false
    let controller: AbortController | null = null
    let timer = 0
    async function poll() {
      if (
        disposed ||
        terminal ||
        controller ||
        document.hidden ||
        pending.current
      )
        return
      controller = new AbortController()
      const current = revision.current
      const startedAt = performance.now()
      const timeout = window.setTimeout(() => controller?.abort(), 9000)
      let delay = 1000
      try {
        const response = await fetch(
          `/api/ride${cursor.current ? `?cursor=${encodeURIComponent(cursor.current)}` : ""}`,
          {
            signal: controller.signal,
            cache: "no-store",
          }
        )
        if (disposed || current !== revision.current) return
        if (!response.ok) {
          terminal = response.status === 401 || response.status === 403
          throw new Error(
            response.status === 401
              ? "Sign in again to control your ride. Recording remains on the Mac."
              : response.status === 403
                ? "A registered rider with an assigned Pi is required."
                : "Ride connection interrupted. Reconnecting…"
          )
        }
        const page: RidePage = await response.json()
        if (disposed || current !== revision.current) return
        const reset = page.reset || rideId.current !== (page.ride?.id ?? null)
        rideId.current = page.ride?.id ?? null
        cursor.current = page.cursor
        setRide(page.ride)
        setTrail((old) => ({
          raw: mergePoints(
            reset ? [] : old.raw,
            page.raw,
            page.window_start_ms
          ),
          matched: mergePoints(
            reset ? [] : old.matched,
            page.matched,
            page.window_start_ms
          ),
        }))
        setReady(true)
        setError("")
        if (page.more) delay = 50
      } catch (reason) {
        if (!disposed && current === revision.current)
          setError(
            reason instanceof Error
              ? reason.message
              : "Could not load your ride."
          )
      } finally {
        window.clearTimeout(timeout)
        controller = null
        if (!disposed) timer = window.setTimeout(() => void poll(), Math.max(50, delay - (performance.now() - startedAt)))
      }
    }
    const wake = () => {
      if (!document.hidden) {
        window.clearTimeout(timer)
        void poll()
      }
    }
    refresh.current = wake
    void poll()
    document.addEventListener("visibilitychange", wake)
    return () => {
      disposed = true
      window.clearTimeout(timer)
      controller?.abort()
      document.removeEventListener("visibilitychange", wake)
    }
  }, [])

  const change = useCallback(async (action: "start" | "stop") => {
    if (pending.current) return
    const id =
      action === "start"
        ? (startId.current ??= crypto.randomUUID())
        : rideId.current
    if (!id) return
    pending.current = true
    revision.current++
    setBusy(true)
    setError("")
    try {
      const response = await fetch("/api/ride", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, id }),
        signal: AbortSignal.timeout(10000),
      })
      const result: { ride?: Ride; error?: string } = await response.json()
      if (!response.ok || !result.ride)
        throw new Error(
          result.error || "Could not update your ride. Try again."
        )
      if (rideId.current !== result.ride.id) {
        setTrail({ raw: [], matched: [] })
        cursor.current = ""
      }
      rideId.current = result.ride.id
      setRide(result.ride)
      startId.current = null
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not update your ride. Try again."
      )
    } finally {
      pending.current = false
      setBusy(false)
      refresh.current()
    }
  }, [])
  return {
    ride,
    trail,
    ready,
    busy,
    error,
    start: () => change("start"),
    stop: () => change("stop"),
  }
}
