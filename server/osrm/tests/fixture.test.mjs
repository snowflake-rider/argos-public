import test from "node:test";
import assert from "node:assert/strict";
import { sampleLegs } from "../make-gps-fixture.mjs";

test("100 samples retain every ordered leg endpoint, including loop closure", () => {
  const legs = [
    [
      [126, 37],
      [126.01, 37],
    ],
    [
      [126.01, 37],
      [126.01, 37.01],
    ],
    [
      [126.01, 37.01],
      [126, 37],
    ],
  ];
  const { points, anchorIndices } = sampleLegs(legs, 100);
  assert.equal(points.length, 100);
  assert.deepEqual(
    anchorIndices.map((i) => points[i]),
    [legs[0][0], ...legs.map((l) => l.at(-1))],
  );
  assert.deepEqual(points[0], points.at(-1));
  assert(anchorIndices.every((n, i) => !i || n > anchorIndices[i - 1]));
});
test("rejects empty, degenerate or under-budget geometry", () => {
  assert.throws(() => sampleLegs([], 100));
  assert.throws(() =>
    sampleLegs(
      [
        [
          [1, 1],
          [1, 1],
        ],
      ],
      100,
    ),
  );
  assert.throws(() =>
    sampleLegs(
      [
        [
          [1, 1],
          [2, 2],
        ],
        [
          [2, 2],
          [3, 3],
        ],
      ],
      2,
    ),
  );
});

test("the offline command reads the canonical synthetic fixture without the retired Pi database", async () => {
  const { execFileSync } = await import("node:child_process");
  const { fileURLToPath } = await import("node:url");
  const script = fileURLToPath(new URL("../make-gps-fixture.mjs", import.meta.url));
  const read = (...args) => JSON.parse(execFileSync(process.execPath, [script, ...args], {encoding: "utf8"}));
  const fixture = read("--from-json");
  assert.equal(fixture.points, 100);
  assert.equal(fixture.valid_gapped, 90);
  assert.equal(fixture.synthetic, true);
  assert.match(fixture.fixture, /devices\/pi\/src\/fixtures\/ilsan-100\.json$/);
  assert.deepEqual(read("pi0805", "--from-json"), fixture);
});
