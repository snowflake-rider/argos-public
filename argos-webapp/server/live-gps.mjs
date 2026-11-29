import express from "express"
import { isSignedIn, readSession } from "./session.mjs"

function endpointFor(baseUrl) {
  try {
    const url = new URL(baseUrl)
    if (
      url.protocol !== "https:" ||
      url.username ||
      url.password ||
      url.pathname !== "/" ||
      url.search ||
      url.hash
    )
      return null
    return new URL("/v1/gps/live", url)
  } catch {
    return null
  }
}

export function liveResult(data) {
  const devices = { 1: "pi0805", 2: "pi2304" }
  if (
    !devices[data?.rider_id] ||
    devices[data.rider_id] !== data.device ||
    !["live", "no_fix", "stale", "waiting", "offline"].includes(data.status) ||
    data.stale_after_ms !== 5000 ||
    (data.received_at_ms !== null &&
      (!Number.isFinite(data.received_at_ms) || data.received_at_ms <= 0)) ||
    (data.age_seconds !== null &&
      (!Number.isFinite(data.age_seconds) || data.age_seconds < 0))
  )
    throw new Error("Invalid GPS status")
  let point = null
  if (data.status === "live") {
    const p = data.point
    if (
      !p ||
      ![p.lat, p.lng, p.recorded_at_ms].every(Number.isFinite) ||
      Math.abs(p.lat) > 90 ||
      Math.abs(p.lng) > 180 ||
      p.recorded_at_ms <= 0 ||
      data.received_at_ms === null ||
      data.age_seconds === null ||
      data.age_seconds >= 5
    )
      throw new Error("Invalid GPS point")
    point = { lat: p.lat, lng: p.lng, recorded_at_ms: p.recorded_at_ms }
  } else if (data.point !== null) throw new Error("Unexpected GPS point")
  return {
    rider_id: data.rider_id,
    device: data.device,
    status: data.status,
    point,
    received_at_ms: data.received_at_ms,
    age_seconds: data.age_seconds,
    stale_after_ms: data.stale_after_ms,
  }
}

async function boundedJson(response) {
  const reader = response.body.getReader()
  const chunks = []
  let size = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > 16_384) throw new Error("Oversized GPS response")
      chunks.push(value)
    }
    return JSON.parse(Buffer.concat(chunks).toString("utf8"))
  } finally {
    await reader.cancel()
  }
}

export function createLiveGps({
  baseUrl,
  token,
  secret,
  secure = false,
  request = fetch,
  timeoutMs = 4000,
}) {
  const router = express.Router()
  const endpoint = endpointFor(baseUrl)
  const unavailable = (res) =>
    res.status(503).json({ error: "GPS feed unavailable. Reconnecting…" })
  router.use((_req, res, next) => {
    res.set("Cache-Control", "private, no-store")
    res.set("X-Content-Type-Options", "nosniff")
    next()
  })
  router.get("/", async (req, res) => {
    if (typeof secret !== "string" || secret.length < 32)
      return unavailable(res)
    const session = await readSession(req, res, { secret, secure })
    if (!isSignedIn(session))
      return res.status(401).json({ error: "Sign in again to see live GPS." })
    if (Object.keys(req.query).length)
      return res.status(400).json({ error: "GPS uses your assigned Pi." })
    if (!endpoint || typeof token !== "string" || token.length < 32)
      return unavailable(res)
    try {
      const response = await request(endpoint, {
        method: "GET",
        redirect: "error",
        cache: "no-store",
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
          "X-Argos-User-Email": session.user.email,
        },
        signal: AbortSignal.timeout(timeoutMs),
      })
      if (!response.ok) {
        await response.body?.cancel()
        if (response.status === 403)
          return res.status(403).json({
            error:
              "Live GPS is available to registered riders with an assigned Pi.",
          })
        return unavailable(res)
      }
      return res.json(liveResult(await boundedJson(response)))
    } catch {
      return unavailable(res)
    }
  })
  router.all("/", (_req, res) =>
    res
      .set("Allow", "GET, HEAD")
      .status(405)
      .json({ error: "Method not allowed." })
  )
  router.use((_req, res) => res.status(404).json({ error: "Not found" }))
  router.use((_error, _req, res, _next) => unavailable(res))
  return { router }
}
