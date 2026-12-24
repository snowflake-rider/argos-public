import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createAuth } from "./auth.mjs"

const clientId = "test-web-client.apps.googleusercontent.com"
const origin = "https://argos.example"
const secret = "test-only-session-password-at-least-32-characters"
const profile = { id: "google-subject", name: "Test Rider", email: "rider@example.com" }

async function fixture(t, options = {}) {
  const app = express()
  app.use("/api/auth", createAuth({ clientId, secret, origins: [origin], ...options }).router)
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(() => new Promise((resolve) => {
    server.close(resolve)
    server.closeAllConnections()
  }))
  const base = `http://127.0.0.1:${server.address().port}/api/auth`
  return async (path, { cookie, body, origin: requestOrigin = origin, method = "GET", version } = {}) => {
    const headers = {}
    if (version) headers["X-Argos-Session-Version"] = version
    if (cookie) headers.Cookie = cookie
    if (requestOrigin) headers.Origin = requestOrigin
    if (body !== undefined) headers["Content-Type"] = "application/json"
    return fetch(base + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  }
}

function cookieFrom(response) {
  return response.headers.get("set-cookie")?.split(";")[0]
}

function payload(nonce, changes = {}) {
  return {
    sub: profile.id,
    name: profile.name,
    email: profile.email,
    email_verified: true,
    exp: Math.floor(Date.now() / 1000) + 3600,
    nonce,
    ...changes,
  }
}

test("missing configuration stays signed out and cannot authenticate", async (t) => {
  const request = await fixture(t, { clientId: undefined })
  const response = await request("/session")
  assert.deepEqual(await response.json(), { clientId: null, nonce: null, user: null })
  assert.equal(response.headers.get("cache-control"), "no-store")
  assert.equal((await request("/google", { method: "POST", body: { credential: "fake" } })).status, 503)
})

test("a new sign-in has a nonce bound to an HttpOnly, SameSite cookie", async (t) => {
  const request = await fixture(t, { secure: true })
  const response = await request("/session")
  const session = await response.json()
  assert.match(session.nonce, /^[a-f0-9]{64}$/)
  assert.equal(session.clientId, clientId)
  assert.equal(session.user, null)
  const cookie = response.headers.get("set-cookie")
  assert.match(cookie, /HttpOnly/)
  assert.match(cookie, /SameSite=Lax/)
  assert.match(cookie, /Secure/)
  assert.ok(!cookie.includes(session.nonce))
})

test("cross-origin and missing-origin POST requests are rejected", async (t) => {
  const request = await fixture(t)
  for (const requestOrigin of ["https://attacker.example", null]) {
    const response = await request("/google", { method: "POST", origin: requestOrigin, body: { credential: "fake" } })
    assert.equal(response.status, 403)
    assert.equal((await request("/logout", { method: "POST", origin: requestOrigin })).status, 403)
  }
})

test("a credential without its sign-in cookie is rejected", async (t) => {
  const request = await fixture(t)
  assert.equal((await request("/google", { method: "POST", body: { credential: "fake" } })).status, 400)
})

test("verification errors never create a signed-in user", async (t) => {
  const request = await fixture(t, { verifyToken: async () => { throw new Error("Invalid signature or audience") } })
  const initial = await request("/session")
  const cookie = cookieFrom(initial)
  const response = await request("/google", { method: "POST", cookie, body: { credential: "invalid-token" } })
  assert.equal(response.status, 401)
  assert.equal((await (await request("/session", { cookie })).json()).user, null)
})

test("expired, unverified, and nonce-mismatched identities are rejected", async (t) => {
  for (const changes of [{ nonce: "wrong-nonce" }, { exp: 1 }, { email_verified: false }]) {
    let nonce
    const request = await fixture(t, { verifyToken: async () => ({ getPayload: () => payload(nonce, changes) }) })
    const initial = await request("/session")
    nonce = (await initial.json()).nonce
    const response = await request("/google", { method: "POST", cookie: cookieFrom(initial), body: { credential: "test-fixture" } })
    assert.equal(response.status, 401)
  }
})

test("verified identity persists across server instances and sign-out clears the cookie", async (t) => {
  let nonce
  const request = await fixture(t, {
    verifyToken: async (credential, audience) => {
      assert.equal(credential, "test-fixture")
      assert.equal(audience, clientId)
      return { getPayload: () => payload(nonce) }
    },
  })
  const initial = await request("/session")
  nonce = (await initial.json()).nonce
  const initialCookie = cookieFrom(initial)
  const response = await request("/google", { method: "POST", cookie: initialCookie, body: { credential: "test-fixture" } })
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { user: profile })
  const version = response.headers.get("X-Argos-Session-Version")
  assert.match(version, /^[A-Za-z0-9_-]{43}$/)
  const remaining = Number(response.headers.get("X-Argos-Session-Remaining-Ms"))
  assert.ok(remaining > 0 && remaining <= 3600000)
  assert.equal(initial.headers.has("X-Argos-Session-Remaining-Ms"), false)
  assert.equal(initial.headers.has("X-Argos-Session-Version"), false)
  const signedInCookie = cookieFrom(response)
  assert.notEqual(signedInCookie, initialCookie)
  assert.ok(!signedInCookie.includes(profile.email))
  assert.ok(!signedInCookie.includes("test-fixture"))

  const otherInstance = await fixture(t)
  const restore = await otherInstance("/session", { cookie: signedInCookie })
  assert.equal(restore.headers.get("X-Argos-Session-Version"), version)
  const restoredMs = Number(restore.headers.get("X-Argos-Session-Remaining-Ms"))
  assert.ok(restoredMs > 0 && restoredMs <= remaining)
  const restored = await restore.json()
  assert.deepEqual(restored.user, profile)
  assert.equal(restored.nonce, null)
  assert.equal((await request("/google", { method: "POST", cookie: signedInCookie, body: { credential: "test-fixture" } })).status, 400)

  const stale = await otherInstance("/logout", { method: "POST", cookie: signedInCookie, version: "obsolete" })
  assert.equal(stale.status, 401)
  assert.equal(stale.headers.has("set-cookie"), false)
  const logout = await otherInstance("/logout", { method: "POST", cookie: signedInCookie, version })
  assert.equal(logout.status, 204)
  assert.match(logout.headers.get("set-cookie"), /Max-Age=0/)
  assert.equal((await (await request("/session")).json()).user, null)
})

