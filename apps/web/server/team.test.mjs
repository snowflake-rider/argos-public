import assert from "node:assert/strict"
import { once } from "node:events"
import { readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createAuth } from "./auth.mjs"
import { createRider } from "./rider.mjs"

const secret = "team-test-only-session-secret-at-least-32-chars"
const token = "team-test-only-upstream-token-at-least-32-chars"
const riders = [
  { rider_id: 1, name: "KHS", device: "pi0805" },
  { rider_id: 2, name: "LJH", device: "pi2305" },
]
const emails = ["rider1@example.com", "rider2@example.com"]
const latest = (rider) => ({
  user_id: rider.rider_id, device: rider.device, has_fix: true, stale: false,
  point: {
    latitude_deg: 0, longitude_deg: 0, fix_quality: 1, recorded_at: new Date().toISOString(),
    received_at: new Date().toISOString(), source_session_id: "private",
  },
  age_seconds: 0.2,
})
const head = () => new Response(null, { headers: { "Content-Type": "application/json" } })

async function cookie(email = emails[0], expiresAt = Date.now() + 60_000) {
  return `argos.sid=${encodeURIComponent(await sealData({
    user: { id: "test", email }, expiresAt,
  }, { password: secret, ttl: 3600 }))}`
}

async function fixture(t, options = {}) {
  const { request: upstream, auth, ...rest } = options
  const seen = []
  const app = express()
  if (auth) app.use("/api/auth", createAuth({ secret, ...auth }).router)
  app.use("/api/team", createRider({
    resource: "team", baseUrl: "https://mac.example", token, secret,
    request: async (url, opts) => {
      seen.push({ url: String(url), ...opts })
      if (upstream) return upstream(url, opts)
      return opts.method === "HEAD" ? head() : Response.json(latest(riders[emails.indexOf(opts.headers["X-Argos-User-Email"])]))
    }, ...rest,
  }).router)
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(() => new Promise((resolve) => { server.close(resolve); server.closeAllConnections() }))
  return {
    seen,
    auth: (path, init) => fetch(`http://127.0.0.1:${server.address().port}/api/auth/${path}`, init),
    request: (session, query = "", method = "GET", headers = {}) =>
      fetch(`http://127.0.0.1:${server.address().port}/api/team${query}`, {
        method, headers: { ...(session ? { Cookie: session } : {}), ...headers },
      }),
  }
}

test("sign-in and session restoration return only the signed-in rider's display name", async (t) => {
  const origin = "https://argos.example"
  let identity
  const api = await fixture(t, { auth: {
    origins: [origin], clientId: "test-web-client.apps.googleusercontent.com",
    verifyToken: async () => ({ getPayload: () => identity }),
  } })
  for (const [index, email] of emails.entries()) {
    const initial = await api.auth("session")
    identity = {
      sub: "test-subject", name: "Google profile", email: email.toUpperCase(),
      email_verified: true, nonce: (await initial.json()).nonce, exp: Math.floor(Date.now() / 1000) + 600,
    }
    const signedIn = await api.auth("google", {
      method: "POST", body: JSON.stringify({ credential: "test" }),
      headers: { Origin: origin, Cookie: initial.headers.get("set-cookie").split(";")[0],
        "Content-Type": "application/json" },
    })
    assert.equal(signedIn.status, 200)
    const restored = await api.auth("session", {
      headers: { Cookie: signedIn.headers.get("set-cookie").split(";")[0] },
    })
    for (const response of [signedIn, restored]) {
      const data = await response.json()
      assert.ok(data.user.name === riders[index].name)
      assert.ok(data.user.email === identity.email)
      assert.ok(!JSON.stringify(data).toLowerCase().includes(emails[1 - index]))
    }
  }
})

