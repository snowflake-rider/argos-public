import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createLiveGps, liveResult } from "./live-gps.mjs"
import { currentLiveStatus, liveLifetimeMs, validLiveSnapshot } from "../src/lib/live-gps.ts"

const secret = "live-gps-test-only-session-secret-at-least-32-chars"
const token = "live-gps-test-only-upstream-token-at-least-32-chars"
const riders = [
  { rider_id: 1, device: "pi0805", email: "rider1@example.com" },
  { rider_id: 2, device: "pi2305", email: "rider2@example.com" },
]

function latest(rider = riders[0], now = Date.now()) {
  return {
    user_id: rider.rider_id,
    device: rider.device,
    has_fix: true,
    stale: false,
    age_seconds: 0.2,
    point: {
      latitude_deg: 0,
      longitude_deg: 0,
      recorded_at: new Date(now - 200).toISOString(),
      received_at: new Date(now).toISOString(),
      fix_quality: 1,
      source_session_id: "private",
    },
  }
}

async function cookie(email = riders[0].email, expiresAt = Date.now() + 60_000) {
  return `argos.sid=${encodeURIComponent(
    await sealData(
      { user: { id: "test", email }, expiresAt },
      { password: secret, ttl: 3600 }
    )
  )}`
}
async function fixture(t, options = {}) {
  let calls = 0
  const app = express()
  app.use(
    "/api/gps/live",
    createLiveGps({
      baseUrl: "https://argos-api.example",
      token,
      secret,
      request: async () => {
        calls++
        return Response.json(latest())
      },
      ...options,
    }).router
  )
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(
    () =>
      new Promise((resolve) => {
        server.close(resolve)
        server.closeAllConnections()
      })
  )
  return {
    calls: () => calls,
    request: (session, query = "", method = "GET", headers = {}) =>
      fetch(`http://127.0.0.1:${server.address().port}/api/gps/live${query}`, {
        method,
        headers: { ...(session ? { Cookie: session } : {}), ...headers },
      }),
  }
}
test("live GPS rejects invalid sessions and unrelated Google accounts before upstream access", async (t) => {
  const api = await fixture(t)
  for (const session of [undefined, "argos.sid=forged", await cookie(riders[0].email, 1)])
    assert.equal((await api.request(session)).status, 401)
  for (const email of ["other@example.com", "constructor"])
    assert.equal((await api.request(await cookie(email))).status, 403)
  assert.equal(api.calls(), 0)
})

test("only the verified account selects the active Pi, and private fields stay on the proxy", async (t) => {
  for (const rider of riders) {
    let seen
    const upstream = latest(rider)
    const api = await fixture(t, {
      request: async (url, options) => {
        seen = { url: url.toString(), ...options }
        return Response.json({ ...upstream, secret: "private" })
      },
    })
    const session = await cookie(` ${rider.email.toUpperCase()} `)
    for (const query of ["?user_id=2", "?email=other@example.com", "?source=phone"])
      assert.equal((await api.request(session, query)).status, 400)
    assert.equal((await api.request(session, "", "POST")).status, 405)
    assert.equal(seen, undefined)
    const response = await api.request(session, "", "GET", {
      "X-Argos-User-Email": "forged@example.com",
    })
    assert.equal(response.status, 200)
    const data = await response.json()
    assert.deepEqual({ ...data, age_seconds: 0.2 }, {
      rider_id: rider.rider_id,
      device: rider.device,
      status: "live",
      point: { lat: 0, lng: 0, recorded_at_ms: Date.parse(upstream.point.recorded_at) },
      received_at_ms: Date.parse(upstream.point.received_at),
      age_seconds: 0.2,
      stale_after_ms: 5000,
    })
    assert.ok(data.age_seconds >= 0.2 && data.age_seconds < 5)
    assert.equal(response.headers.get("cache-control"), "private, no-store")
    assert.equal(seen.url, `https://argos-api.example/v1/gps/latest?user_id=${rider.rider_id}&source=pi`)
    assert.equal(seen.headers["X-Argos-User-Email"], rider.email)
    assert.equal(seen.headers.Authorization, `Bearer ${token}`)
    assert.equal(seen.redirect, "error")
    assert.equal(seen.cache, "no-store")
  }
})

test("access denial and unavailable upstream do not disclose private responses", async (t) => {
  const session = await cookie()
  for (const [upstream, expected] of [[403, 403], [401, 503], [500, 503]]) {
    const api = await fixture(t, {
      request: async () =>
        new Response("private upstream details", { status: upstream }),
    })
    const response = await api.request(session)
    assert.equal(response.status, expected)
    assert.doesNotMatch(await response.text(), /private upstream/)
  }
})

