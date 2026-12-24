import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createAuth } from "./auth.mjs"
import { createRider } from "./rider.mjs"
import { currentSensor, validSensorPanel } from "../src/hooks/use-sensors.ts"
import { applyPage, finishCommand, matchedLines, mergePoints, retryCommand, rideFailure, validRidePage, restoreChange, saveChange } from "../src/lib/ride.ts"

const secret = "ride-test-only-session-secret-at-least-32-chars"
const token = "read-test-only-upstream-token-at-least-32-chars"
const rideToken = "ride-test-only-upstream-token-at-least-32-chars"
const origin = "https://argos.example"
const first = "rider1@example.com"
const second = "rider2@example.com"
const id = "3c9d5a55-09bd-4027-b687-7f4c3f65f9e5"
const ride = { id, device: "pi0805", status: "recording", revision: 0,
  started_at_ms: 1791708400000, stopped_at_ms: null, elapsed_s: 3 }
const page = { device: ride.device, ride, raw: [], matched: [], cursor: "YWJj",
  more: false, reset: false, window_start_ms: ride.started_at_ms }
const paused = { ...ride, status: "paused", revision: 1 }
const saved = { ...ride, status: "saved", revision: 2, stopped_at_ms: ride.started_at_ms + 5000 }
const stop = { action: "stop", id, revision: paused.revision }
const sensorData = { device: "pi0805", observed_at_ms: Date.now(), sensors: [
  ["gps", 5000, 8, "satellites"],
  ["uwb", 8000, 0, "m"],
  ["radar", 2000, 0, "targets"],
  ["lora", 15000, null, null],
].map(([id, stale_after_ms, value, unit]) => ({
  id, name: id, available: true, status: "Fresh", value, unit, age_ms: 100, stale_after_ms,
})) }

async function fixture(t, { email = first, request, ...options } = {}) {
  let seen
  const app = express()
  app.use("/api/auth", createAuth({ secret, origins: [origin] }).router)
  app.use("/api/rider", createRider({
    resource: "ride", baseUrl: "https://mac.example", token, rideToken, secret, origins: [origin],
    request: async (url, opts) => {
      seen = { url: String(url), ...opts }
      if (request) return request(url, opts)
      if (options.resource === "sensors") return Response.json(sensorData)
      return Response.json(opts.method === "POST" ? { device: ride.device, ride } : page)
    }, ...options,
  }).router)
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(() => new Promise((resolve) => { server.close(resolve); server.closeAllConnections() }))
  const cookie = `argos.sid=${encodeURIComponent(await sealData({
    user: { id: "test", email }, expiresAt: Date.now() + 60000,
  }, { password: secret, ttl: 3600 }))}`
  const base = `http://127.0.0.1:${server.address().port}/api`
  const version = async () => (await fetch(`${base}/auth/session`, { headers: { Cookie: cookie } }))
    .headers.get("X-Argos-Session-Version")
  const firstVersion = await version()
  return { seen: () => seen, version, request: (method = "GET", body, headers = {}, query = "") =>
    fetch(`${base}/rider${query}`, { method,
      headers: { Cookie: cookie, Origin: origin, "Content-Type": "application/json",
        ...(headers && { "X-Argos-Session-Version": firstVersion, ...headers }) },
      ...(body ? { body: JSON.stringify(body) } : {}) }) }
}

test("ride writes reject missing sessions, cross-origin requests and caller selected riders", async (t) => {
  const api = await fixture(t)
  assert.equal((await api.request("POST", { action: "start", id }, { Cookie: "" })).status, 401)
  assert.equal((await api.request("POST", { action: "start", id }, { Origin: "https://evil.example" })).status, 403)
  assert.equal((await api.request("POST", { action: "start", id, user_id: 2 })).status, 400)
  assert.equal((await api.request("GET", undefined, {}, "?user_id=2")).status, 400)
  assert.equal(api.seen(), undefined)
  const response = await api.request("POST", { action: "start", id }, { "X-Argos-User-Email": second, "X-Argos-Rider-Id": "2" })
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { ride })
  assert.equal(api.seen().headers["X-Argos-User-Email"], first)
  assert.equal(api.seen().headers["X-Argos-Rider-Id"], "1")
  assert.equal(api.seen().headers.Authorization, `Bearer ${rideToken}`)
  assert.deepEqual(JSON.parse(api.seen().body), { action: "start", id })
  assert.equal(api.seen().url, "https://mac.example/v1/ride")
  assert.equal(api.seen().redirect, "error")
})