test("tampered cookies cannot restore an identity", async (t) => {
  const request = await fixture(t)
  const response = await request("/session", { cookie: "argos.sid=forged-user" })
  assert.equal((await response.json()).user, null)
})

test("a session cannot outlive the verified Google credential", async (t) => {
  const request = await fixture(t)
  const sealed = await sealData({ user: profile, expiresAt: Date.now() - 1 }, { password: secret, ttl: 3600 })
  const response = await request("/session", { cookie: `argos.sid=${encodeURIComponent(sealed)}` })
  const session = await response.json()
  assert.equal(session.user, null)
  assert.ok(session.nonce)
})

test("oversized credentials are rejected without leaking parser errors", async (t) => {
  const request = await fixture(t)
  const response = await request("/google", { method: "POST", body: { credential: "x".repeat(20_000) } })
  assert.equal(response.status, 413)
  assert.deepEqual(Object.keys(await response.json()), ["error"])
})

test("a browser refreshes once on account change and drops late replies from its old session", async (t) => {
  const { readSession, fetchAsUser, sessionChanged } = await import("../src/lib/auth.ts")
  const events = new EventTarget()
  const oldWindow = globalThis.window
  globalThis.window = events
  t.after(() => {
    if (oldWindow === undefined) delete globalThis.window
    else globalThis.window = oldWindow
  })
  const first = "a".repeat(43), second = "b".repeat(43)
  let version = first, reloads = 0, complete
  const seen = []
  events.addEventListener(sessionChanged, () => { reloads++ })
  t.mock.method(globalThis, "fetch", async (path, options) => {
    if (path === "/api/auth/session")
      return Response.json({ user: profile }, { headers: {
        "X-Argos-Session-Version": version, "X-Argos-Session-Remaining-Ms": "60000"
      } })
    const headers = new Headers(options.headers)
    seen.push({ version: headers.get("X-Argos-Session-Version"), mime: headers.get("Content-Type") })
    if (path === "/api/ride" && options.method === "POST")
      return new Promise((resolve) => { complete = () => resolve(Response.json({ ride: "old" })) })
    return new Response(null, { status: version === first ? 401 : 200 })
  })
  await readSession()
  const oldWrite = fetchAsUser("/api/ride", { method: "POST", headers: { "Content-Type": "application/json" } })
  const stale = await Promise.allSettled([fetchAsUser("/api/team"), fetchAsUser("/api/sensors")])
  assert.equal(stale.filter((r) => r.status === "fulfilled" && r.value.status === 401).length, 2)
  assert.equal(reloads, 1)
  assert.deepEqual(seen[0], { version: first, mime: "application/json" })
  await assert.rejects(fetchAsUser("/api/ride", { method: "POST" }), { name: "AbortError" })
  assert.equal(seen.length, 3)
  version = second
  await readSession()
  complete()
  await assert.rejects(oldWrite, { name: "AbortError" })
  assert.equal((await fetchAsUser("/api/ride")).status, 200)
  assert.equal(seen.at(-1).version, second)

  // If a proxy keeps returning 401 but session checks succeed, stop after
  // one automatic reload. Only a deliberate retry should reopen the app.
  version = first
  await readSession()
  assert.equal((await fetchAsUser("/api/ride")).status, 401)
  await assert.rejects(readSession(), /sign-in/i)
  assert.equal(reloads, 2)
  assert.deepEqual((await readSession()).user, profile)
})

