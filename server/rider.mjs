import express from "express"
import { isSignedIn, readSession } from "./session.mjs"

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/
const coordinate = (p) => p && Number.isFinite(p.lat) && Math.abs(p.lat) <= 90 &&
  Number.isFinite(p.lng) && Math.abs(p.lng) <= 180 && Number.isFinite(p.recorded_at_ms) && p.recorded_at_ms > 0
const short = (s) => typeof s === "string" && s.length > 0 && s.length <= 512

function rideResult(ride) {
  if (ride === null) return null
  if (!uuid.test(ride?.id) || !["pi0805", "pi2304"].includes(ride.device) ||
      !["recording", "saved"].includes(ride.status) || !Number.isFinite(ride.started_at_ms) ||
      ride.started_at_ms <= 0 || !Number.isFinite(ride.elapsed_s) || ride.elapsed_s < 0 ||
      (ride.status === "recording" ? ride.stopped_at_ms !== null :
        !Number.isFinite(ride.stopped_at_ms) || ride.stopped_at_ms < ride.started_at_ms)) throw new Error("Invalid ride")
  return { id: ride.id, device: ride.device, status: ride.status, started_at_ms: ride.started_at_ms,
    stopped_at_ms: ride.stopped_at_ms, elapsed_s: ride.elapsed_s }
}

function sanitize(data, resource, method) {
  if (resource === "sensors") {
    if (!["pi0805", "pi2304"].includes(data?.device) || !Array.isArray(data.sensors) || data.sensors.length !== 4 ||
        (data.observed_at_ms !== null && !Number.isFinite(data.observed_at_ms))) throw new Error("Invalid sensors")
    const seen = new Set()
    const sensors = data.sensors.map((s) => {
      if (!["gps", "uwb", "radar", "lora"].includes(s.id) || seen.has(s.id) || typeof s.available !== "boolean" ||
          !short(s.name) || !short(s.status) || !Number.isFinite(s.stale_after_ms) || s.stale_after_ms <= 0 ||
          (s.age_ms !== null && (!Number.isFinite(s.age_ms) || s.age_ms < 0)) ||
          (s.value !== null && (!Number.isFinite(s.value) || s.value < 0)) ||
          (s.unit !== null && !["m", "satellites", "targets"].includes(s.unit)) ||
          (!s.available && s.value !== null) ||
          (s.available && (s.age_ms === null || s.age_ms >= s.stale_after_ms))) throw new Error("Invalid sensor")
      seen.add(s.id)
      return { id: s.id, name: s.name, available: s.available, status: s.status, value: s.value,
        unit: s.unit, age_ms: s.age_ms, stale_after_ms: s.stale_after_ms }
    })
    return { device: data.device, observed_at_ms: data.observed_at_ms, sensors }
  }
  const ride = rideResult(data?.ride)
  if (method === "POST") return { ride }
  if (!Array.isArray(data.raw) || data.raw.length > 500 || !Array.isArray(data.matched) || data.matched.length > 1000 ||
      typeof data.more !== "boolean" || typeof data.reset !== "boolean" || typeof data.cursor !== "string" ||
      data.cursor.length > 4096 || !Number.isFinite(data.window_start_ms)) throw new Error("Invalid trail")
  const raw = data.raw.map((p) => {
    if (!coordinate(p) || !short(p.id)) throw new Error("Invalid measurement")
    return { id: p.id, lat: p.lat, lng: p.lng, recorded_at_ms: p.recorded_at_ms }
  })
  const matched = data.matched.map((p) => {
    if (!coordinate(p) || !short(p.id) || !short(p.segment) || !Number.isSafeInteger(p.index) ||
        p.index < 0 || p.inferred !== true) throw new Error("Invalid estimate")
    return { id: p.id, segment: p.segment, index: p.index, lat: p.lat, lng: p.lng,
      recorded_at_ms: p.recorded_at_ms, inferred: true }
  })
  return { ride, raw, matched, more: data.more, reset: data.reset, cursor: data.cursor, window_start_ms: data.window_start_ms }
}

