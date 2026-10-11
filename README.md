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
Their native C matchers and durable SQLite state stay on the Pis. pi0805's
former local OSRM service is disabled; pi2304 does not load the country graph.

```text
Pi C matcher -> Pi localhost:15000 -> SSH/Tailscale -> Mac localhost:15000
                                                          |
                                                   OSRM container
```

The container uses the verified ARM64 OSRM v26.10.0 image with the South Korea
MLD graph and `bicycle-no-transit` profile. It has a 4 GiB memory limit and four
CPU cores. Only Mac loopback is published. Docker restarts it when the engine
starts; the two tunnel LaunchAgents reconnect at Mac login. The Mac must remain
awake with Docker and Tailscale running for routing to be available. Raw GPS
recording continues during outages and matching resumes from its saved cursor.

## Local configuration

`make` reads `~/.config/argos/osrm/compose.env`, already configured on this Mac.
For another environment, copy `.env.example` there or use
`make OSRM_ENV_FILE=.env up` with a local `.env` file. The shared Pi tunnel
configuration expects Mac port 15000; changing it also requires tunnel changes.

Map data lives at
`~/.local/share/argos-osrm/releases/south-korea-09dde8629b9d5fd2/` (about 2.2 GiB).
Build intermediates live under `~/Library/Caches/argos/osrm/`. Neither belongs
in Dropbox or Git. [The map manifest](docs/map-manifest.json) records provenance;
the serving directory's `SHA256SUMS` verifies the complete graph.

This Mac already has the pinned local image `argos-osrm-raspios:local`, selected
by its immutable image ID in `compose.yaml`. It is a local image, not a public
registry dependency. A fresh Mac must receive that exact image with Docker
save/load and the verified map release before `make up` can work. Merely copying
this repository does not install either artifact.

## Commands and maintenance

- `make logs` shows bounded container logs; `make stop` stops routing.
- `make verify` checks six cities, five bicycle routes and a synthetic match.
- `make verify-pis` repeats the API checks through both Pi tunnels without
  changing Pi services or publishing data to NATS.
- `make test-profile` builds a tiny synthetic map and checks bicycle access.
- `make build-map` builds the pinned country graph on the Mac; it needs up to
  6 GiB RAM, Docker, curl, jq and Node.js. It does not activate the new map.
- `make install-tunnels` reinstalls just the two OSRM LaunchAgents, with backups.
  It expects the Pis' local ports 5000 and 15000 to be available for forwarding.

See [operations and rollback](docs/OPERATIONS.md) for service ownership, map
changes and the migration record. The native matcher service and its policy
are documented in the separate
[argos-pi repository](https://github.com/snowflake-rider/argos-pi/blob/main/docs/OSRM.md).

Map attribution: OpenStreetMap contributors, ODbL 1.0; extract by Geofabrik.
The profile allows bicycle-accessible roads, paths and pushing-bike sections,
and excludes rail/ferry travel. OSRM geometry is inferred, not recovered GPS.
