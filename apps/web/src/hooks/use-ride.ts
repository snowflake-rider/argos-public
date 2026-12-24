import { useCallback, useEffect, useRef, useState } from "react"
import { errorMessage, fetchAsUser } from "../lib/auth.ts"
import {
  applyPage,
  finishCommand,
  retryCommand,
  rideFailure,
  restoreChange,
  saveChange,
  validRide,
  validRidePage,
  type UnconfirmedChange,
  type Ride,
  type RideFailure,
  type RidePage,
  type RideState,
} from "@/lib/ride"

const empty: RideState = {
  ride: null,
  trail: { raw: [], matched: [] },
  loadingTrail: false,
}

export function useRide(version: string) {
  const [{ ride, trail, loadingTrail }, setState] = useState(empty)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const cursor = useRef("")
  const [unconfirmed, setUnconfirmed] = useState<UnconfirmedChange | null>(null)
  const retry = retryCommand(unconfirmed, ride)
  const restoring = useRef(true)
  const pending = useRef(false)
  const blocked = useRef(false)
  const reading = useRef<AbortController | null>(null)
  const refresh = useRef<(() => void) | null>(null)

  const reset = useCallback(
    ({ stopPolling, discardChange }: RideFailure) => {
      blocked.current = stopPolling
      cursor.current = ""
      if (discardChange) saveChange(version, null)
      setUnconfirmed(null)
      setState(empty)
      setReady(false)
    },
    [version]
  )

  useEffect(() => {
    if (ready && !busy && !retry) saveChange(version, null)
  }, [ready, busy, retry, version])

  useEffect(() => {
    let timer = 0
    async function poll() {
      if (
        blocked.current ||
        reading.current ||
        document.hidden ||
        pending.current
      )
        return
      const controller = new AbortController()
      reading.current = controller
      const startedAt = performance.now()
      const timeout = window.setTimeout(() => controller.abort(), 9000)
      const after = cursor.current
      let delay = 1000
      try {
        const response = await fetchAsUser(
          `/api/ride${after ? `?cursor=${encodeURIComponent(after)}` : ""}`,
          { signal: controller.signal, cache: "no-store" }
        )
        if (reading.current !== controller) return
        if (!response.ok) {
          if (after && [400, 404, 409].includes(response.status)) {
            // Once a cursor expires, retry without it. A failing full read
            // follows the normal error path instead of looping rapidly.
            cursor.current = ""
            setReady(false)
            delay = 50
            return
          }
          const failure = rideFailure(response.status, "read")
          if (failure) {
            const message = await errorMessage(
              response,
              "Ride recording is unavailable."
            )
            if (reading.current !== controller) return
            reset(failure)
            setError(message)
            return
          }
          throw new Error()
        }
        const page: RidePage = await response.json()
        if (reading.current !== controller) return
        if (!validRidePage(page, after)) throw new Error("Invalid ride page")
        if (restoring.current) {
          restoring.current = false
          setUnconfirmed(restoreChange(version, page.ride))
        } else {
          setUnconfirmed((old) => (retryCommand(old, page.ride) ? old : null))
        }
        cursor.current = page.cursor
        setState((current) => applyPage(current, page, Boolean(after)))
        setReady(true)
        setError("")
        if (page.more) delay = 50
      } catch {
        if (reading.current === controller)
          setError("Ride connection interrupted. Reconnecting…")
      } finally {
        window.clearTimeout(timeout)
        if (reading.current === controller) {
          reading.current = null
          if (!blocked.current)
            timer = window.setTimeout(
              () => void poll(),
              Math.max(50, delay - (performance.now() - startedAt))
            )
        }
      }
    }
    const wake = () => {
      window.clearTimeout(timer)
      if (document.hidden) {
        reading.current?.abort()
        reading.current = null
        setReady(false)
      } else void poll()
    }
    refresh.current = wake
    void poll()
    document.addEventListener("visibilitychange", wake)
    return () => {
      window.clearTimeout(timer)
      reading.current?.abort()
      reading.current = null
      refresh.current = null
      document.removeEventListener("visibilitychange", wake)
    }
  }, [reset, version])

  async function change(action: "start" | "stop") {
    if (!ready || blocked.current || pending.current || document.hidden) return
    const finish = finishCommand(ride)
    if ((action === "stop") !== Boolean(finish)) return
    // A retry uses the same Start key or Finish revision. A changed ride
    // clears the warning even if a previous reply was lost in transit.
    const command = retry ??
      finish ?? { action: "start" as const, id: crypto.randomUUID() }
    saveChange(version, { before: ride, command })
    setUnconfirmed(null)
    pending.current = true
    reading.current?.abort()
    reading.current = null
    setBusy(true)
    setError("")
    try {
      const response = await fetchAsUser("/api/ride", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(command),
        signal: AbortSignal.timeout(10000),
      })
      const result: { ride?: Ride; error?: string } = await response
        .json()
        .catch(() => ({}))
      if (!refresh.current) return
      const failure = rideFailure(response.status, retry ? "retry" : "write")
      if (failure) {
        reset(failure)
        setError(
          typeof result?.error === "string"
            ? result.error
            : failure.stopPolling
              ? "Ride recording is unavailable."
              : "Your ride changed. Refreshing…"
        )
        return
      }
      if (!response.ok || !result?.ride || !validRide(result.ride)) {
        setUnconfirmed({ before: ride, command })
        return
      }
      cursor.current = ""
      setState({
        ride: result.ride,
        loadingTrail: ride?.id === result.ride.id && loadingTrail,
        trail: ride?.id === result.ride.id ? trail : empty.trail,
      })
    } catch {
      if (refresh.current) setUnconfirmed({ before: ride, command })
    } finally {
      pending.current = false
      setBusy(false)
      refresh.current?.()
    }
  }
  return {
    ride,
    trail,
    loadingTrail,
    ready,
    busy,
    error:
      error ||
      (retry
        ? `Could not confirm ${retry.action === "start" ? "Start" : "Finish"}. Try again.`
        : ""),
    start: () => change("start"),
    stop: () => change("stop"),
  }
}
