import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createRouting } from "./routing.mjs"
import { parsePoint, instruction, durationText } from "../src/lib/routing.ts"

const secret = "route-test-only-session-secret-at-least-32-characters"
const token = "route-test-only-upstream-token-at-least-32-characters"
const query =
  "origin_lat=37.650984&origin_lon=126.770795&destination_lat=37.657503&destination_lon=126.766874"
const route = {
  profile: "bicycle",
  source: "pi0805",
  distance_m: 1189.4,
  duration_s: 347,
  geometry: {
    type: "LineString",
    coordinates: [
      [126.770795, 37.650984],
      [126.766874, 37.657503],
    ],
  },
  waypoints: [
    [126.770795, 37.650984],
    [126.766874, 37.657503],
  ],
  steps: [
    {
      name: "",
      type: "depart",
      modifier: "",
      bearing: 21,
      exit: 0,
      distance_m: 2.3,
      location: [126.770795, 37.650984],
    },
  ],
}

async function cookie(expiresAt = Date.now() + 60_000) {
  return `argos.sid=${encodeURIComponent(await sealData({ user: { id: "test", email: "rider@example.com" }, expiresAt }, { password: secret, ttl: 3600 }))}`
}
async function fixture(t, options = {}) {
  let calls = 0
  const app = express()
  app.use(
    "/api/route",
    createRouting({
      baseUrl: "https://argos-api.example",
      token,
      secret,
      request: async () => {
        calls++
        return Response.json(route)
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
    request: (params = query, session, method = "GET") =>
      fetch(`http://127.0.0.1:${server.address().port}/api/route?${params}`, {
        method,
        headers: session ? { Cookie: session } : {},
      }),
  }
}

test("anonymous, forged, and expired sessions never reach the Pi", async (t) => {
  const api = await fixture(t)
  for (const session of [undefined, "argos.sid=forged", await cookie(1)]) {
    assert.equal((await api.request(query, session)).status, 401)
  }
  assert.equal(api.calls(), 0)
})
test("only valid unique coordinates reach a fixed authenticated HTTPS endpoint", async (t) => {
  const session = await cookie()
  const invalid = await fixture(t)
  for (const params of [
    "",
    query + "&origin_lat=1",
    query + "&url=http://other",
    query.replace("37.650984", "NaN"),
    query.replace("37.650984", "91"),
    query.replace("37.650984", ""),
  ]) {
    assert.equal((await invalid.request(params, session)).status, 400)
  }
  assert.equal((await invalid.request(query, session, "POST")).status, 405)
  assert.equal(invalid.calls(), 0)
  const valid = await fixture(t, {
    request: async (url, options) => {
      assert.equal(url.origin, "https://argos-api.example")
      assert.equal(url.pathname, "/v1/route")
      assert.equal(url.searchParams.get("origin_lon"), "126.7707950")
      assert.equal(options.headers.Authorization, `Bearer ${token}`)
      assert.equal(options.redirect, "error")
      assert.ok(options.signal instanceof AbortSignal)
      return Response.json({ ...route, unexpected: token })
    },
  })
  const response = await valid.request(query, session)
  assert.equal(response.status, 200)
  assert.equal(response.headers.get("cache-control"), "no-store")
  assert.deepEqual(await response.json(), route)
})
test("bad upstream configuration, failures, and invalid routes reveal no private content", async (t) => {
  const session = await cookie()
  for (const options of [
    { baseUrl: "http://argos-api.example" },
    { baseUrl: "https://user:pass@argos-api.example" },
    { token: "short" },
    { secret: undefined },
    { request: async () => Response.json({ error: token }, { status: 401 }) },
    {
      request: async () =>
        Response.json({
          ...route,
          geometry: {
            type: "LineString",
            coordinates: [
              [999, 37],
              [127, 37],
            ],
          },
        }),
    },
    { request: async () => new Response("x".repeat(4_000_001)) },
    {
      timeoutMs: 10,
      request: (_url, { signal }) =>
        new Promise((_resolve, reject) =>
          signal.addEventListener("abort", () => reject(signal.reason), {
            once: true,
          })
        ),
    },
  ]) {
    const api = await fixture(t, options)
    const response = await api.request(query, session)
    assert.equal(response.status, 503)
    assert.ok(!(await response.text()).includes(token))
  }
  const api = await fixture(t, {
    request: async () => Response.json({ error: "private" }, { status: 422 }),
  })
  const response = await api.request(query, session)
  assert.equal(response.status, 422)
  assert.match((await response.json()).error, /South Korea/)
})
test("coordinate entry, time and turn descriptions handle real OSRM cases", () => {
  assert.deepEqual(parsePoint("37.650984, 126.770795"), {
    lat: 37.650984,
    lng: 126.770795,
    label: "Custom location",
  })
  for (const invalid of [
    "",
    ",",
    "37.6,",
    "37.6,127,1",
    "91,127",
    "37,181",
    "NaN,127",
  ])
    assert.equal(parsePoint(invalid), null)
  assert.equal(durationText(347), "6 min")
  assert.equal(durationText(3600), "1 hr")
  assert.equal(instruction(route.steps[0]), "Head north")
  assert.equal(
    instruction({
      ...route.steps[0],
      type: "turn",
      modifier: "left",
      name: "Hosu-ro",
    }),
    "Turn left onto Hosu-ro"
  )
  assert.equal(
    instruction({ ...route.steps[0], type: "roundabout", exit: 2 }),
    "At the roundabout, take exit 2"
  )
  assert.equal(
    instruction({ ...route.steps[0], type: "arrive" }),
    "Arrive at your destination"
  )
})
