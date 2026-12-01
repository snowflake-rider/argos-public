import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createLiveGps } from "./live-gps.mjs"
import { currentLiveStatus } from "../src/lib/live-gps.ts"

const secret = "live-gps-test-only-session-secret-at-least-32-chars"
const token = "live-gps-test-only-upstream-token-at-least-32-chars"
const snapshot = {
  rider_id: 1,
  device: "pi0805",
  status: "live",
  point: { lat: 0, lng: 0, recorded_at_ms: 1791708400000 },
  received_at_ms: 1791708400000,
  age_seconds: 0.2,
  stale_after_ms: 5000,
}
async function cookie(expiresAt = Date.now() + 60_000) {
  return `argos.sid=${encodeURIComponent(
    await sealData(
      {
        user: { id: "test", email: "registered@example.com" },
        expiresAt,
      },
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
        return Response.json(snapshot)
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
test("live GPS rejects anonymous, forged and expired sessions before upstream access", async (t) => {
  const api = await fixture(t)
  for (const session of [undefined, "argos.sid=forged", await cookie(1)])
    assert.equal((await api.request(session)).status, 401)
  assert.equal(api.calls(), 0)
})
test("only verified session email reaches fixed HTTPS API; caller cannot select a rider", async (t) => {
  let seen
  const api = await fixture(t, {
    request: async (url, options) => {
      seen = { url: url.toString(), ...options }
      return Response.json({ ...snapshot, secret: "must not escape" })
    },
  })
  const session = await cookie()
  for (const query of [
    "?user_id=2",
    "?email=other@example.com",
    "?url=http://other",
  ])
    assert.equal((await api.request(session, query)).status, 400)
  assert.equal((await api.request(session, "", "POST")).status, 405)
  assert.equal(seen, undefined)
  const response = await api.request(session, "", "GET", {
    "X-Argos-User-Email": "forged@example.com",
  })
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), snapshot)
  assert.equal(response.headers.get("cache-control"), "private, no-store")
  assert.equal(seen.url, "https://argos-api.example/v1/gps/live")
  assert.equal(seen.headers["X-Argos-User-Email"], "registered@example.com")
  assert.equal(seen.headers.Authorization, `Bearer ${token}`)
  assert.equal(seen.redirect, "error")
})
test("registered access denial and unavailable upstream do not disclose private responses", async (t) => {
  const session = await cookie()
  for (const [upstream, expected] of [
    [403, 403],
    [401, 503],
    [500, 503],
  ]) {
    const api = await fixture(t, {
      request: async () =>
        new Response("private upstream details", { status: upstream }),
    })
    const response = await api.request(session)
    assert.equal(response.status, expected)
    assert.doesNotMatch(await response.text(), /private upstream/)
  }
})
test("no-fix and stale reports never contain a position; invalid and oversized messages rejected", async (t) => {
  const session = await cookie()
  for (const status of ["no_fix", "stale", "waiting", "offline"]) {
    const api = await fixture(t, {
      request: async () => Response.json({ ...snapshot, status, point: null }),
    })
    assert.equal((await (await api.request(session)).json()).point, null)
  }
  for (const data of [
    { ...snapshot, status: "no_fix" },
    { ...snapshot, point: { ...snapshot.point, lat: 91 } },
    { ...snapshot, device: "pi2304" },
    { ...snapshot, age_seconds: 5 },
  ]) {
    const api = await fixture(t, { request: async () => Response.json(data) })
    assert.equal((await api.request(session)).status, 503)
  }
  const large = await fixture(t, {
    request: async () => new Response("x".repeat(17000)),
  })
  assert.equal((await large.request(session)).status, 503)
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
test("browser expires a formerly fresh GPS report even while the next request is pending", () => {
  assert.equal(currentLiveStatus(snapshot, 4799), "live")
  assert.equal(currentLiveStatus(snapshot, 4800), "stale")
  assert.equal(
    currentLiveStatus({ ...snapshot, status: "no_fix", point: null }, 5000),
    "stale"
  )
  assert.equal(
    currentLiveStatus({ ...snapshot, status: "offline", point: null }, 0),
    "offline"
  )
})
