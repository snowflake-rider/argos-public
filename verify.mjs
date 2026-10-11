import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';

const target = process.argv[2] || 'local';
const port = Number(process.argv[3] || 15000);
assert(/^[a-zA-Z0-9][a-zA-Z0-9@._-]*$/.test(target), 'Invalid SSH target');
assert(Number.isInteger(port) && port > 0 && port <= 65535, 'Invalid port');
const quote = (text) => `'${text.replaceAll("'", "'\\''")}'`;
const timings = [];
function request(service, coordinates, options) {
  const query = new URLSearchParams(options);
  const url = `http://127.0.0.1:${port}/${service}/v1/bike/${coordinates}?${query}`;
  const local = target === 'local';
  const output = execFileSync(local ? 'curl' : 'ssh', local
    ? ['--fail-with-body', '--silent', '--show-error', '--max-time', '20', '-w', '\n%{time_total}', url]
    : ['-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=8',
      '-o', 'ControlMaster=no', '-o', 'ControlPath=none',
      target, `curl --fail-with-body --silent --show-error --max-time 20 -w '\n%{time_total}' ${quote(url)}`],
  { encoding: 'utf8', timeout: 30000, maxBuffer: 8 * 1024 * 1024 });
  const split = output.lastIndexOf('\n');
  timings.push(Number(output.slice(split + 1)) * 1000);
  const response = JSON.parse(output.slice(0, split));
  assert.equal(response.code, 'Ok');
  return response;
}

const coverage = [];
for (const [city, coordinate] of [
  ['Ilsan Lake Park', '126.7689,37.6544'],
  ['Goyang City Hall', '126.832,37.6584'],
  ['Seoul', '126.978,37.5665'],
  ['Daejeon', '127.3845,36.3504'],
  ['Busan', '129.0756,35.1796'],
  ['Jeju', '126.5312,33.4996'],
]) {
  const point = request('nearest', coordinate, { number: 1 }).waypoints[0];
  assert(point.distance <= 200, `${city}: snapped ${point.distance}m away`);
  coverage.push({ city, snap_distance_m: point.distance });
}

function assertBikeModes(route) {
  const modes = [...new Set(route.legs.flatMap((leg) => leg.steps.map((step) => step.mode)))];
  assert(modes.length > 0, 'No route steps');
  assert(modes.every((mode) => ['cycling', 'pushing bike'].includes(mode)), `Unexpected modes: ${modes}`);
  return modes;
}

const routes = [];
let trace;
for (const [city, coordinates, maxDistance = 10000] of [
  ['Ilsan', '126.7689,37.6544;126.7745,37.6590'],
  ['Goyang', '126.832,37.6584;126.8380,37.6550'],
  ['Busan', '129.0756,35.1796;129.0810,35.1760'],
  ['Jeju', '126.5312,33.4996;126.5360,33.4960'],
  ['Goyang to Seoul', '126.832,37.6584;126.978,37.5665', 50000],
]) {
  const route = request('route', coordinates, {
    overview: 'full', geometries: 'geojson', steps: 'true', radiuses: '200;200',
  }).routes[0];
  assert(route.distance > 0 && route.distance < maxDistance, `${city}: implausible route length`);
  assert(route.geometry.coordinates.length > 1, 'Empty route');
  routes.push({ city, distance_m: route.distance, modes: assertBikeModes(route) });
  if (city === 'Ilsan') trace = route.geometry.coordinates;
}

// A controlled synthetic trace validates the endpoint, not real-world GPS accuracy.
const sampled = trace.filter((point, index) => index % Math.max(1, Math.ceil(trace.length / 60)) === 0);
if (sampled.at(-1) !== trace.at(-1)) sampled.push(trace.at(-1));
const matchCoordinates = sampled.map((point) => point.join(',')).join(';');
const matchOptions = {
  overview: 'full', geometries: 'geojson', steps: 'true', tidy: 'false', gaps: 'ignore',
  radiuses: sampled.map(() => 20).join(';'),
};
const matches = [];
const repetitions = process.argv.includes('--load') ? 50 : 1;
for (let index = 0; index < repetitions; index++) {
  const result = request('match', matchCoordinates, matchOptions);
  assert.equal(result.matchings.length, 1, 'Trace split into multiple matches');
  assert.equal(result.tracepoints.length, sampled.length);
  assert(result.tracepoints.every(Boolean), 'Unmatched trace points');
  const match = result.matchings[0];
  assert(match.geometry.coordinates.length > 1);
  matches.push({ confidence: match.confidence, modes: assertBikeModes(match) });
}
timings.sort((a, b) => a - b);
console.log(JSON.stringify({
  coverage, routes, synthetic_match: { input_points: sampled.length, ...matches[0] },
  requests: timings.length,
  local_http_latency_ms: {
    median: timings[Math.floor(timings.length / 2)],
    p95: timings[Math.min(timings.length - 1, Math.ceil(timings.length * 0.95) - 1)],
    max: timings.at(-1),
  },
}, null, 2));
