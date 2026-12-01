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
  return async (path, { cookie, body, origin: requestOrigin = origin, method = "GET" } = {}) => {
    const headers = {}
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
  const signedInCookie = cookieFrom(response)
  assert.notEqual(signedInCookie, initialCookie)
  assert.ok(!signedInCookie.includes(profile.email))
  assert.ok(!signedInCookie.includes("test-fixture"))

  const otherInstance = await fixture(t)
  const restored = await (await otherInstance("/session", { cookie: signedInCookie })).json()
  assert.deepEqual(restored.user, profile)
  assert.equal(restored.nonce, null)
  assert.equal((await request("/google", { method: "POST", cookie: signedInCookie, body: { credential: "test-fixture" } })).status, 400)

  const logout = await otherInstance("/logout", { method: "POST", cookie: signedInCookie })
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