test("browser sources do not contain registered rider addresses", () => {
  const src = join(import.meta.dirname, "../src")
  for (const path of readdirSync(src, { recursive: true })) {
    if (!/\.[cm]?[jt]sx?$/.test(path)) continue
    const text = readFileSync(join(src, path), "utf8").toLowerCase()
    assert.ok(emails.every((email) => !text.includes(email)), `Registered rider address in ${path}`)
  }
})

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
    const data = await response.json()
    const partner = riders[1 - self]
    const gps = data.members[0].gps
    assert.deepEqual(data, { team: { id: "argos-duo", name: "Argos Team" },
      self: riders[self], members: [{ ...partner, gps }] })
    assert.equal(gps.status, "live")
    assert.equal(gps.rider_id, partner.rider_id)
    assert.equal(gps.device, partner.device)
    assert.equal(gps.point.lat, 0)
    assert.equal(gps.point.lng, 0)
    assert.doesNotMatch(JSON.stringify(data), /private|@/)
    assert.equal(response.headers.get("cache-control"), "private, no-store")
    assert.equal(api.seen.length, (self + 1) * 2)
    const [check, read] = api.seen.slice(-2)
    assert.equal(check.method, "HEAD")
    assert.equal(read.method, "GET")
    assert.equal(check.signal, read.signal)
    for (const [call, index] of [[check, self], [read, 1 - self]]) {
      assert.equal(call.url, `https://mac.example/v1/gps/latest?user_id=${riders[index].rider_id}&source=pi`)
      assert.equal(call.headers["X-Argos-User-Email"], emails[index])
      assert.equal(call.headers.Authorization, `Bearer ${token}`)
      assert.equal(call.redirect, "error")
      assert.equal(call.cache, "no-store")
    }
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

test("a failed viewer check never fetches the partner's position", async (t) => {
  for (const status of [200, 401, 403, 404, 500]) {
    const api = await fixture(t, { request: async () => new Response(null, { status }) })
    const response = await api.request(await cookie())
    assert.equal(response.status, status === 403 ? 403 : 503)
    assert.equal(api.seen.length, 1)
    assert.equal(api.seen[0].method, "HEAD")
  }
})

test("a missing or inactive partner has no GPS, while a delayed fix has no marker", async (t) => {
  const inactive = await fixture(t, {
    request: async (_url, opts) => opts.method === "HEAD" ? head() : new Response(null, { status: 403 }),
  })
  const response = await inactive.request(await cookie())
  assert.equal(response.status, 200)
  assert.deepEqual((await response.json()).members, [{ ...riders[1], gps: null }])

  const delayed = await fixture(t, {
    request: async (_url, opts) => opts.method === "HEAD" ? head()
      : Response.json({ ...latest(riders[1]), age_seconds: 5 }),
  })
  const gps = (await (await delayed.request(await cookie())).json()).members[0].gps
  assert.equal(gps.status, "stale")
  assert.equal(gps.point, null)
})

test("only the assigned partner's current Pi may supply a team position", async (t) => {
  const good = latest(riders[1])
  for (const sample of [
    latest(riders[0]),
    { ...good, user_id: 1 },
    { ...good, device: "pi2304" },
    { ...good, device: "iphone23" },
    { ...good, device: undefined },
    { ...good, point: { ...good.point, latitude_deg: 91 } },
    { ...good, point: { ...good.point, longitude_deg: -181 } },
    { ...good, private: "x".repeat(16385) },
  ]) {
    const api = await fixture(t, {
      request: async (_url, opts) => opts.method === "HEAD" ? head() : Response.json(sample),
    })
    assert.equal((await api.request(await cookie())).status, 503)
  }
})

test("bad configuration and partner request failures remain private", async (t) => {
  for (const options of [
    { baseUrl: "http://mac.example" },
    { baseUrl: "https://mac.example/private" },
    ...[401, 404, 500].map((status) => ({
      request: async (_url, opts) => opts.method === "HEAD" ? head()
        : new Response("private upstream data", { status }),
    })),
  ]) {
    const api = await fixture(t, options)
    const response = await api.request(await cookie())
    assert.equal(response.status, 503)
    assert.doesNotMatch(await response.text(), /private upstream data/)
  }
})