test("signed-in roster and credential choice apply to reads and writes", async (t) => {
  for (const resource of ["ride", "sensors"]) {
    for (const email of ["outsider@example.com", "constructor"]) {
      const api = await fixture(t, { email, resource })
      assert.equal((await api.request()).status, 403)
      if (resource === "ride") assert.equal((await api.request("POST", stop)).status, 403)
      assert.equal(api.seen(), undefined)
    }
    const api = await fixture(t, { resource, email: " " + first.toUpperCase() + " " })
    const response = await api.request("GET", undefined, { "X-Argos-User-Email": second, "X-Argos-Rider-Id": "2" })
    assert.equal(response.status, 200)
    assert.equal(api.seen().headers["X-Argos-User-Email"], first)
    assert.equal(api.seen().headers["X-Argos-Rider-Id"], "1")
    assert.equal(api.seen().headers.Authorization, `Bearer ${resource === "ride" ? rideToken : token}`)
    assert.doesNotMatch(await response.text(), /test-only|@/)
  }
  for (const invalid of [undefined, "", "short", token, secret, " " + rideToken]) {
    const api = await fixture(t, { rideToken: invalid })
    assert.equal((await api.request()).status, 501)
    assert.equal((await api.request("POST", stop)).status, 501)
    assert.equal(api.seen(), undefined)
  }
})

test("finish uses the displayed revision, including while paused", async (t) => {
  const api = await fixture(t, { request: async (_url, opts) => Response.json(
    opts.method === "POST" ? { device: ride.device, ride: saved } : { ...page, ride: paused }
  ) })
  assert.deepEqual((await (await api.request()).json()).ride, paused)
  assert.deepEqual((await (await api.request("POST", stop)).json()).ride, saved)
  assert.deepEqual(JSON.parse(api.seen().body), stop)
  assert.equal(api.seen().headers.Authorization, `Bearer ${rideToken}`)
  const bad = await fixture(t)
  for (const input of [
    { action: "stop", id }, { action: "start", id, revision: 1 }, { ...stop, id: [id] },
    { ...stop, id: "historical" }, { ...stop, revision: -1 }, { ...stop, revision: 1.5 },
    { ...stop, revision: "1" }, { ...stop, revision: 2 ** 31 }, { ...stop, user_id: 2 },
  ]) assert.equal((await bad.request("POST", input)).status, 400)
  assert.equal(bad.seen(), undefined)
  const conflict = await fixture(t, { request: async () => new Response("private", { status: 409 }) })
  const result = await conflict.request("POST", stop)
  assert.equal(result.status, 409)
  assert.doesNotMatch(await result.text(), /private/)
})

test("raw points and inferred estimates retain their provenance and discard extra fields", async (t) => {
  const raw = { id: "1:0", lat: 37, lng: 127, recorded_at_ms: 1791708400001 }
  const matched = { ...raw, id: "match:0", segment: "match:1:2", index: 0, inferred: true }
  const api = await fixture(t, { request: async () => Response.json({ ...page, raw: [{ ...raw, secret: "hidden" }], matched: [matched] }) })
  const result = await api.request("GET", undefined, {}, "?cursor=YWJj")
  assert.equal(api.seen().url, "https://mac.example/v1/ride?cursor=YWJj")
  assert.equal(result.headers.get("cache-control"), "private, no-store")
  assert.deepEqual(await result.json(), { ...page, raw: [raw], matched: [matched] })
  for (const bad of [
    { matched: [{ ...matched, inferred: false }] }, { matched: [{ ...matched, lat: 91 }] },
    { ride: null, raw: [raw] }, { ride: { ...ride, revision: -1 } },
    { ride: { ...ride, revision: undefined } }, { ride: { ...paused, stopped_at_ms: 123 } },
    { ride: { ...ride, id: "historical" } }, { more: true, cursor: "" }, { cursor: "not valid?" },
  ]) {
    const invalid = await fixture(t, { request: async () => Response.json({ ...page, ...bad }) })
    assert.equal((await invalid.request()).status, 503)
  }
})

