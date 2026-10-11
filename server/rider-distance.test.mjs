import assert from "node:assert/strict"
import test from "node:test"
import { riderDistance } from "../src/lib/rider-distance.ts"

const uwb = (value, options = {}) => ({ available: true, value, unit: "m", ...options })

test("fresh UWB reports the measured range, including a valid zero", () => {
  assert.deepEqual(riderDistance(uwb(3.25)), { meters: 3.25, source: "uwb" })
  assert.deepEqual(riderDistance(uwb(0)), { meters: 0, source: "uwb" })
})

test("missing or expired UWB never produces a distance", () => {
  for (const reading of [null, uwb(null), uwb(12, { available: false })])
    assert.equal(riderDistance(reading), null)
})

test("invalid ranges and unsupported units are not displayed as meters", () => {
  for (const reading of [
    uwb(-1),
    uwb(NaN),
    uwb(Infinity),
    uwb(-Infinity),
    uwb(12, { unit: "cm" }),
    uwb(12, { unit: null }),
  ])
    assert.equal(riderDistance(reading), null)
})
