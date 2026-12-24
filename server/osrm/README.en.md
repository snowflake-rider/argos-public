# Argos OSRM

[한국어](README.md) · **English**

South Korea bicycle routing and map matching for both Argos riders. Run
these commands from the Argos workspace on the Mac.

```sh
cd server/osrm
make up
make status
make verify
```

The Mac endpoint is **http://127.0.0.1:15000**. Only programs on this Mac use
it: the `argos-ingest` map matcher and the central API. The two Pi SSH tunnels
were removed on 2026-10-12.
The OSRM engine and country graph run only on the Mac. Since 2026-10-12 map
matching also runs on the Mac: the `argos-ingest` container reads stored raw GPS
and asks this engine directly (`server/ingest/MATCHED.md`). The Pi sensor
streams and the Pi iPhone API no longer contact OSRM.

```text
Pi and phone GPS → PostgreSQL → argos-ingest → OSRM /match
Web route planner → Mac API /v1/route        → OSRM /route
```

The container uses the verified ARM64 OSRM v26.10.0 image with the South Korea
MLD graph and `bicycle-no-transit` profile. It has a 4 GiB memory limit and four
CPU cores. Only Mac loopback is published. Docker restarts it when the engine
starts. The Mac must remain awake with Docker running for routing to be
available. During outages the Pis keep sending raw GPS and PostgreSQL stores
the delivered GPS history. The matcher retries a pair up to 30 times. The
[API](../api/README.en.md#bicycle-directions) returns 503 when the
private engine is unavailable.

## Local configuration

`make` reads this project's `.env`, already configured on this Mac. If restoring
from Git alone, copy `.env.example` to `.env`. The map matcher and central API
expect Mac port 15000.

All OSRM project assets live in this Dropbox folder, ready for its next sync:

| Path | Contents |
| --- | --- |
| `data/releases/south-korea-09dde8629b9d5fd2/` | Active map, about 2.2 GiB |
| `data/build/south-korea-261009-bicycle/` | Source PBF, build intermediates and reports, about 6.2 GiB |
| `artifacts/images/` | Compressed pinned Docker image, checksum and metadata |
| `.env` | Compose configuration with a project-relative map path |
| `runtime/` | Log snapshots, tests and deployment backups |
| `validation/` | Generated API and deployment evidence |

These generated artifacts and local settings are excluded from Git; Dropbox
still syncs them. [The map manifest](docs/map-manifest.json) records provenance;
the serving directory's `SHA256SUMS` verifies the complete graph. Former Mac
data/cache/config paths symlink into this project for compatibility.

This Mac already has the pinned local image `argos-osrm-raspios:local`, selected
by its immutable image ID in `compose.yaml`. It is a local image, not a public
registry dependency. After Dropbox has synced this folder onto another Mac
with Docker installed, restore the archived image with `make restore-image`,
then use `make up`. Git alone does not include the image or map. The Docker
engine keeps its own working storage; the portable image archive is in Dropbox.
Keep this project available offline while serving routes.

## Commands and maintenance

- `make logs` shows bounded container logs; `make stop` stops routing.
- `make snapshot-logs` saves container logs under `runtime/logs/`.
- `make verify` checks six cities, five bicycle routes and a synthetic match.
- `make test-profile` builds a tiny synthetic map and checks bicycle access.
- `make build-map` builds the pinned country graph under `data/build/`; it needs up to
  6 GiB RAM, Docker, curl, jq and Node.js. It does not activate the new map.
- `make backup-image` saves and checksums the pinned image in `artifacts/images/`.
- `make restore-image` verifies and imports that archive into Docker.

See [operations and rollback](docs/OPERATIONS.en.md) for service ownership, map
changes and the migration record. The map matcher that uses this engine runs
on the Mac inside `argos-ingest`; its policy is documented in
[server/ingest/MATCHED.md](../ingest/MATCHED.en.md).

## GPS fixture

The [100-point Ilsan ride](../../devices/pi/src/fixtures/README.en.md) contains
synthetic measurements and a reference position for each sample. From
`server/osrm`, validate the checked-in JSON without a running engine, then
replay it against local OSRM with the Mac ingest Python environment.

```sh
node make-gps-fixture.mjs --from-json
node --test tests/fixture.test.mjs
ARGOS_PYTHON=../ingest/.venv/bin/python node make-comparison.mjs
```

The [replay](../ingest/replay.py) uses the same pair decisions as
ingest. It calls only loopback OSRM on port 15000, or an isolated test graph
with `node make-comparison.mjs --port PORT`. It needs no database, broker or Pi.
Only run `make-gps-fixture.mjs` **without** `--from-json` when intentionally
regenerating the tracked fixture from the pinned Mac graph.

Open `validation/ilsan-gps-comparison.html` to compare the complete trace,
ten missing samples and a 320-second outage. The plot works offline. **Load
street map** optionally requests Leaflet and OpenStreetMap tiles. The paired
results are in `validation/ilsan-matching-results.json`. Both files are
generated and ignored by Git. To check the report, run `node tests/preview.cjs`
with Playwright, Chrome and the web app's local Leaflet dependency installed.

Errors use one position per retained sampling time. A shared endpoint uses
the later accepted pair. Uncovered samples keep their raw position. The
reference comes from a bicycle graph, so these results test pipeline behavior
and cannot establish physical GPS accuracy.

Map attribution: OpenStreetMap contributors, ODbL 1.0; extract by Geofabrik.
The profile allows bicycle-accessible roads, paths and pushing-bike sections,
and excludes rail/ferry travel. OSRM geometry is inferred, not recovered GPS.