test("sensor reads preserve fresh zeroes, reject stale green readings and enforce units", async (t) => {
  const api = await fixture(t, { resource: "sensors" })
  assert.deepEqual(await (await api.request()).json(), sensorData)
  assert.equal((await api.request("POST", { action: "start", id })).status, 405)
  const empty = await fixture(t, { resource: "sensors", request: async () => Response.json({
    device: "pi0805", sensors: sensorData.sensors.map((s) => ({
      ...s, available: false, status: "Unavailable", value: null, unit: null, age_ms: null,
    })),
  }) })
  assert.equal((await (await empty.request()).json()).observed_at_ms, null)
  for (const [index, changes] of [
    [1, { value: 500.1 }], [2, { value: 11 }], [1, { value: -1 }], [1, { unit: "targets" }], [1, { age_ms: 8000 }],
    [1, { stale_after_ms: 9000 }], [2, { age_ms: 2100 }], [2, { value: 1.5 }],
    [2, { id: ["radar"] }], [3, { value: 0 }], [0, { available: false }], [0, { id: "radar" }],
  ]) {
    const sensors = sensorData.sensors.map((s, i) => i === index ? { ...s, ...changes } : s)
    const invalid = await fixture(t, { resource: "sensors", request: async () => Response.json({ ...sensorData, sensors }) })
    assert.equal((await invalid.request()).status, 503)
  }
})

test("ride and sensor responses accept at most 1,000,000 bytes of JSON", async (t) => {
  for (const [resource, data] of [["ride", page], ["sensors", sensorData]]) {
    let body = JSON.stringify(data).padEnd(1_000_000)
    const api = await fixture(t, { resource, request: async () => new Response(body) })
    assert.equal((await api.request()).status, 200)
    body += " "
    assert.equal((await api.request()).status, 503)
  }
})

test("unavailable and insecure upstreams fail closed", async (t) => {
  for (const options of [{ baseUrl: "http://mac.example" },
    { request: async () => new Response("secret error", { status: 500 }) }]) {
    const api = await fixture(t, options)
    const response = await api.request()
    assert.equal(response.status, 503)
    assert.doesNotMatch(await response.text(), /secret error/)
  }
})

test("trail pagination deduplicates retry points and retains equal-time vertices", () => {
  const p = { id: "1:0", lat: 37, lng: 127, recorded_at_ms: 1000 }
  const result = mergePoints([p], [p, { ...p, id: "2:0" }], 0)
  assert.equal(result.length, 2)
  assert.equal(mergePoints(result, [], 1001).length, 0)
})

test("rider and sensor payloads must match the account and active Pi", async (t) => {
  for (const [email, expected, other] of [[first, "pi0805", "pi2305"], [second, "pi2305", "pi0805"]]) {
    for (const device of [expected, other, "pi2304", undefined]) {
      const ok = device === expected ? 200 : 503
      const sensors = await fixture(t, { email, resource: "sensors", request: async () => Response.json({ ...sensorData, device }) })
      assert.equal((await sensors.request()).status, ok)
      assert.equal(sensors.seen().headers["X-Argos-Rider-Id"], email === first ? "1" : "2")
      const recording = await fixture(t, { email, request: async () => Response.json({ ...page, device, ride: { ...ride, device: expected } }) })
      assert.equal((await recording.request()).status, ok)
      const nested = await fixture(t, { email, request: async () => Response.json({ ...page, device: expected, ride: { ...ride, device } }) })
      assert.equal((await nested.request()).status, ok)
    }
    const historical = { ...saved, device: "pi2304", id: "historic-rider-two" }
    const history = await fixture(t, { email, request: async () => Response.json({ ...page, device: expected, ride: historical }) })
    const result = await history.request()
    if (email === second) assert.deepEqual((await result.json()).ride, historical)
    else assert.equal(result.status, 503)
  }
})

test("missing Mac features are distinct from a missing ride and from temporary outages", async (t) => {
  for (const resource of ["sensors", "ride"]) {
    const missing = await fixture(t, {
      resource, request: async () => new Response("private diagnostics", { status: 404 }),
    })
    const response = await missing.request()
    assert.equal(response.status, 501)
    const { error } = await response.json()
    assert.match(error, resource === "sensors" ? /sensor/i : /record/i)
    assert.doesNotMatch(error, /private|reconnecting/i)
    if (resource === "ride") {
      assert.equal((await missing.request("GET", undefined, {}, "?cursor=YWJj")).status, 404)
      assert.equal((await missing.request("POST", stop)).status, 404)
    }
    const temporary = await fixture(t, {
      resource, request: async () => new Response("private diagnostics", { status: 503 }),
    })
    assert.equal((await temporary.request()).status, 503)
  }
})

