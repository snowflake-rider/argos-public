import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
import { DatabaseSync } from "node:sqlite";

export function distance(a, b) {
  const rad = Math.PI / 180,
    p = (b[1] - a[1]) * rad,
    q = (b[0] - a[0]) * rad;
  return (
    12742000 *
    Math.asin(
      Math.min(
        1,
        Math.sqrt(
          Math.sin(p / 2) ** 2 +
            Math.cos(a[1] * rad) * Math.cos(b[1] * rad) * Math.sin(q / 2) ** 2,
        ),
      ),
    )
  );
}
export function sampleLegs(legs, count) {
  assert(legs.length && count > legs.length);
  const cumulative = legs.map((leg) => {
    assert(leg.length >= 2);
    const d = [0];
    for (let i = 1; i < leg.length; i++)
      d.push(d.at(-1) + distance(leg[i - 1], leg[i]));
    assert(d.at(-1) > 0);
    return d;
  });
  const total = cumulative.reduce((n, d) => n + d.at(-1), 0);
  const allocations = cumulative.map(
    (d) => 1 + Math.floor(((count - 1 - legs.length) * d.at(-1)) / total),
  );
  while (allocations.reduce((a, b) => a + b, 0) < count - 1) {
    const deficits = cumulative.map(
      (d, i) => ((count - 1) * d.at(-1)) / total - allocations[i],
    );
    allocations[deficits.indexOf(Math.max(...deficits))]++;
  }
  const points = [legs[0][0]],
    anchorIndices = [0];
  legs.forEach((leg, index) => {
    const ds = cumulative[index];
    let cursor = 1;
    for (let j = 1; j <= allocations[index]; j++) {
      const at = (ds.at(-1) * j) / allocations[index];
      while (cursor < ds.length - 1 && ds[cursor] < at) cursor++;
      const fraction = (at - ds[cursor - 1]) / (ds[cursor] - ds[cursor - 1]);
      points.push(
        j === allocations[index]
          ? leg.at(-1)
          : leg[cursor - 1].map(
              (value, k) => value + (leg[cursor][k] - value) * fraction,
            ),
      );
    }
    anchorIndices.push(points.length - 1);
  });
  return { points, anchorIndices, total };
}

const anchors = [
  ["한울광장 (출발지)", 37.6558, 126.7691],
  ["꽃전시관 / 고양꽃전시관 앞", 37.6534, 126.7694],
  ["호수교 아래 (남단 터닝 포인트)", 37.6495, 126.7725],
  ["아랫말산 / 선인장전시관 부근", 37.6521, 126.7645],
  ["달맞이섬 입구 (월파정 인근)", 37.655, 126.7635],
  ["전통정원 근처", 37.6582, 126.761],
  ["제4주차장 / 반려견 놀이터 인근", 37.662, 126.7565],
  ["노래하는 분수대 (북서단 터닝 포인트)", 37.6645, 126.754],
  ["자연학습원 / 메타세쿼이아길 시작점", 37.6612, 126.7615],
  ["주제광장 (한울광장 복귀 직전)", 37.6575, 126.767],
];

