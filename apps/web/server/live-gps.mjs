import express from "express"
import { isSignedIn, readSession } from "./session.mjs"
import { apiEndpoint, boundedJson } from "./upstream.mjs"

const riders = [
  { email: "rider1@example.com", profile: { rider_id: 1, name: "KHS", device: "pi0805" } },
  { email: "rider2@example.com", profile: { rider_id: 2, name: "LJH", device: "pi2305" } },
]
const staleAfterMs = 5000
const maxGpsBytes = 16_384

export function registeredRider(email) {
  const normalized = email.trim().toLowerCase()
  return riders.find((rider) => rider.email === normalized)
}

function timestamp(value) {
  if (value === null) return null
  const ms = Date.parse(value)
  if (typeof value !== "string" || !value.endsWith("Z") || !Number.isFinite(ms))
    throw new Error("Invalid GPS timestamp")
  return ms
}

export function liveResult(data, rider, now = Date.now()) {
  if (
    data?.user_id !== rider.rider_id || data.device !== rider.device ||
    typeof data.has_fix !== "boolean" || typeof data.stale !== "boolean" ||
    (data.age_seconds !== null && !Number.isFinite(data.age_seconds))
  )
    throw new Error("Invalid GPS status")
  const snapshot = {
    rider_id: rider.rider_id,
    device: rider.device,
    status: "waiting",
    point: null,
    received_at_ms: null,
    age_seconds: null,
    stale_after_ms: staleAfterMs,
  }
  const p = data.point
  if (p === null) {
    if (data.has_fix || !data.stale || data.age_seconds !== null)
      throw new Error("Invalid empty GPS report")
    return snapshot
  }

  const recorded = timestamp(p.recorded_at)
  const received = timestamp(p.received_at)
  snapshot.received_at_ms = received
  snapshot.status = "stale"
  if (received === null || received > now) return snapshot

  // An indoor no-fix report may have only a receipt time. A position always
  // requires both clocks, and the web window is shorter than the Mac's.
  let age = now - received
  if (recorded === null) {
    if (data.has_fix || data.age_seconds !== null) return snapshot
  } else {
    if (recorded > now || data.age_seconds === null || data.age_seconds < 0)
      return snapshot
    age = Math.max(age, now - recorded, data.age_seconds * 1000)
  }
  snapshot.age_seconds = age / 1000
  if (age >= staleAfterMs || (data.stale && recorded !== null)) return snapshot
  if (!data.has_fix || !Number.isInteger(p.fix_quality) || p.fix_quality < 1)
    return { ...snapshot, status: "no_fix" }

  const { latitude_deg: lat, longitude_deg: lng } = p
  if (!Number.isFinite(lat) || Math.abs(lat) > 90 ||
      !Number.isFinite(lng) || Math.abs(lng) > 180)
    throw new Error("Invalid GPS point")
  return { ...snapshot, status: "live", point: { lat, lng, recorded_at_ms: recorded } }
}

export function createLiveGps({
  baseUrl,
  token,
  secret,
  secure = false,
  request = fetch,
  timeoutMs = 4000,
  team = false,
}) {
  const router = express.Router()
  const endpoint = apiEndpoint(baseUrl, "gps/latest")
  const unavailable = (res) =>
    res.status(503).json({ error: team ? "Team GPS unavailable. Reconnecting…" : "GPS feed unavailable. Reconnecting…" })
  const forbidden = (res) =>
    res.status(403).json({ error: "An active rider with an assigned Pi is required." })

  async function latest(rider, method, signal) {
    const url = new URL(endpoint)
    url.searchParams.set("user_id", rider.profile.rider_id)
    url.searchParams.set("source", "pi")
    const response = await request(url, {
      method,
      redirect: "error",
      cache: "no-store",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/json",
        "X-Argos-User-Email": rider.email,
      },
      signal,
    })
    const ok = response.status === 200 &&
      response.headers.get("content-type")?.split(";")[0] === "application/json"
    if (!ok || method === "HEAD") await response.body?.cancel()
    if (response.status === 403) return null
    if (!ok) throw new Error("GPS unavailable")
    return response
  }

  router.use((_req, res, next) => {
    res.set("Cache-Control", "private, no-store")
    res.set("X-Content-Type-Options", "nosniff")
    next()
  })
  router.get("/", async (req, res) => {
    if (typeof secret !== "string" || secret.length < 32)
      return unavailable(res)
    const session = await readSession(req, res, { secret, secure })
    if (!isSignedIn(session, req))
      return res.status(401).json({ error: "Sign in again to see live GPS." })
    if (Object.keys(req.query).length)
      return res.status(400).json({ error: "GPS uses your assigned Pi." })
    const self = registeredRider(session.user.email)
    if (!self) return forbidden(res)
    if (!endpoint || typeof token !== "string" || token.length < 32)
      return unavailable(res)
    try {
      // The team endpoint checks the viewer first, without reading their
      // position. Both requests share a single timeout.
      const signal = AbortSignal.timeout(timeoutMs)
      const viewer = await latest(self, team ? "HEAD" : "GET", signal)
      if (!viewer) return forbidden(res)
      if (!team) return res.json(liveResult(await boundedJson(viewer, maxGpsBytes), self.profile))

      const partner = riders.find((rider) => rider !== self)
      const response = await latest(partner, "GET", signal)
      const gps = response ? liveResult(await boundedJson(response, maxGpsBytes), partner.profile) : null
      return res.json({
        team: { id: "argos-duo", name: "Argos Team" },
        self: self.profile,
        members: [{ ...partner.profile, gps }],
      })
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
