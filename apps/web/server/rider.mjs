import express from "express"
import { isSignedIn, readSession } from "./session.mjs"
import { createLiveGps, registeredRider } from "./live-gps.mjs"
import { apiEndpoint, boundedJson } from "./upstream.mjs"

const uuid = (s) => typeof s === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(s)
const revision = (n) => Number.isInteger(n) && n >= 0 && n <= 2147483647
const cursor = (s) => typeof s === "string" && /^[A-Za-z0-9_-]{1,4608}$/.test(s)
const coordinate = (p) => p && Number.isFinite(p.lat) && Math.abs(p.lat) <= 90 &&
  Number.isFinite(p.lng) && Math.abs(p.lng) <= 180 && Number.isFinite(p.recorded_at_ms) && p.recorded_at_ms > 0
const short = (s) => typeof s === "string" && s.length <= 512 && s.trim().length > 0
const validToken = (s) => typeof s === "string" && /^[!-~]{32,}$/.test(s)

function rideCommand(body) {
  if (!uuid(body?.id)) return null
  const fields = Object.keys(body).length
  if (body.action === "start" && fields === 2)
    return { action: "start", id: body.id }
  if (body.action === "stop" && fields === 3 && revision(body.revision))
    return { action: "stop", id: body.id, revision: body.revision }
  return null
}

function rideResult(ride, profile, readOnly) {
  if (ride === null) return null
  const saved = ride?.status === "saved"
  const historical = saved && readOnly
  const retired = historical && profile.rider_id === 2 && ride.device === "pi2304"
  if (!(historical ? short(ride.id) : uuid(ride?.id)) || (ride.device !== profile.device && !retired) ||
      !["recording", "paused", "saved"].includes(ride.status) || !revision(ride.revision) ||
      !Number.isFinite(ride.started_at_ms) || ride.started_at_ms <= 0 ||
      !Number.isFinite(ride.elapsed_s) || ride.elapsed_s < 0 ||
      (saved ? !Number.isFinite(ride.stopped_at_ms) || ride.stopped_at_ms < ride.started_at_ms :
        ride.stopped_at_ms !== null)) throw new Error("Invalid ride")
  return { id: ride.id, device: ride.device, status: ride.status, revision: ride.revision,
    started_at_ms: ride.started_at_ms, stopped_at_ms: ride.stopped_at_ms, elapsed_s: ride.elapsed_s }
}

const sensorLimits = {
  gps: { unit: "satellites", maxAge: 5000, maxValue: Number.MAX_SAFE_INTEGER },
  uwb: { unit: "m", maxAge: 8000, maxValue: 500 },
  radar: { unit: "targets", maxAge: 2000, maxValue: 10 },
  lora: { unit: null, maxAge: 15000 },
}

function sensorResult(data) {
  if (!Array.isArray(data.sensors) || data.sensors.length !== 4 ||
      (data.observed_at_ms != null && !Number.isFinite(data.observed_at_ms))) throw new Error("Invalid sensors")
  const seen = new Set()
  const sensors = data.sensors.map((s) => {
    if (typeof s.id !== "string" || !Object.hasOwn(sensorLimits, s.id) || seen.has(s.id))
      throw new Error("Unknown or repeated sensor")
    const { unit, maxAge, maxValue } = sensorLimits[s.id]
    if (typeof s.available !== "boolean" || !short(s.name) || !short(s.status) ||
        !Number.isFinite(s.stale_after_ms) || s.stale_after_ms <= 0 || s.stale_after_ms > maxAge ||
        (s.age_ms !== null && (!Number.isFinite(s.age_ms) || s.age_ms < 0)) ||
        (s.available && (s.age_ms === null || s.age_ms >= s.stale_after_ms)) ||
        (s.unit !== null && s.unit !== unit)) throw new Error("Invalid sensor")
    if (s.available && unit !== null) {
      if (s.unit !== unit || !Number.isFinite(s.value) || s.value < 0 || s.value > maxValue ||
          (unit !== "m" && !Number.isSafeInteger(s.value))) throw new Error("Invalid reading")
    } else if (s.value !== null) throw new Error("Unexpected reading")
    seen.add(s.id)
    return { id: s.id, name: s.name, available: s.available, status: s.status, value: s.value,
      unit: s.unit, age_ms: s.age_ms, stale_after_ms: s.stale_after_ms }
  })
  return { device: data.device, observed_at_ms: data.observed_at_ms ?? null, sensors }
}