test("a position requires both fresh UTC timestamps and a fresh Mac report", () => {
  const now = Date.now()
  const sample = latest(riders[0], now)
  const iso = (age) => new Date(now - age).toISOString()
  const read = (point, details = {}) => liveResult({
    ...sample, ...details, point: { ...sample.point, ...point },
  }, riders[0], now)
  for (const key of ["recorded_at", "received_at"]) {
    const fresh = read({ [key]: iso(4999) })
    assert.equal(fresh.status, "live")
    assert.equal(fresh.age_seconds, 4.999)
    assert.equal(currentLiveStatus(fresh, 1), "stale")
    for (const value of [iso(5000), iso(-1), null]) {
      const expired = read({ [key]: value })
      assert.equal(expired.status, "stale")
      assert.equal(expired.point, null)
    }
  }
  for (const details of [{ stale: true }, { age_seconds: 5 }, { age_seconds: null }, { age_seconds: -1 }]) {
    const expired = read({}, details)
    assert.equal(expired.status, "stale")
    assert.equal(expired.point, null)
  }
})

test("no points means waiting, and a fresh no-fix report can lack a measurement timestamp", () => {
  const now = Date.now()
  const empty = { user_id: 1, device: "pi0805", has_fix: false, stale: true, age_seconds: null, point: null }
  const waiting = liveResult(empty, riders[0], now)
  assert.equal(waiting.status, "waiting")
  assert.equal(waiting.point, null)
  assert.equal(waiting.received_at_ms, null)
  const noFix = (age) => liveResult({
    ...empty,
    point: { latitude_deg: null, longitude_deg: null, fix_quality: 0,
      recorded_at: null, received_at: new Date(now - age).toISOString() },
  }, riders[0], now)
  const reading = noFix(1000)
  assert.equal(reading.status, "no_fix")
  assert.equal(reading.point, null)
  assert.equal(reading.age_seconds, 1)
  assert.equal(currentLiveStatus(reading, 3999), "no_fix")
  assert.equal(currentLiveStatus(reading, 4000), "stale")
  assert.equal(noFix(5000).status, "stale")
  assert.equal(noFix(-1).status, "stale")
})

test("a Pi needs a positive integer fix quality to display coordinates", () => {
  const now = Date.now()
  const raw = latest(riders[0], now)
  for (const quality of [undefined, null, -1, 0, 1.5, "1"]) {
    const reading = liveResult({
      ...raw, point: { ...raw.point, fix_quality: quality },
    }, riders[0], now)
    assert.equal(reading.point, null)
    assert.equal(reading.status, "no_fix")
  }
})

test("wrong rider or device, malformed fixes and oversized messages fail closed", async (t) => {
  const session = await cookie()
  const sample = latest()
  for (const data of [
    latest(riders[1]),
    { ...sample, user_id: 2 },
    { ...sample, device: "pi2305" },
    { ...sample, device: undefined },
    { ...sample, has_fix: "true" },
    { ...sample, stale: "false" },
    { ...sample, age_seconds: "0" },
    { ...sample, point: null },
    { ...sample, point: { ...sample.point, latitude_deg: 91 } },
    { ...sample, point: { ...sample.point, longitude_deg: -181 } },
    { ...sample, point: { ...sample.point, recorded_at: "invalid" } },
  ]) {
    const api = await fixture(t, { request: async () => Response.json(data) })
    assert.equal((await api.request(session)).status, 503)
  }
  let body = JSON.stringify(sample).padEnd(16_384)
  const sized = await fixture(t, {
    request: async () => new Response(body, { headers: { "Content-Type": "application/json" } }),
  })
  assert.equal((await sized.request(session)).status, 200)
  body += " "
  assert.equal((await sized.request(session)).status, 503)
})

test("invalid upstream origin and stalled requests fail closed", async (t) => {
  const session = await cookie()
  const invalid = await fixture(t, { baseUrl: "http://insecure.example" })
  assert.equal((await invalid.request(session)).status, 503)
  assert.equal(invalid.calls(), 0)
  const stalled = await fixture(t, {
    timeoutMs: 10,
    request: (_url, { signal }) =>
      new Promise((_resolve, reject) => {
        signal.addEventListener("abort", () => reject(signal.reason), {
          once: true,
        })
      }),
  })
  assert.equal((await stalled.request(session)).status, 503)
})

test("a near-expiry GPS report must be hidden before the next one-second poll", () => {
  const now = Date.now()
  const data = liveResult({ ...latest(riders[0], now), age_seconds: 4.8 }, riders[0], now)
  assert.equal(liveLifetimeMs(data), 200)
  assert.equal(currentLiveStatus(data, 199), "live")
  assert.equal(currentLiveStatus(data, 200), "stale")
  assert.equal(liveLifetimeMs({ ...data, status: "no_fix" }), 200)
  for (const age_seconds of [null, -1, NaN, 5, 9]) {
    const old = { ...data, age_seconds }
    assert.equal(liveLifetimeMs(old), 0)
    assert.equal(currentLiveStatus(old, 0), "stale")
  }
  assert.equal(liveLifetimeMs(null), 0)
})

test("a broken browser GPS reply cannot leave a live marker without a freshness limit", () => {
  const data = liveResult(latest(), riders[0])
  assert.equal(validLiveSnapshot(data), true)
  for (const stale_after_ms of [null, undefined, NaN, 6000]) {
    const bad = { ...data, stale_after_ms }
    assert.equal(validLiveSnapshot(bad), false)
    assert.equal(currentLiveStatus(bad, 0), "stale")
  }
  for (const point of [null, {}, { ...data.point, lng: 361 }])
    assert.equal(validLiveSnapshot({ ...data, point }), false)
})
