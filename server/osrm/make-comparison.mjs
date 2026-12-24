import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { loadFixture } from "./make-gps-fixture.mjs";

const fixture = loadFixture();
const script = fileURLToPath(new URL("../ingest/replay.py", import.meta.url));
const results = JSON.parse(
  execFileSync(process.env.ARGOS_PYTHON || "python3", [script, ...process.argv.slice(2)], {
    input: JSON.stringify(fixture),
    encoding: "utf8",
    maxBuffer: 8 * 1024 * 1024,
    timeout: 120000,
  }),
);
const template = readFileSync(new URL("comparison.template.html", import.meta.url), "utf8");
const directory = new URL("validation/", import.meta.url);
mkdirSync(directory, { recursive: true });
const output = new URL("ilsan-gps-comparison.html", directory);
const embedded = JSON.stringify({ fixture, results }).replaceAll("<", "\\u003c");
writeFileSync(output, template.replace("__DATA__", () => embedded));
writeFileSync(
  new URL("ilsan-matching-results.json", directory),
  JSON.stringify(results, null, 2) + "\n",
);
console.log(fileURLToPath(output));
