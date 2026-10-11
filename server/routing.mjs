import express from "express"
import { isSignedIn, readSession } from "./session.mjs"

const coordinateNames = [
  "origin_lat",
  "origin_lon",
  "destination_lat",
  "destination_lon",
]
const unavailableMessage =
  "The Pi routing engine is temporarily unavailable. Please try again."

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
    return new URL("/v1/route", url)
  } catch {
    return null
  }
}

function validCoordinate(point) {
  return (
    Array.isArray(point) &&
    point.length === 2 &&
    point.every(Number.isFinite) &&
    Math.abs(point[0]) <= 180 &&
    Math.abs(point[1]) <= 90
  )
}

function routeResult(result) {
  if (
    result?.profile !== "bicycle" ||
    result.source !== "pi0805" ||
    ![result.distance_m, result.duration_s].every(
      (n) => Number.isFinite(n) && n >= 0
    ) ||
    result.geometry?.type !== "LineString" ||
    !Array.isArray(result.geometry.coordinates) ||
    result.geometry.coordinates.length < 2 ||
    result.geometry.coordinates.length > 100_000 ||
    !result.geometry.coordinates.every(validCoordinate) ||
    !Array.isArray(result.waypoints) ||
    result.waypoints.length !== 2 ||
    !result.waypoints.every(validCoordinate) ||
    !Array.isArray(result.steps) ||
    !result.steps.length ||
    result.steps.length > 5000
  )
    throw new Error("Invalid route")
  const steps = result.steps.map((step) => {
    if (
      ![step.name, step.type, step.modifier].every(
        (s) => typeof s === "string" && s.length <= 512
      ) ||
      ![step.distance_m, step.bearing, step.exit].every(
        (n) => Number.isFinite(n) && n >= 0
      ) ||
      !validCoordinate(step.location)
    )
      throw new Error("Invalid instruction")
    return {
      name: step.name,
      type: step.type,
      modifier: step.modifier,
      distance_m: step.distance_m,
      bearing: step.bearing,
      exit: step.exit,
      location: step.location,
    }
  })
  return {
    profile: result.profile,
    source: result.source,
    distance_m: result.distance_m,
    duration_s: result.duration_s,
    geometry: { type: "LineString", coordinates: result.geometry.coordinates },
    waypoints: result.waypoints,
    steps,
  }
}

async function boundedJson(response) {
  const reader = response.body.getReader()
  const chunks = []
  let length = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      length += value.byteLength
      if (length > 4_000_000) throw new Error("Oversized route")
      chunks.push(value)
    }
    return JSON.parse(Buffer.concat(chunks).toString("utf8"))
  } finally {
    await reader.cancel()
  }
}

export function createRouting({
  baseUrl,
  token,
  secret,
  secure = false,
  request = fetch,
  timeoutMs = 16000,
}) {
  const router = express.Router()
  const endpoint = endpointFor(baseUrl)
  const unavailable = (res) =>
    res.status(503).json({ error: unavailableMessage })

  router.use((_req, res, next) => {
    res.set("Cache-Control", "no-store")
    res.set("X-Content-Type-Options", "nosniff")
    next()
  })
  router.get("/", async (req, res) => {
    if (typeof secret !== "string" || secret.length < 32)
      return unavailable(res)
    const session = await readSession(req, res, { secret, secure })
    if (!isSignedIn(session))
      return res
        .status(401)
        .json({
          error: "Your session has expired. Sign in again to plan a route.",
        })
    if (
      Object.keys(req.query).length !== 4 ||
      coordinateNames.some((name) => {
        const raw = req.query[name]
        const limit = name.endsWith("lat") ? 90 : 180
        return (
          typeof raw !== "string" ||
          !raw.trim() ||
          raw.length > 32 ||
          !Number.isFinite(Number(raw)) ||
          Math.abs(Number(raw)) > limit
        )
      })
    )
      return res
        .status(400)
        .json({
          error: "Enter valid latitude and longitude for both locations.",
        })
    if (!endpoint || typeof token !== "string" || token.length < 32)
      return unavailable(res)
    const url = new URL(endpoint)
    for (const name of coordinateNames)
      url.searchParams.set(name, Number(req.query[name]).toFixed(7))
    try {
      const response = await request(url, {
        method: "GET",
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
        },
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.timeout(timeoutMs),
      })
      if (!response.ok) {
        await response.body?.cancel()
        if (response.status === 422)
          return res
            .status(422)
            .json({
              error:
                "No bicycle route here. Choose points near roads in South Korea.",
            })
        return unavailable(res)
      }
      return res.json(routeResult(await boundedJson(response)))
    } catch {
      // Never include upstream URLs, coordinates, credentials or error bodies in logs.
      console.warn("Argos route request failed")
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