function sanitize(data, resource, profile, command) {
  if (data?.device !== profile.device) throw new Error("Wrong assigned Pi")
  if (resource === "sensors") return sensorResult(data)
  const ride = rideResult(data.ride, profile, !command)
  if (command) {
    if (!ride || (command.action === "stop" && (ride.id !== command.id || ride.status !== "saved" ||
        ride.revision <= command.revision))) throw new Error("Invalid command result")
    return { ride }
  }
  if (!Array.isArray(data.raw) || data.raw.length > 500 || !Array.isArray(data.matched) || data.matched.length > 1000 ||
      typeof data.more !== "boolean" || typeof data.reset !== "boolean" ||
      (!(data.cursor === "" && !data.more) && !cursor(data.cursor)) || !Number.isFinite(data.window_start_ms) ||
      (!ride && (data.more || data.raw.length || data.matched.length))) throw new Error("Invalid trail")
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
  return { device: data.device, ride, raw, matched, more: data.more, reset: data.reset,
    cursor: data.cursor, window_start_ms: data.window_start_ms }
}

export function createRider(options) {
  if (options.resource === "team") return createLiveGps({ ...options, team: true })
  const { resource, baseUrl, token, rideToken, secret, secure = false, origins = [], request = fetch, timeoutMs = 8000 } = options
  const isRide = resource === "ride"
  const credential = isRide ? rideToken : token
  const router = express.Router()
  const endpoint = apiEndpoint(baseUrl, resource)
  const unavailable = (res) => res.status(503).json({ error: isRide ?
    "Could not reach ride recording. Reconnecting…" : "Sensor readings unavailable. Reconnecting…" })
  const forbidden = (res) => res.status(403).json({ error: "An active rider with an assigned Pi is required." })
  const unconfigured = (res) => res.status(501).json({ error: isRide ?
    "Web recording is not configured. You can still use the iOS app." : "Web sensor access is not configured." })
  router.use((_req, res, next) => {
    res.set("Cache-Control", "private, no-store").set("X-Content-Type-Options", "nosniff")
    next()
  })
  router.use(async (req, res, next) => {
    if (typeof secret !== "string" || secret.length < 32) return unavailable(res)
    const session = await readSession(req, res, { secret, secure })
    const rideWrite = isRide && req.method === "POST"
    if (!isSignedIn(session, req, rideWrite))
      return res.status(401).json({ error: "Sign in again to see your rider data." })
    res.locals.rider = registeredRider(session.user.email)
    if (!res.locals.rider) return forbidden(res)
    if (rideWrite && !origins.includes(req.get("origin")))
      return res.status(403).json({ error: "Request origin not allowed." })
    next()
  })
  router.use(express.json({ limit: "1kb" }))
  router.all("/", async (req, res) => {
    const post = req.method === "POST"
    if (!["GET", "HEAD"].includes(req.method) && !(isRide && post))
      return res.status(405).json({ error: "Method not allowed." })
    if (Object.keys(req.query).some((key) => key !== "cursor" || !isRide || req.method !== "GET") ||
        (req.query.cursor !== undefined && !cursor(req.query.cursor)))
      return res.status(400).json({ error: "Invalid request parameters." })
    const command = post ? rideCommand(req.body) : null
    if (post && !command) return res.status(400).json({ error: "Invalid ride command." })
    // Never substitute the shared reader token for the ride control credential.
    if (isRide && (!validToken(rideToken) || rideToken === token || rideToken === secret)) return unconfigured(res)
    if (!endpoint || !validToken(credential)) return unavailable(res)
    const url = new URL(endpoint)
    if (req.query.cursor) url.searchParams.set("cursor", req.query.cursor)
    const { email, profile } = res.locals.rider
    try {
      const response = await request(url, {
        method: post ? "POST" : "GET", redirect: "error", cache: "no-store",
        headers: { Authorization: `Bearer ${credential}`, Accept: "application/json",
          "X-Argos-User-Email": email, "X-Argos-Rider-Id": String(profile.rider_id),
          ...(post ? { "Content-Type": "application/json" } : {}) },
        ...(post ? { body: JSON.stringify(command) } : {}),
        signal: AbortSignal.timeout(timeoutMs),
      })
      if (!response.ok) {
        await response.body?.cancel()
        if (response.status === 401) return unconfigured(res)
        if (response.status === 403) return forbidden(res)
        if (isRide && response.status === 409)
          return res.status(409).json({ error: "The ride changed. Refreshing your ride…" })
        if (req.query.cursor && response.status === 400)
          return res.status(400).json({ error: "Invalid ride cursor." })
        if (response.status === 404 && isRide && (command?.action === "stop" || req.query.cursor))
          return res.status(404).json({ error: "Ride not found." })
        if ([404, 405, 501].includes(response.status))
          return res.status(501).json({ error: isRide
            ? "This Mac API does not support web recording. Use the iOS app to record a ride."
            : "This Mac API does not provide sensor readings. Check the iOS app." })
        return unavailable(res)
      }
      return res.json(sanitize(await boundedJson(response, 1_000_000), resource, profile, command))
    } catch { return unavailable(res) }
  })
  router.use((_req, res) => res.status(404).json({ error: "Not found." }))
  router.use((_error, _req, res, _next) => res.status(400).json({ error: "Invalid request." }))
  return { router }
}
