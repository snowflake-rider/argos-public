#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=sha256:b8807dabbac0ab088ed1e358718a1bf374ecf88e49f3266eb65be9b203da1dc7
mkdir -p "$HERE/runtime/tests"
DATA=$(mktemp -d "$HERE/runtime/tests/profile.XXXXXX")
name="argos-osrm-profile-$$"
trap 'docker stop "$name" >/dev/null 2>&1 || true' EXIT
cp "$HERE/tests/access.osm" "$HERE/bicycle.lua" "$DATA/"
for stage in extract partition customize; do
  args=("osrm-$stage" --threads 1 /data/access.osrm)
  if [[ "$stage" == extract ]]; then
    args=(osrm-extract --threads 1 -p /data/bicycle.lua /data/access.osm)
  fi
  docker run --rm --network none --memory=512m -v "$DATA:/data" "$IMAGE" \
    "${args[@]}" > "$DATA/$stage.log" 2>&1
done
docker run --rm -d --name "$name" --memory=512m -p 127.0.0.1::5000 \
  -v "$DATA:/data:ro" "$IMAGE" osrm-routed --algorithm mld --threads 1 \
  /data/access.osrm >/dev/null
port=$(docker port "$name" 5000/tcp | awk -F: '{print $NF}')
for attempt in {1..20}; do
  if curl -fsS "http://127.0.0.1:$port/nearest/v1/bike/126.601,37.6" >/dev/null; then break; fi
  sleep 1
done
node --input-type=module - "$port" <<'JS'
import assert from 'node:assert/strict';
const port = process.argv[2];
for (const [name, lon, allowed] of [
  ['cycleway', 126.601, true], ['residential', 126.701, true],
  ['motorway', 126.801, false], ['railway', 126.901, false],
  ['ferry', 127.001, false], ['dismount footway', 127.101, true],
]) {
  const response = await fetch(`http://127.0.0.1:${port}/nearest/v1/bike/${lon},37.6`);
  const body = await response.json();
  assert.equal(body.code, 'Ok');
  assert.equal(body.waypoints[0].distance < 5, allowed, name);
  console.log(`${name}: ${allowed ? 'allowed' : 'excluded'}`);
}
JS
echo "Profile checks passed; fixtures and logs: $DATA"
