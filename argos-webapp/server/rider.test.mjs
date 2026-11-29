import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createRider } from "./rider.mjs"
import { mergePoints } from "../src/lib/ride.ts"

const secret = "ride-test-only-session-secret-at-least-32-chars"
const token = "ride-test-only-upstream-token-at-least-32-chars"
const origin = "https://argos.example"
const id = "3c9d5a55-09bd-4027-b687-7f4c3f65f9e5"
const ride = { id, device: "pi0805", status: "recording", started_at_ms: 1791708400000, stopped_at_ms: null, elapsed_s: 3 }
const page = { ride, raw: [], matched: [], cursor: "YWJj", more: false, reset: false, window_start_ms: 1791708400000 }
const sensorData = { device: "pi0805", observed_at_ms: Date.now(), sensors:
  ["gps", "uwb", "radar", "lora"].map((id) => ({ id, name: id, available: false, status: "Unavailable", value: null, unit: null, age_ms: null, stale_after_ms: 5000 })) }

async function fixture(t, options = {}) {
  let seen
  const app = express()
  app.use("/api/rider", createRider({ resource: "ride", baseUrl: "https://mac.example", token, secret, origins: [origin],
    request: async (url, opts) => { seen = { url: String(url), ...opts }; return Response.json(opts.method === "POST" ? { ride } : page) }, ...options }).router)
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(() => new Promise((resolve) => { server.close(resolve); server.closeAllConnections() }))
  const cookie = `argos.sid=${encodeURIComponent(await sealData({ user: { id: "test", email: "rider@example.test" }, expiresAt: Date.now() + 60000 }, { password: secret, ttl: 3600 }))}`
  return { seen: () => seen, request: (method = "GET", body, headers = {}, query = "") =>
    fetch(`http://127.0.0.1:${server.address().port}/api/rider${query}`, { method,
      headers: { Cookie: cookie, Origin: origin, "Content-Type": "application/json", ...headers },
      ...(body ? { body: JSON.stringify(body) } : {}) }) }
}

test("ride writes reject missing sessions, cross-origin requests and caller selected riders", async (t) => {
  const api = await fixture(t)
  assert.equal((await api.request("POST", { action: "start", id }, { Cookie: "" })).status, 401)
  assert.equal((await api.request("POST", { action: "start", id }, { Origin: "https://evil.example" })).status, 403)
  assert.equal((await api.request("POST", { action: "start", id, user_id: 2 })).status, 400)
  assert.equal((await api.request("GET", undefined, {}, "?user_id=2")).status, 400)
  assert.equal(api.seen(), undefined)
  const response = await api.request("POST", { action: "start", id }, { "X-Argos-User-Email": "spoof@example.test" })
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { ride })
  assert.equal(api.seen().headers["X-Argos-User-Email"], "rider@example.test")
  assert.equal(api.seen().url, "https://mac.example/v1/ride")
  assert.equal(api.seen().redirect, "error")
})
test("raw points and inferred estimates retain their provenance and discard extra fields", async (t) => {
  const raw = { id: "1:0", lat: 37, lng: 127, recorded_at_ms: 1791708400001 }
  const matched = { ...raw, id: "match:0", segment: "match:1:2", index: 0, inferred: true }
  const api = await fixture(t, { request: async () => Response.json({ ...page, raw: [{ ...raw, secret: "hidden" }], matched: [matched] }) })
  const result = await api.request()
  assert.equal(result.headers.get("cache-control"), "private, no-store")
  assert.deepEqual(await result.json(), { ...page, raw: [raw], matched: [matched] })
  for (const p of [{ ...matched, inferred: false }, { ...matched, lat: 91 }]) {
    const invalid = await fixture(t, { request: async () => Response.json({ ...page, matched: [p] }) })
    assert.equal((await invalid.request()).status, 503)
  }
})
test("sensor proxy rejects stale green readings and invalid ranges", async (t) => {
  const api = await fixture(t, { resource: "sensors", request: async () => Response.json(sensorData) })
  assert.deepEqual(await (await api.request()).json(), sensorData)
  assert.equal((await api.request("POST", { action: "start", id })).status, 405)
  const invalid = await fixture(t, { resource: "sensors", request: async () => Response.json({ ...sensorData,
    sensors: sensorData.sensors.map((s) => ({ ...s, available: true, age_ms: 6000 })) }) })
  assert.equal((await invalid.request()).status, 503)
})
test("oversized, unavailable and insecure upstreams fail closed", async (t) => {
  for (const options of [{ baseUrl: "http://mac.example" },
    { request: async () => new Response("secret error", { status: 500 }) },
    { request: async () => new Response("x".repeat(1000001)) }]) {
    const api = await fixture(t, options)
    const response = await api.request()
    assert.equal(response.status, 503)
    assert.doesNotMatch(await response.text(), /secret error/)
  }
})
test("trail pagination deduplicates retry points, preserves equal-time vertices and expires the recent preview", () => {
  const p = { id: "1:0", lat: 37, lng: 127, recorded_at_ms: 1000 }
  const result = mergePoints([p], [p, { ...p, id: "2:0" }], 0)
  assert.equal(result.length, 2)
  assert.equal(mergePoints(result, [], 1001).length, 0)
})