test("a canceled feed's late 401 cannot interrupt ride polling", async (t) => {
  const { readSession, fetchAsUser } = await import("../src/lib/auth.ts")
  const headers = { "X-Argos-Session-Version": "f".repeat(43), "X-Argos-Session-Remaining-Ms": "60000" }
  const controller = new AbortController()
  t.mock.method(globalThis, "fetch", async (path) => {
    if (path === "/api/auth/session") return Response.json({ user: profile }, { headers })
    return new Response(null, { status: path === "/api/team" ? 401 : 200 })
  })
  await readSession()
  const team = fetchAsUser("/api/team", { signal: controller.signal })
  controller.abort()
  await team
  assert.equal((await fetchAsUser("/api/ride")).status, 200)
})

test("session checks account for time in transit and reject expired or unbound identities", async (t) => {
  const { readSession } = await import("../src/lib/auth.ts")
  let remaining = "60000", version = "x".repeat(43)
  let time = Date.now()
  t.mock.method(Date, "now", () => time)
  t.mock.method(globalThis, "fetch", async (_path, options) => {
    assert.ok(options.signal instanceof AbortSignal)
    const headers = { "X-Argos-Session-Remaining-Ms": remaining }
    if (version) headers["X-Argos-Session-Version"] = version
    time += 123
    return Response.json({ user: profile }, { headers })
  })
  const start = time
  const good = await readSession()
  assert.equal(good.validUntil, start + 60000)
  assert.equal(good.version, version)
  for (remaining of ["0", "100", "-1", "NaN", "3600001"]) await assert.rejects(readSession())
  remaining = "60000"
  for (version of [null, "wrong"]) await assert.rejects(readSession())
})

test("checking an unchanged session keeps an in-flight ride reply valid", async (t) => {
  const { readSession, fetchAsUser } = await import("../src/lib/auth.ts")
  const headers = { "X-Argos-Session-Version": "c".repeat(43), "X-Argos-Session-Remaining-Ms": "60000" }
  let finish
  t.mock.method(globalThis, "fetch", async (path) => path === "/api/auth/session"
    ? Response.json({ user: profile }, { headers })
    : new Promise((resolve) => { finish = () => resolve(Response.json({ ok: true })) }))
  await readSession()
  const pending = fetchAsUser("/api/ride", { method: "POST" })
  await readSession()
  finish()
  assert.deepEqual(await (await pending).json(), { ok: true })
})

test("a later tab return supersedes a delayed session check without publishing the older account", async (t) => {
  const { readSession } = await import("../src/lib/auth.ts")
  const reply = (version) => Response.json({ user: profile }, { headers: {
    "X-Argos-Session-Version": version.repeat(43), "X-Argos-Session-Remaining-Ms": "60000"
  } })
  let finish, requests = 0
  t.mock.method(globalThis, "fetch", async () => {
    requests++
    if (requests === 1) return new Promise((resolve) => { finish = () => resolve(reply("d")) })
    return reply("e")
  })
  const first = readSession()
  const concurrent = readSession()
  assert.equal(requests, 1)
  const latest = readSession(true)
  finish()
  for (const result of await Promise.all([first, concurrent, latest])) assert.equal(result.version, "e".repeat(43))
  assert.equal(requests, 2)
})
