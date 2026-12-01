import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
const fixture = JSON.parse(
  readFileSync(
    new URL(
      "../../devices/pi/src/fixtures/ilsan-100.json",
      import.meta.url,
    ),
    "utf8",
  ),
);
const results = {};
for (const mode of ["complete", "gapped"]) {
  const db = new DatabaseSync(
    new URL(
      `../../devices/pi/jetstream/build/fixtures/pi-${mode}-matched.sqlite3`,
      import.meta.url,
    ),
    { readOnly: true },
  );
  results[mode] = db
    .prepare("SELECT payload FROM matches ORDER BY rowid")
    .all()
    .map((row) => JSON.parse(row.payload));
  db.close();
  assert(results[mode].length > 0);
}
const data = { fixture, results };
const template = readFileSync(
  new URL("comparison.template.html", import.meta.url),
  "utf8",
);
const output = new URL("validation/ilsan-gps-comparison.html", import.meta.url);
writeFileSync(
  output,
  template.replace("__DATA__", JSON.stringify(data).replaceAll("<", "\\u003c")),
);
writeFileSync(
  new URL("validation/ilsan-matching-results.json", import.meta.url),
  JSON.stringify(data.results, null, 2) + "\n",
);
console.log(output.pathname);
