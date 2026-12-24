import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createAuth } from "./auth.mjs"
import { createData } from "./data.mjs"

const origin = "https://argos.example"
const secret = "test-only-session-password-at-least-32-characters"
const token = "test-only-upstream-token-at-least-32-characters"
const user = { id: "google-subject", name: "Test Rider", email: "rider@example.com" }

async function cookieFor(expiresAt = Date.now() + 60_000) {
  const sealed = await sealData({ user, expiresAt }, { password: secret, ttl: 3600 })
  return `argos.sid=${encodeURIComponent(sealed)}`
}

async function fixture(t, options = {}) {
  const app = express()
  let calls = 0
  let nonce
  app.use("/api/auth", createAuth({
    clientId: "test-web-client.apps.googleusercontent.com", secret, origins: [origin],
    verifyToken: async () => ({ getPayload: () => ({
      sub: user.id, name: user.name, email: user.email, email_verified: true,
      exp: Math.floor(Date.now() / 1000) + 3600, nonce,
    }) }),
  }).router)
  app.use("/api/data", createData({
    baseUrl: "https://api.example", token, secret,
    request: async () => {
      calls++
      return new Response(null, { headers: { "Content-Type": "application/json" } })
    },
    ...options,
  }).router)
  const server = app.listen(0, "127.0.0.1")
  await once(server, "listening")
  t.after(() => new Promise((resolve) => {
    server.close(resolve)
    server.closeAllConnections()
  }))
  const base = `http://127.0.0.1:${server.address().port}`
  return {
    calls: () => calls,
    request: (path = "/status", { cookie, method = "GET" } = {}) => fetch(`${base}/api/data${path}`, {
      method, headers: cookie ? { Cookie: cookie } : {},
    }),
    signIn: async () => {
      const initial = await fetch(`${base}/api/auth/session`)
      nonce = (await initial.json()).nonce
      const response = await fetch(`${base}/api/auth/google`, {
        method: "POST",
        headers: {
          Origin: origin,
          "Content-Type": "application/json",
          Cookie: initial.headers.get("set-cookie").split(";")[0],
        },
        body: JSON.stringify({ credential: "test-fixture" }),
      })
      assert.equal(response.status, 200)
      return response.headers.get("set-cookie").split(";")[0]
    },
  }
}

test("anonymous, forged, expired and incomplete sessions cannot contact the database", async (t) => {
  const api = await fixture(t)
  for (const cookie of [undefined, "argos.sid=forged", await cookieFor(1), await cookieFor(null)]) {
    const response = await api.request("/status", { cookie })
    assert.equal(response.status, 401)
    assert.equal(response.headers.get("cache-control"), "no-store")
  }
  assert.equal(api.calls(), 0)
})

test("a verified sign-in works with the data endpoint and returns only connectivity", async (t) => {
  const api = await fixture(t)
  const cookie = await api.signIn()
  const response = await api.request("/status", { cookie })
  assert.equal(response.status, 200)
  assert.deepEqual(await response.json(), { connected: true })
  assert.equal(response.headers.get("cache-control"), "no-store")
  assert.equal(api.calls(), 1)
})

test("the upstream token is sent only to the fixed HTTPS API with a timeout and no redirects", async (t) => {
  const api = await fixture(t, { request: async (url, options) => {
    assert.equal(url.href, "https://api.example/v1/gps/latest?user_id=1")
    assert.equal(options.headers.Authorization, `Bearer ${token}`)
    assert.equal(options.method, "HEAD")
    assert.equal(options.redirect, "error")
    assert.equal(options.cache, "no-store")
    assert.ok(options.signal instanceof AbortSignal)
    return new Response(null, { headers: { "Content-Type": "application/json; charset=utf-8" } })
  } })
  assert.equal((await api.request("/status", { cookie: await cookieFor() })).status, 200)
})

test("missing credentials and unsafe upstream URLs fail closed", async (t) => {
  const cookie = await cookieFor()
  for (const options of [
    { token: undefined }, { token: "short" }, { secret: undefined }, { secret: "short" },
    { baseUrl: undefined }, { baseUrl: "http://api.example" },
    { baseUrl: "https://user:password@api.example" },
    { baseUrl: "https://api.example/other" }, { baseUrl: "https://api.example/?destination=other" },
    { baseUrl: "https://api.example/#fragment" },
  ]) {
    const api = await fixture(t, options)
    const response = await api.request("/status", { cookie })
    assert.equal(response.status, 503)
    assert.equal((await response.json()).connected, false)
    assert.equal(api.calls(), 0)
  }
})

test("upstream authentication failures, outages, and invalid responses reveal no upstream content", async (t) => {
  const cookie = await cookieFor()
  for (const request of [
    async () => Response.json({ error: token }, { status: 401 }),
    async () => Response.json({ error: "private database diagnostic" }, { status: 503 }),
    async () => new Response(null, { status: 204 }),
    async () => new Response("not JSON"),
    async () => { throw new Error(`Network error: ${token}`) },
  ]) {
    const api = await fixture(t, { request })
    const response = await api.request("/status", { cookie })
    assert.equal(response.status, 503)
    assert.deepEqual(await response.json(), { connected: false, error: "Argos data is temporarily unavailable." })
  }
})

test("a stalled upstream request is aborted", async (t) => {
  const api = await fixture(t, {
    timeoutMs: 10,
    request: (_url, { signal }) => new Promise((_resolve, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason), { once: true })
    }),
  })
  const response = await api.request("/status", { cookie: await cookieFor() })
  assert.equal(response.status, 503)
})

test("server diagnostics expose only failure categories and allowlisted network codes", async (t) => {
  const warnings = []
  t.mock.method(console, "warn", (...args) => warnings.push(args))
  const cookie = await cookieFor()
  for (const code of ["ENOTFOUND", token]) {
    const api = await fixture(t, { request: async () => {
      throw new Error(`Private error: ${token}`, {
        cause: { code, message: user.email },
      })
    } })
    const response = await api.request("/status", { cookie })
    assert.equal(response.status, 503)
    assert.deepEqual(await response.json(), {
      connected: false, error: "Argos data is temporarily unavailable.",
    })
  }
  assert.deepEqual(warnings.map((entry) => entry[1].code), ["ENOTFOUND", "UNKNOWN"])
  const output = JSON.stringify(warnings)
  for (const sensitive of [token, user.email, cookie, "Private error"]) {
    assert.ok(!output.includes(sensitive))
  }
})

test("the connection endpoint cannot proxy rider data or make writes", async (t) => {
  const api = await fixture(t)
  const cookie = await cookieFor()
  assert.equal((await api.request("/users", { cookie })).status, 404)
  assert.equal((await api.request("/status?user_id=2", { cookie })).status, 400)
  const response = await api.request("/status", { cookie, method: "POST" })
  assert.equal(response.status, 405)
  assert.equal(response.headers.get("allow"), "GET, HEAD")
  assert.equal(api.calls(), 0)
})
