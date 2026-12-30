import assert from "node:assert/strict"
import test from "node:test"
import { recordFitOptions } from "../src/lib/record-map.ts"

test("both record actions fit between the status bar and ride controls, even on short screens", () => {
  // Width, height, lower edge of the top bar, upper edge of the bottom card.
  for (const [width, height, bar, card] of [
    [480, 420, 102, 250],
    [375, 568, 102, 195],
    [390, 844, 102, 471],
    [320, 480, 120, 215],
  ]) {
    for (const names of [true, false]) {
      const options = recordFitOptions(width, height, bar, height - card, names)
      const [left, top] = options.paddingTopLeft
      const [right, bottom] = options.paddingBottomRight
      assert.ok(top >= bar && height - bottom <= card)
      assert.ok(top + bottom < height, "no visible map height")
      assert.ok(left + right < width, "no visible map width")
      assert.ok(right >= 66, "right-side controls overlap the bounds")
    }
  }
})

test("overlapping panels cannot give Leaflet a negative fit area", () => {
  const { paddingTopLeft: a, paddingBottomRight: b } = recordFitOptions(184, 420, 150, 370, true)
  assert.ok(a[0] + b[0] < 184 && a[1] + b[1] < 420)
})
