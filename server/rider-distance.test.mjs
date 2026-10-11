import assert from "node:assert/strict"
import test from "node:test"
import { riderDistance } from "../src/lib/rider-distance.ts"

const point = (lat, lng) => ({ lat, lng, recorded_at_ms: 1791708400000 })
const origin = point(0, 0)
const uwb = (value, options = {}) => ({ available: true, value, unit: "m", ...options })

test("fresh UWB takes precedence over GPS and preserves a valid zero range", () => {
  assert.deepEqual(riderDistance(uwb(3.25), origin, point(0, 1)), {
    meters: 3.25, source: "uwb",
  })
  assert.deepEqual(riderDistance(uwb(0), null, null), {
    meters: 0, source: "uwb",
  })
})

test("GPS distance is straight line, handles colocated riders and crosses the date line", () => {
  const degree = riderDistance(null, origin, point(0, 1))
  assert.equal(degree.source, "gps")
  assert.ok(Math.abs(degree.meters - 111_195.08) < 0.01)
  assert.deepEqual(riderDistance(null, point(37.6, 126.7), point(37.6, 126.7)), {
    meters: 0, source: "gps",
  })
  const crossing = riderDistance(null, point(0, 179.5), point(0, -179.5))
  assert.ok(Math.abs(crossing.meters - degree.meters) < 0.01)
  const antipodal = riderDistance(null, origin, point(0, 180))
  assert.ok(Number.isFinite(antipodal.meters))
  assert.ok(Math.abs(antipodal.meters - 20_015_114.44) < 0.01)
})

test("unavailable, stale and invalid UWB fall back to fresh GPS without treating missing range as zero", () => {
  const expected = riderDistance(null, origin, point(0, 1))
  for (const reading of [
    null,
    uwb(12, { available: false }),
    uwb(null),
    uwb(-1),
    uwb(NaN),
    uwb(Infinity),
    uwb(12, { unit: "cm" }),
    uwb(12, { unit: null }),
  ]) {
    assert.deepEqual(riderDistance(reading, origin, point(0, 1)), expected)
    assert.equal(riderDistance(reading, null, null), null)
  }
})

test("GPS fallback needs both valid positions and accepts coordinate boundary values", () => {
  for (const invalid of [
    null,
    point(NaN, 0),
    point(0, Infinity),
    point(90.001, 0),
    point(-90.001, 0),
    point(0, 180.001),
    point(0, -180.001),
  ]) {
    assert.equal(riderDistance(null, invalid, origin), null)
    assert.equal(riderDistance(null, origin, invalid), null)
  }
  assert.equal(riderDistance(null, point(90, 180), point(-90, -180)).source, "gps")
})
