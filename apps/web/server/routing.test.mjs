import assert from "node:assert/strict"
import { once } from "node:events"
import test from "node:test"
import express from "express"
import { sealData } from "iron-session"
import { createRouting } from "./routing.mjs"
import { routeDrafts, pointText, parsePoint, instruction, routeModeText, durationText, fetchRoute, examplePoints, UnsupportedRoutePlanning } from "../src/lib/routing.ts"

const secret = "route-test-only-session-secret-at-least-32-characters"
const token = "route-test-only-upstream-token-at-least-32-characters"
const query =
  "origin_lat=37.650984&origin_lon=126.770795&destination_lat=37.657503&destination_lon=126.766874"
const route = {
  profile: "bicycle",
  source: "mac-osrm",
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

test("anonymous, forged, and expired sessions never reach the routing engine", async (t) => {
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
      assert.deepEqual(options.headers, { Authorization: `Bearer ${token}`, Accept: "application/json" })
      assert.equal(options.redirect, "error")
      assert.ok(options.signal instanceof AbortSignal)
      return Response.json({ ...route, unexpected: token })
    },
  })
  const response = await valid.request(query, session)
  assert.equal(response.status, 200)
  assert.equal(response.headers.get("cache-control"), "no-store")
  assert.deepEqual(await response.json(), route)
  const legacy = { ...route, source: "pi0805" }
  const older = await fixture(t, { request: async () => Response.json(legacy) })
  assert.deepEqual(await (await older.request(query, session)).json(), legacy)
})
test("walking directions survive the proxy and tell the rider when to dismount and resume", async (t) => {
  const [first] = route.steps
  const mixed = { ...route, steps: [
    { ...first, mode: "cycling" },
    { ...first, type: "turn", mode: "pushing bike", name: "Lake Road", modifier: "left", distance_m: 345.5 },
    { ...first, type: "continue", mode: "pushing bike" },
    { ...first, type: "turn", mode: "cycling", modifier: "right" },
    { ...first, type: "arrive", mode: "cycling" },
  ] }
  const api = await fixture(t, { request: async () => Response.json(mixed) })
  const response = await api.request(query, await cookie())
  assert.equal(response.status, 200)
  t.mock.method(globalThis, "fetch", async () => response)
  const result = await fetchRoute(examplePoints, new AbortController().signal)
  assert.deepEqual(result.steps, mixed.steps)
  const [ride, walk, next, resume, end] = result.steps
  assert.equal(routeModeText(result.steps), "Includes walking")
  assert.equal(routeModeText([ride, resume]), "Cycling")
  assert.equal(routeModeText([first]), "Travel mode unavailable")
  assert.equal(instruction(walk, ride), "Dismount and walk your bike. Turn left onto Lake Road")
  assert.equal(instruction(next, walk), "Keep walking your bike. Continue straight")
  assert.equal(instruction(resume, next), "Resume cycling. Turn right")
  assert.equal(instruction(end, next), "Arrive at your destination")
  assert.match(instruction({ ...first, mode: "pushing bike" }), /Dismount/)
})

test("unrecognized travel modes are rejected by both proxy and browser", async (t) => {
  const unsupported = { ...route, steps: [{ ...route.steps[0], mode: "driving" }] }
  const api = await fixture(t, { request: async () => Response.json(unsupported) })
  assert.equal((await api.request(query, await cookie())).status, 503)
  t.mock.method(globalThis, "fetch", async () => Response.json(unsupported))
  await assert.rejects(fetchRoute(examplePoints, new AbortController().signal), /route/i)
})