function main() {
  const target = process.argv[2] || "pi0805";
  assert(/^[a-zA-Z0-9][a-zA-Z0-9@._-]*$/.test(target));
  const root = resolve(fileURLToPath(new URL("../../", import.meta.url)));
  const fixturePath = resolve(
    root,
    "devices/pi/src/fixtures/ilsan-100.json",
  );
  const output = resolve(root, "devices/pi/jetstream/build/fixtures");
  mkdirSync(output, { recursive: true });
  let fixture;
  if (process.argv.includes("--from-json"))
    fixture = JSON.parse(readFileSync(fixturePath, "utf8"));
  else {
    const coordinates = [...anchors, anchors[0]]
      .map((p) => `${p[2]},${p[1]}`)
      .join(";");
    // The engine runs only on this Mac; the Pis no longer have an OSRM tunnel.
    const url = `http://127.0.0.1:15000/route/v1/bike/${coordinates}?overview=full&geometries=geojson&steps=true&radiuses=${Array(11).fill(100).join(";")}`;
    const response = JSON.parse(
      execFileSync(
        "curl",
        ["--silent", "--show-error", "--fail", "--max-time", "30", url],
        { encoding: "utf8", timeout: 40000, maxBuffer: 8 * 1024 * 1024 },
      ),
    );
    assert.equal(response.code, "Ok");
    assert(response.waypoints.every((w) => w.distance < 60));
    const route = response.routes[0];
    assert(
      route.legs.every((l) =>
        l.steps.every((s) => ["cycling", "pushing bike"].includes(s.mode)),
      ),
    );
    const legs = route.legs.map((l) =>
      l.steps
        .flatMap((s) => s.geometry.coordinates)
        .filter((p, i, a) => !i || distance(p, a[i - 1]) > 0.001),
    );
    const sampled = sampleLegs(legs, 100);
    const removed = [20, 21, 22, 48, 49, 50, 51, 74, 75, 76];
    const epoch = Date.parse("2026-10-10T20:00:00Z");
    fixture = {
      schema_version: 1,
      synthetic: true,
      session: "ilsan-osrm-fixture-v1",
      description:
        "Synthetic closed bicycle route; not a measured GPS journey. Small deterministic GPS noise added.",
      sample_interval_ms: 20000,
      distance_m: route.distance,
      closed_loop: true,
      map: JSON.parse(
        readFileSync(
          resolve(root, "server/osrm/docs/map-manifest.json"),
          "utf8",
        ),
      ),
      anchors: anchors.map(([name, latitude, longitude], i) => ({
        name,
        latitude,
        longitude,
        sample_index: sampled.anchorIndices[i],
        snapped: response.waypoints[i].location,
        snap_distance_m: response.waypoints[i].distance,
      })),
      dropped_indices: removed,
      points: sampled.points.map(([lon, lat], i) => ({
        index: i,
        ts_ms: epoch + i * 20000,
        latitude: Number((lat + Math.sin(i * 2.3) * 0.000015).toFixed(8)),
        longitude: Number((lon + Math.cos(i * 1.7) * 0.000015).toFixed(8)),
        reference: [lon, lat],
      })),
    };
    mkdirSync(resolve(fixturePath, ".."), { recursive: true });
    writeFileSync(fixturePath, JSON.stringify(fixture, null, 2) + "\n");
  }
  assert.equal(fixture.points.length, 100);
  for (const kind of ["complete", "gapped", "long-gap"]) {
    const path = resolve(output, `${kind}.sqlite3`);
    assert(
      !existsSync(path),
      `Refusing to overwrite ${path}; choose a fresh build/fixtures directory`,
    );
    const db = new DatabaseSync(path);
    db.exec(`CREATE TABLE argos_fixture(synthetic INTEGER,sample_interval_ms INTEGER);
      CREATE TABLE fix(session TEXT NOT NULL,source TEXT NOT NULL,ts_ms INTEGER,recorded_at_ms INTEGER,
      fix_valid INTEGER NOT NULL,latitude REAL,longitude REAL,altitude_m REAL,speed_kmh REAL,course_deg REAL,
      satellites_used INTEGER NOT NULL,hdop REAL,fix_quality INTEGER NOT NULL,connected INTEGER,nmea_fresh INTEGER);`);
    db.prepare("INSERT INTO argos_fixture VALUES(1,?)").run(
      fixture.sample_interval_ms,
    );
    const insert = db.prepare(
      "INSERT INTO fix VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
    );
    const dropped =
      kind === "complete"
        ? []
        : kind === "gapped"
          ? fixture.dropped_indices
          : Array.from({ length: 15 }, (_, i) => 40 + i);
    db.exec("BEGIN");
    for (const p of fixture.points) {
      const missing = dropped.includes(p.index);
      insert.run(
        fixture.session,
        "synthetic",
        missing ? null : p.ts_ms,
        p.ts_ms,
        +!missing,
        missing ? null : p.latitude,
        missing ? null : p.longitude,
        null,
        null,
        null,
        missing ? 0 : 10,
        missing ? null : 1,
        missing ? 0 : 1,
        1,
        1,
      );
    }
    db.exec("COMMIT");
    db.close();
  }
  console.log(
    JSON.stringify(
      {
        fixture: fixturePath,
        points: fixture.points.length,
        valid_gapped: 90,
        sqlite_directory: output,
      },
      null,
      2,
    ),
  );
}
if (
  process.argv[1] &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url)
)
  main();
