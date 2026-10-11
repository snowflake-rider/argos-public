import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createRider } from "./rider.mjs"

const secret = "team-test-only-session-secret-at-least-32-chars"
const token = "team-test-only-upstream-token-at-least-32-chars"
const riders = [
  { rider_id: 1, name: "KHS", device: "pi0805" },
  { rider_id: 2, name: "LJH", device: "pi2304" },
]
const emails = ["rider1@example.com", "rider2@example.com"]
const gps = (rider) => ({
  rider_id: rider.rider_id, device: rider.device, status: "live",
  point: { lat: 0, lng: 0, recorded_at_ms: 1791708400000 },
  received_at_ms: 1791708400000, age_seconds: 0.2, stale_after_ms: 5000,
})
const team = (self = 0) => ({
  team: { id: "argos-duo", name: "Argos Team" }, self: riders[self],
  members: [{ ...riders[1 - self], gps: gps(riders[1 - self]) }],
})

async function cookie(email = emails[0], expiresAt = Date.now() + 60_000) {
  return `argos.sid=${encodeURIComponent(await sealData({
    user: { id: "test", email }, expiresAt,
  }, { password: secret, ttl: 3600 }))}`
}

async function fixture(t, options = {}) {
  const seen = []
  const app = express()
  app.use("/api/team", createRider({
    resource: "team", baseUrl: "https://mac.example", token, secret,
    request: async (url, opts) => {
      seen.push({ url: String(url), ...opts })
      return Response.json(team(emails.indexOf(opts.headers["X-Argos-User-Email"])))
    }, ...options,
  }).router)
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(() => new Promise((resolve) => { server.close(resolve); server.closeAllConnections() }))
  return {
    seen,
    request: (session, query = "", method = "GET", headers = {}) =>
      fetch(`http://127.0.0.1:${server.address().port}/api/team${query}`, {
        method, headers: { ...(session ? { Cookie: session } : {}), ...headers },
      }),
  }
}

test("team GPS rejects missing, forged, expired and unrelated sessions before upstream access", async (t) => {
  const api = await fixture(t)
  for (const session of [undefined, "argos.sid=forged", await cookie(emails[0], 1)])
    assert.equal((await api.request(session)).status, 401)
  for (const email of ["outsider@example.com", "constructor", "toString"])
    assert.equal((await api.request(await cookie(email))).status, 403)
  assert.equal(api.seen.length, 0)
})

test("each verified teammate sees only their partner through a fixed private HTTPS endpoint", async (t) => {
  const api = await fixture(t)
  for (let self = 0; self < emails.length; self++) {
    const response = await api.request(await cookie(` ${emails[self].toUpperCase()} `), "", "GET", {
      "X-Argos-User-Email": emails[1 - self],
    })
    assert.equal(response.status, 200)
    assert.deepEqual(await response.json(), team(self))
    assert.equal(response.headers.get("cache-control"), "private, no-store")
    assert.equal(api.seen[self].url, "https://mac.example/v1/team")
    assert.equal(api.seen[self].headers["X-Argos-User-Email"], emails[self])
    assert.equal(api.seen[self].headers.Authorization, `Bearer ${token}`)
    assert.equal(api.seen[self].redirect, "error")
  }
})

test("callers cannot select team members, provide a cursor or mutate the team", async (t) => {
  const api = await fixture(t)
  const session = await cookie()
  for (const query of ["?user_id=2", "?email=rider2@example.com", "?cursor=YWJj", "?url=http://other"])
    assert.equal((await api.request(session, query)).status, 400)
  for (const method of ["POST", "PATCH", "DELETE"])
    assert.equal((await api.request(session, "", method)).status, 405)
  assert.equal(api.seen.length, 0)
})

test("team results must match the signed-in viewer and exact partner identity", async (t) => {
  const good = team()
  const peer = good.members[0]
  for (const data of [
    team(1),
    { ...good, team: { ...good.team, id: "other-team" } },
    { ...good, self: { ...good.self, name: "Other" } },
    { ...good, members: [] },
    { ...good, members: [peer, peer] },
    { ...good, members: [{ ...peer, rider_id: 3 }] },
    { ...good, members: [{ ...peer, device: "pi0805" }] },
    { ...good, members: [{ ...peer, name: "Other" }] },
    { ...good, members: [{ ...peer, gps: gps(riders[0]) }] },
  ]) {
    const api = await fixture(t, { request: async () => Response.json(data) })
    assert.equal((await api.request(await cookie())).status, 503)
  }
})

test("inactive partners and non-live GPS have no position; extra private fields are stripped", async (t) => {
  const good = team()
  const peer = good.members[0]
  for (const snapshot of [null, ...["no_fix", "stale", "waiting", "offline"].map((status) => ({
    ...peer.gps, status, point: null,
  }))]) {
    const expected = { ...good, members: [{ ...peer, gps: snapshot }] }
    const api = await fixture(t, { request: async () => Response.json({
      ...expected, private: "hidden", self: { ...good.self, private: "hidden" },
      members: [{ ...peer, private: "hidden", gps: snapshot === null ? null : { ...snapshot, private: "hidden" } }],
    }) })
    const response = await api.request(await cookie())
    assert.equal(response.status, 200)
    assert.deepEqual(await response.json(), expected)
  }
})

test("invalid or stale teammate coordinates fail closed", async (t) => {
  const good = team()
  const peer = good.members[0]
  for (const snapshot of [
    { ...peer.gps, age_seconds: 5 },
    { ...peer.gps, age_seconds: -1 },
    { ...peer.gps, age_seconds: null },
    { ...peer.gps, received_at_ms: null },
    { ...peer.gps, stale_after_ms: 60000 },
    { ...peer.gps, status: "no_fix" },
    { ...peer.gps, point: { ...peer.gps.point, lat: 91 } },
    { ...peer.gps, point: { ...peer.gps.point, lng: -181 } },
    { ...peer.gps, point: { ...peer.gps.point, recorded_at_ms: 0 } },
  ]) {
    const api = await fixture(t, { request: async () => Response.json({
      ...good, members: [{ ...peer, gps: snapshot }],
    }) })
    assert.equal((await api.request(await cookie())).status, 503)
  }
})

test("upstream failure, unsafe configuration and oversized team responses remain private", async (t) => {
  for (const [options, status] of [
    [{ baseUrl: "http://mac.example" }, 503],
    [{ baseUrl: "https://mac.example/private" }, 503],
    [{ request: async () => new Response("private upstream data", { status: 403 }) }, 403],
    [{ request: async () => new Response("private upstream data", { status: 404 }) }, 503],
    [{ request: async () => new Response("private upstream data", { status: 500 }) }, 503],
    [{ request: async () => new Response("x".repeat(16385)) }, 503],
  ]) {
    const api = await fixture(t, options)
    const response = await api.request(await cookie())
    assert.equal(response.status, status)
    assert.doesNotMatch(await response.text(), /private upstream data/)
  }
})