async function boundedJson(response) {
  const reader = response.body.getReader()
  const chunks = []
  let bytes = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      bytes += value.byteLength
      if (bytes > 1_000_000) throw new Error("Oversized response")
      chunks.push(value)
    }
    return JSON.parse(Buffer.concat(chunks).toString("utf8"))
  } finally { await reader.cancel() }
}

export function createRider({ resource, baseUrl, token, secret, secure = false, origins = [], request = fetch, timeoutMs = 8000 }) {
  const router = express.Router()
  let endpoint
  try {
    const base = new URL(baseUrl)
    if (base.protocol === "https:" && !base.username && !base.password && base.pathname === "/" && !base.search && !base.hash)
      endpoint = new URL(`/v1/${resource}`, base)
  } catch { /* Invalid configuration fails closed. */ }
  const unavailable = (res) => res.status(503).json({ error: resource === "ride" ?
    "Could not reach ride recording. Reconnecting…" : "Sensor readings unavailable. Reconnecting…" })
  router.use((_req, res, next) => {
    res.set("Cache-Control", "private, no-store").set("X-Content-Type-Options", "nosniff")
    next()
  })
  router.use(async (req, res, next) => {
    if (typeof secret !== "string" || secret.length < 32) return unavailable(res)
    const session = await readSession(req, res, { secret, secure })
    if (!isSignedIn(session)) return res.status(401).json({ error: "Sign in again to see your ride and sensors." })
    res.locals.email = session.user.email
    if (req.method === "POST" && !origins.includes(req.get("origin")))
      return res.status(403).json({ error: "Request origin not allowed." })
    next()
  })
  router.use(express.json({ limit: "1kb" }))
  router.all("/", async (req, res) => {
    if (!["GET", "HEAD"].includes(req.method) && !(resource === "ride" && req.method === "POST"))
      return res.status(405).json({ error: "Method not allowed." })
    if (Object.keys(req.query).some((key) => key !== "cursor" || resource !== "ride" || req.method !== "GET") ||
        (req.query.cursor !== undefined && (typeof req.query.cursor !== "string" || !/^[A-Za-z0-9_-]{1,4096}$/.test(req.query.cursor))))
      return res.status(400).json({ error: "Invalid request parameters." })
    if (req.method === "POST" && (!req.body || Object.keys(req.body).length !== 2 ||
        !["start", "stop"].includes(req.body.action) || !uuid.test(req.body.id)))
      return res.status(400).json({ error: "Expected a start or stop action and ride id." })
    if (!endpoint || typeof token !== "string" || token.length < 32) return unavailable(res)
    const url = new URL(endpoint)
    if (req.query.cursor) url.searchParams.set("cursor", req.query.cursor)
    try {
      const response = await request(url, {
        method: req.method === "POST" ? "POST" : "GET", redirect: "error", cache: "no-store",
        headers: { Authorization: `Bearer ${token}`, Accept: "application/json",
          "X-Argos-User-Email": res.locals.email, ...(req.method === "POST" ? { "Content-Type": "application/json" } : {}) },
        ...(req.method === "POST" ? { body: JSON.stringify({ action: req.body.action, id: req.body.id }) } : {}),
        signal: AbortSignal.timeout(timeoutMs),
      })
      if (!response.ok) {
        await response.body?.cancel()
        if (response.status === 403) return res.status(403).json({ error: "A registered rider with an assigned Pi is required." })
        if (response.status === 404) return res.status(404).json({ error: "Ride not found." })
        return unavailable(res)
      }
      return res.json(sanitize(await boundedJson(response), resource, req.method))
    } catch { return unavailable(res) }
  })
  router.use((_req, res) => res.status(404).json({ error: "Not found." }))
  router.use((_error, _req, res, _next) => res.status(400).json({ error: "Invalid request." }))
  return { router }
}