test("invalid cursors can recover on a full read, and rejected server credentials stop polling", async (t) => {
  const invalid = await fixture(t, { request: async () => new Response("private", { status: 400 }) })
  assert.equal((await invalid.request("GET", undefined, {}, "?cursor=YWJj")).status, 400)
  for (const resource of ["ride", "sensors"]) {
    const denied = await fixture(t, { resource, request: async () => new Response("private", { status: 401 }) })
    const result = await denied.request()
    assert.equal(result.status, 501)
    assert.doesNotMatch(await result.text(), /private|test-only/)
  }
})

test("an empty ride list has no preview and cannot include another account's trail", async (t) => {
  const empty = { ...page, ride: null, cursor: "", reset: true }
  const api = await fixture(t, { request: async () => Response.json(empty) })
  assert.deepEqual(await (await api.request()).json(), empty)
})

test("a delayed GPS page cannot restore a measurement outside the active window", () => {
  const old = { id: "old", lat: 0, lng: 0, recorded_at_ms: 999 }
  assert.deepEqual(mergePoints([], [old], 1000), [])
})

test("a trail update preserves the unchanged map layer for React memoization", () => {
  const point = { id: "raw", lat: 37, lng: 127, recorded_at_ms: ride.started_at_ms }
  const current = { ride, trail: { raw: [point], matched: [] } }
  const estimate = { ...point, id: "road", segment: "a", index: 0, inferred: true }
  const matched = applyPage(current, { ...page, matched: [estimate] }, true)
  assert.equal(matched.trail.raw, current.trail.raw)
  assert.deepEqual(matched.trail.matched, [estimate])

  const next = { ...point, id: "next", recorded_at_ms: point.recorded_at_ms + 1000 }
  const measured = applyPage(matched, { ...page, raw: [next] }, true)
  assert.equal(measured.trail.matched, matched.trail.matched)
  assert.deepEqual(measured.trail.raw, [point, next])
})

test("matched trail lines never cross a pause or a gap between loaded pages", () => {
  const p = (segment, index) => ({
    id: `${segment}:${index}`, segment, index, inferred: true,
    lat: index, lng: 0, recorded_at_ms: 1000 + index,
  })
  const before = [p("before", 0), p("before", 1)]
  const after = [p("after", 1), p("after", 0), p("after", 4), p("after", 3)]
  const positions = (points) => matchedLines(points).map((line) => line.positions.map(([lat]) => lat))
  assert.deepEqual(positions([...before, ...after]), [[0, 1], [0, 1], [3, 4]])
  assert.deepEqual(positions([...before, ...after, p("after", 2)]), [[0, 1], [0, 1, 2, 3, 4]])
})

test("finish confirmation must match the requested ride and advance its revision", async (t) => {
  for (const invalid of [null, paused, { ...saved, id: "another" }, { ...saved, revision: stop.revision }]) {
    const api = await fixture(t, { request: async () => Response.json({ device: ride.device, ride: invalid }) })
    assert.equal((await api.request("POST", stop)).status, 503)
  }
})

test("the displayed ride revision scopes both pages and Finish commands", () => {
  const point = (id) => ({ id, lat: 37, lng: 127, recorded_at_ms: ride.started_at_ms + 1 })
  const current = { ride, trail: { raw: [point("before")], matched: [] } }
  const incoming = { ...page, raw: [point("after")] }
  assert.equal(applyPage(current, page, true).trail, current.trail)
  assert.deepEqual(applyPage(current, incoming, true).trail.raw, [point("before"), point("after")])
  for (const change of [{ reset: true }, { ride: paused }, { ride: { ...ride, id: "different" } }])
    assert.deepEqual(applyPage(current, { ...incoming, ...change }, true).trail.raw, [point("after")])
  assert.deepEqual(applyPage(current, incoming, false).trail.raw, [point("after")])
  assert.deepEqual(finishCommand(paused), stop)
  assert.deepEqual(finishCommand(ride), { action: "stop", id, revision: 0 })
  assert.equal(finishCommand(saved), null)
  assert.equal(finishCommand(null), null)
})

