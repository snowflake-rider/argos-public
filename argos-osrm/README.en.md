# Argos OSRM

[한국어](README.md) · **English**

South Korea bicycle routing and map matching, served on the Mac for pi0805 and
pi2304. This is the standalone OSRM project at `~/Dropbox/Argos/argos-osrm`.

```sh
cd ~/Dropbox/Argos/argos-osrm
make up
make status
make verify
```

The Mac endpoint is **http://127.0.0.1:15000**. Only programs on this Mac use
it: the `argos-ingest` map matcher and the central API. The two Pi SSH tunnels
were removed on 2026-10-12.
The OSRM engine and country graph run only on the Mac. Since 2026-10-12 map
matching also runs on the Mac: the `argos-ingest` container reads stored raw GPS
and asks this engine directly (`mac-server/ingest/MATCHED.md`). The Pi sensor
streams and the Pi iPhone API no longer contact OSRM.

```text
Pi C client -> Pi localhost:15000 -> SSH/Tailscale -> Mac localhost:15000
                                                          |
                                                   OSRM container
```

The container uses the verified ARM64 OSRM v26.10.0 image with the South Korea
MLD graph and `bicycle-no-transit` profile. It has a 4 GiB memory limit and four
CPU cores. Only Mac loopback is published. Docker restarts it when the engine
starts. The Mac must remain awake with Docker running for routing to be
available. During
outages the Pis keep sending raw GPS, and the Mac matcher retries the same pair
of fixes until OSRM answers. Mac PostgreSQL stores the delivered GPS history.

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
[mac-server/ingest/MATCHED.md](../mac-server/ingest/MATCHED.en.md).

## GPS fixture and comparison

The synthetic 100-point Ilsan fixture for the native Pi matcher tests is
generated here. JSON is the versioned source of truth; SQLite files under
`argos-pi/jetstream/build/fixtures/` are generated test inputs, and the
generator refuses to overwrite existing ones.

```sh
node make-gps-fixture.mjs pi0805 --from-json
node make-comparison.mjs
node --test tests/fixture.test.mjs
```

Without `--from-json`, the fixture is regenerated from this Mac's bicycle graph. `make-comparison.mjs` writes
`validation/ilsan-gps-comparison.html` from the replay outputs described in
[the fixture README](../argos-pi/src/fixtures/README.en.md). Browser checks
in `tests/preview.cjs` need Playwright on the Mac. The fixture is synthetic and
labelled; it contains no recorded GPS data.

Map attribution: OpenStreetMap contributors, ODbL 1.0; extract by Geofabrik.
The profile allows bicycle-accessible roads, paths and pushing-bike sections,
and excludes rail/ferry travel. OSRM geometry is inferred, not recovered GPS.