test("bicycle directions accept at most 4,000,000 bytes of JSON", async (t) => {
  const session = await cookie()
  let body = JSON.stringify(route).padEnd(4_000_000)
  const api = await fixture(t, { request: async () => new Response(body) })
  assert.equal((await api.request(query, session)).status, 200)
  body += " "
  assert.equal((await api.request(query, session)).status, 503)
})
test("bad upstream configuration, failures, and invalid routes reveal no private content", async (t) => {
  const session = await cookie()
  for (const options of [
    { baseUrl: "http://argos-api.example" },
    { baseUrl: "https://user:pass@argos-api.example" },
    { token: "short" },
    { secret: undefined },
    { request: async () => Response.json({ error: token }, { status: 401 }) },
    { request: async () => Response.json({ ...route, source: "untrusted" }) },
    { request: async () => Response.json({ ...route, profile: "driving" }) },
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
    { request: async () => new Response("invalid JSON") },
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

test("a missing Mac route endpoint is distinct from a temporary OSRM failure", async (t) => {
  const session = await cookie()
  for (const [upstream, expected] of [[404, 501], [405, 501], [503, 503]]) {
    const api = await fixture(t, {
      request: async () => new Response("private diagnostic", { status: upstream }),
    })
    const response = await api.request(query, session)
    assert.equal(response.status, expected)
    const { error } = await response.json()
    assert.doesNotMatch(error, /private/i)
    if (upstream === 404) assert.match(error, /does not support route planning/)
  }
})

test("the route planner can distinguish missing support from a retryable failure", async (t) => {
  let status = 501
  t.mock.method(globalThis, "fetch", async () => Response.json({ error: "Route unavailable" }, { status }))
  const calculate = () => fetchRoute(examplePoints, new AbortController().signal)
  await assert.rejects(calculate, UnsupportedRoutePlanning)
  status = 503
  await assert.rejects(calculate, (error) => !(error instanceof UnsupportedRoutePlanning))
})

test("roundabout and rotary exits are not ordinary right turns", () => {
  for (const type of ["exit roundabout", "exit rotary"]) {
    const step = { ...route.steps[0], type, modifier: "right", name: "North Loop" }
    assert.equal(instruction(step), "Exit the roundabout onto North Loop")
    assert.equal(instruction({ ...step, name: "" }), "Exit the roundabout")
  }
})

test("Reverse uses the current drafts, preserves invalid input and keeps labels on unchanged endpoints", () => {
  const edited = ["37.491234, 126.731234", "37.515678, 126.735678"]
  const reversed = routeDrafts(edited, examplePoints, true)
  assert.deepEqual(reversed.drafts, [edited[1], edited[0]])
  assert.deepEqual(reversed.points, [parsePoint(edited[1]), parsePoint(edited[0])])
  assert.deepEqual(reversed.invalid, [false, false])
  const broken = routeDrafts(["incomplete", edited[1]], examplePoints, true)
  assert.deepEqual(broken.drafts, [edited[1], "incomplete"])
  assert.equal(broken.points, null)
  assert.deepEqual(broken.invalid, [false, true])
  const original = examplePoints.map(pointText)
  assert.deepEqual(routeDrafts(original, examplePoints).points, examplePoints)
  assert.deepEqual(routeDrafts(original, examplePoints, true).points, [examplePoints[1], examplePoints[0]])
})

test("the planner distinguishes unsupported HTML replies and rejects malformed routes before rendering", async (t) => {
  let reply
  t.mock.method(globalThis, "fetch", async (_path, options) => {
    assert.ok(options.signal instanceof AbortSignal)
    return reply
  })
  const calculate = () => fetchRoute(examplePoints, new AbortController().signal)
  for (const status of [404, 405, 501]) {
    reply = new Response("<html>upstream diagnostics</html>", { status })
    await assert.rejects(calculate, (error) =>
      error instanceof UnsupportedRoutePlanning && !/html|diagnostic|JSON/.test(error.message))
  }
  for (const bad of [{}, { ...route, steps: [{}] }, { ...route, geometry: { coordinates: [null] } },
    { ...route, steps: [{ ...route.steps[0], distance_m: null, bearing: undefined }] }]) {
    reply = Response.json(bad)
    await assert.rejects(calculate, /route/i)
  }
  reply = Response.json(route)
  assert.deepEqual(await calculate(), route)
})