test("sensor expiry includes the time spent awaiting the HTTP response", () => {
  for (const reading of sensorData.sensors) {
    const remaining = reading.stale_after_ms - reading.age_ms
    assert.deepEqual(currentSensor(reading, remaining - 1), reading)
    const expired = currentSensor(reading, remaining)
    assert.equal(expired.available, false)
    assert.equal(expired.value, null)
    assert.doesNotMatch(expired.status, /fresh/i)
    const unavailable = { ...reading, available: false, status: "No recent reading", value: null }
    assert.deepEqual(currentSensor(unavailable, 0), unavailable)
  }
})

test("retired hardware and legacy ride IDs are read-only historical data", async (t) => {
  for (const invalid of [{ ...saved, device: "pi2304" }, { ...saved, device: "pi2305", id: "old" }]) {
    const api = await fixture(t, { email: second, request: async () => Response.json({ device: "pi2305", ride: invalid }) })
    assert.equal((await api.request("POST", { action: "start", id })).status, 503)
    assert.equal((await api.request("POST", stop)).status, 503)
  }
})

test("a stale tab cannot read another account or start or finish its rides", async (t) => {
  const firstTab = await fixture(t)
  const current = await fixture(t, { email: second })
  const stale = { "X-Argos-Session-Version": await firstTab.version() }
  const start = { action: "start", id }
  assert.equal((await current.request("GET", undefined, stale)).status, 401)
  for (const body of [start, stop]) {
    assert.equal((await current.request("POST", body, stale)).status, 401)
    assert.equal((await current.request("POST", body, null)).status, 401)
  }
  assert.equal(current.seen(), undefined)
  const sensors = await fixture(t, { resource: "sensors", email: second })
  assert.equal((await sensors.request("GET", undefined, stale)).status, 401)
  assert.equal(sensors.seen(), undefined)
  assert.equal((await firstTab.request("GET", undefined, null)).status, 200)
  for (let i = 0; i < 2; i++) {
    const anotherTab = { "X-Argos-Session-Version": await firstTab.version() }
    assert.deepEqual(anotherTab, stale)
    assert.equal((await firstTab.request("POST", start, anotherTab)).status, 200)
    assert.equal(firstTab.seen().headers["X-Argos-Session-Version"], undefined)
  }
})

test("an uncertain ride update can retry the same command only while the displayed state is unchanged", () => {
  const start = { action: "start", id }
  for (const before of [null, saved]) {
    const failed = { before, command: start }
    assert.deepEqual(retryCommand(failed, before), start)
    assert.equal(retryCommand(failed, ride), null)
    assert.equal(retryCommand(failed, { ...saved, id: "a-new-saved-ride" }), null)
  }
  const failed = { before: paused, command: stop }
  assert.deepEqual(retryCommand(failed, { ...paused, elapsed_s: 10 }), stop)
  assert.equal(retryCommand(failed, saved), null)
  assert.equal(retryCommand(failed, { ...paused, revision: paused.revision + 1 }), null)
  assert.equal(retryCommand(failed, null), null)
  assert.equal(retryCommand(null, null), null)
})

test("the map knows when the recorded trail is only partially loaded", () => {
  const initial = { ride: null, trail: { raw: [], matched: [] }, loadingTrail: false }
  const raw = Array.from({ length: 500 }, (_, n) => ({
    id: String(n), lat: 37, lng: 127, recorded_at_ms: ride.started_at_ms + n,
  }))
  const partial = applyPage(initial, { ...page, raw, more: true }, false)
  assert.equal(partial.loadingTrail, true)
  const last = { ...raw.at(-1), id: "last", recorded_at_ms: ride.started_at_ms + 1000 }
  const complete = applyPage(partial, { ...page, raw: [last] }, true)
  assert.equal(complete.loadingTrail, false)
  assert.equal(complete.trail.raw.length, 501)
  assert.equal(complete.trail.raw.at(-1).id, "last")
})

test("a 512-byte saved ride ID can produce a cursor longer than 4096 characters", async (t) => {
  const old = { ...saved, id: "\u0001".repeat(512) }
  const cursor = Buffer.from(JSON.stringify([1, ["web-ride", 1], [old.id, old.revision, 1, "", 0]])).toString("base64url")
  assert.ok(cursor.length > 4096 && cursor.length <= 4608)
  const data = { ...page, cursor, ride: old }
  const api = await fixture(t, { request: async () => Response.json(data) })
  assert.deepEqual(await (await api.request()).json(), data)
  assert.equal((await api.request("GET", undefined, {}, "?cursor=" + cursor)).status, 200)
  assert.equal(new URL(api.seen().url).searchParams.get("cursor"), cursor)
  assert.equal((await api.request("GET", undefined, {}, "?cursor=" + "a".repeat(4608))).status, 200)
  assert.equal((await api.request("GET", undefined, {}, "?cursor=" + "a".repeat(4609))).status, 400)
  assert.equal(validRidePage(data, ""), true)
  assert.equal(validRidePage({ ...data, cursor: "a".repeat(4609) }, ""), false)
})

