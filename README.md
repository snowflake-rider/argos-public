# Argos OSRM

South Korea bicycle routing and map matching, served on the Mac for pi0805 and
pi2304. This is the standalone OSRM project at `~/Dropbox/Argos/argos-osrm`.

```sh
cd ~/Dropbox/Argos/argos-osrm
make up
make status
make verify
make verify-pis
```

The Mac endpoint is **http://127.0.0.1:15000**. Both Pis reach it through
dedicated SSH tunnels over Tailscale on their loopback ports 15000 and 5000.
The OSRM engine and country graph run only on the Mac. Native C clients on the
Pis prepare HTTP requests, validate responses and publish matched events to Mac
JetStream. Pi loopback ports are tunnel endpoints, not Pi OSRM servers. pi0805
retains SQLite matching state and its former local OSRM service is disabled.
pi2304 uses the client worker in `argos-sensor-stream` with bounded RAM queues;
it writes no new Pi SQLite sensor history. UWB on pi2304 only updates its latest
local RAM status and is not sent to JetStream.

```text
Pi C client -> Pi localhost:15000 -> SSH/Tailscale -> Mac localhost:15000
                                                          |
                                                   OSRM container
```

The container uses the verified ARM64 OSRM v26.10.0 image with the South Korea
MLD graph and `bicycle-no-transit` profile. It has a 4 GiB memory limit and four
CPU cores. Only Mac loopback is published. Docker restarts it when the engine
starts; the two tunnel LaunchAgents reconnect at Mac login. The Mac must remain
awake with Docker and Tailscale running for routing to be available. During
outages, pi0805 keeps recording and retries matching from its saved cursor.
pi2304 keeps sampling and retries GPS/matched delivery and matching from bounded
RAM queues; queue overflow is reported, and a restart or power loss loses
unpublished RAM contents. Mac PostgreSQL stores the delivered GPS history.

## Local configuration

`make` reads this project's `.env`, already configured on this Mac. If restoring
from Git alone, copy `.env.example` to `.env`. The shared Pi tunnel
configuration expects Mac port 15000; changing it also requires tunnel changes.

All OSRM project assets live in this Dropbox folder, ready for its next sync:

| Path | Contents |
| --- | --- |
| `data/releases/south-korea-09dde8629b9d5fd2/` | Active map, about 2.2 GiB |
| `data/build/south-korea-261009-bicycle/` | Source PBF, build intermediates and reports, about 6.2 GiB |
| `artifacts/images/` | Compressed pinned Docker image, checksum and metadata |
| `.env` | Compose configuration with a project-relative map path |
| `runtime/` | Tunnel LaunchAgents, log snapshots, tests and deployment backups |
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
- `make snapshot-logs` saves container logs, tunnel status and recent SSH system
  messages under `runtime/logs/`. macOS denies background log-file writes inside
  CloudStorage, so tunnel processes use macOS system logging while running.
- `make verify` checks six cities, five bicycle routes and a synthetic match.
- `make verify-pis` repeats the API checks through both Pi tunnels without
  changing Pi services or publishing data to NATS.
- `make test-profile` builds a tiny synthetic map and checks bicycle access.
- `make build-map` builds the pinned country graph under `data/build/`; it needs up to
  6 GiB RAM, Docker, curl, jq and Node.js. It does not activate the new map.
- `make backup-image` saves and checksums the pinned image in `artifacts/images/`.
- `make restore-image` verifies and imports that archive into Docker.
- `make install-tunnels` reinstalls just the two OSRM LaunchAgents, with backups.
  Their files live in `runtime/launchagents/`, with symlinks from the Mac's
  LaunchAgents directory. It expects Pi ports 5000 and 15000 to be available.

See [operations and rollback](docs/OPERATIONS.md) for service ownership, map
changes and the migration record. The native matcher service and its policy
are documented in the separate
[argos-pi repository](https://github.com/snowflake-rider/argos-pi/blob/main/docs/OSRM.md).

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

Without `--from-json`, the fixture is regenerated from the bicycle graph through
the Pi's OSRM tunnel. `make-comparison.mjs` writes
`validation/ilsan-gps-comparison.html` from the replay outputs described in
[the fixture README](../argos-pi/jetstream/fixtures/README.md). Browser checks
in `tests/preview.cjs` need Playwright on the Mac. The fixture is synthetic and
labelled; it contains no recorded GPS data.

Map attribution: OpenStreetMap contributors, ODbL 1.0; extract by Geofabrik.
The profile allows bicycle-accessible roads, paths and pushing-bike sections,
and excludes rail/ferry travel. OSRM geometry is inferred, not recovered GPS.