test("invalid or non-advancing pages are rejected before rendering the map", () => {
  for (const invalid of [
    null, {}, { ...page, raw: null }, { ...page, matched: [{}] }, { ...page, raw: [null] },
    { ...page, ride: {} }, { ...page, more: true }, { ...page, cursor: "", more: true },
    { ...page, raw: [{ id: "pt", lat: 123, lng: 128, recorded_at_ms: 1 }] },
    { ...page, ride: null, raw: [{ id: "orphan", lat: 37, lng: 127, recorded_at_ms: 1 }] },
  ]) assert.equal(validRidePage(invalid, page.cursor), false)
  assert.equal(validRidePage(page, page.cursor), true)
})

test("reload offers an uncertain command only on the same session and unchanged ride", (t) => {
  let entry = null
  const original = globalThis.window
  globalThis.window = { sessionStorage: {
    getItem() { return entry }, setItem(_key, value) { entry = value }, removeItem() { entry = null },
  } }
  t.after(() => {
    if (original === undefined) delete globalThis.window
    else globalThis.window = original
  })
  const start = { action: "start", id }
  const pending = { before: saved, command: start }
  saveChange("current", pending)
  assert.doesNotMatch(entry, /pi0805|elapsed_s|started_at|recorded_at|@/)
  assert.deepEqual(restoreChange("current", saved)?.command, start)
  assert.equal(restoreChange("different", saved), null)
  saveChange("current", pending)
  assert.equal(restoreChange("current", ride), null)
  saveChange("current", { before: paused, command: stop })
  assert.deepEqual(restoreChange("current", paused)?.command, stop)
  assert.equal(restoreChange("current", { ...paused, revision: 4 }), null)
  saveChange("current", { before: null, command: start })
  assert.deepEqual(restoreChange("current", null)?.command, start)
  saveChange("current", null)
  assert.equal(entry, null)
  entry = "not json"
  assert.equal(restoreChange("current", null), null)
  Object.defineProperty(globalThis.window, "sessionStorage", { get() { throw new Error("Denied") } })
  assert.doesNotThrow(() => saveChange("current", pending))
  assert.equal(restoreChange("current", saved), null)
})

test("a Mac with a read-only or missing recorder does not trigger endless write retries", async (t) => {
  const api = await fixture(t, { request: async () => new Response("private", { status: 405 }) })
  assert.equal((await api.request("POST", stop)).status, 501)
  const missing = await fixture(t, { request: async () => new Response("private", { status: 404 }) })
  assert.equal((await missing.request("POST", { action: "start", id })).status, 501)
  assert.equal((await missing.request("POST", stop)).status, 404)
})

test("a failed read or unavailable retry cannot resolve an earlier lost ride reply", () => {
  for (const status of [401, 403, 405, 501]) {
    for (const request of ["read", "retry"])
      assert.deepEqual(rideFailure(status, request), { stopPolling: true, discardChange: false })
    assert.deepEqual(rideFailure(status, "write"), { stopPolling: true, discardChange: true })
  }
  assert.deepEqual(rideFailure(404, "read"), { stopPolling: true, discardChange: false })
  for (const request of ["write", "retry"])
    for (const status of [404, 409])
      assert.deepEqual(rideFailure(status, request), { stopPolling: false, discardChange: true })
  for (const request of ["read", "retry", "write"])
    assert.equal(rideFailure(503, request), null)
})

test("invalid sensor panel shapes fail before they reach the status or distance views", () => {
  assert.equal(validSensorPanel(sensorData), true)
  for (const bad of [null, {}, { sensors: [null] },
    { ...sensorData, sensors: [{ ...sensorData.sensors[1], value: "zero" }] },
    { ...sensorData, sensors: [{ ...sensorData.sensors[1], status: {} }] },
    { ...sensorData, sensors: [{ ...sensorData.sensors[1], age_ms: -1 }] },
  ]) assert.equal(validSensorPanel(bad), false)
})
