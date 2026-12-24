# Mac server

[한국어](README.md) · **English**

Everything except the sensors runs on this Mac. The Pis only send.

```text
Pi argos-sensor-stream → SSH tunnel → argos-jetstream-broker → argos-ingest → PostgreSQL
                                                                    ↕ OSRM (map matching)
iPhone and web proxy → argos-web-api → Caddy → 2 × API → PostgreSQL
                                                   ├→ OSRM (bicycle directions)
                                                   ├↔ Core NATS (live phone summaries)
                                                   └→ Qwen3-TTS (Mac MLX) → voice to iPhone
```

There is no single start script. All containers use `restart: unless-stopped`
and the LaunchAgents use `KeepAlive`, so after a reboot they come back once
Docker Desktop is running and you are logged in. Start by hand only what is
missing, in this order. Run commands from the workspace root.

## Start order

### Core

| # | Service | Containers | Start | Stop | Status | Docs |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | PostgreSQL, database `argos` | `argos-postgres-postgres-1` | `docker compose -f server/postgres/compose.yaml -f server/postgres/environment.yaml up -d` | same with `stop` | same with `ps` | [postgres](postgres/README.en.md) |
| 2 | Broker and ingest (GPS, map matching) | `argos-jetstream-broker`, `argos-ingest` | `docker compose -f server/nats/compose.yaml up -d` | same with `stop` | same with `ps` | [nats](nats/README.en.md), [ingest](ingest/README.en.md) |
| 3 | OSRM bicycle routing, Mac port 15000 | `argos-osrm-osrm-1` | `make -C server/osrm up` | `make -C server/osrm stop` | `make -C server/osrm status` | [argos-osrm](osrm/README.en.md) |
| 4 | API behind Caddy, published over Tailscale | `argos-api-caddy-1`, `argos-api-api-1`, `argos-api-api-2`, `argos-api-tailscale-1` | `docker compose -f server/api/compose.yaml -f server/api/compose.tailscale.yaml --profile tailscale up -d` | same with `stop` | same with `ps` | [api](api/README.en.md), [TAILSCALE](api/README.en.md) |

Notes:

- Always pass both files for PostgreSQL and for the API; the running containers
  were created that way. Without `--profile tailscale` the phone endpoint is not
  managed.
- Step 2 needs the PostgreSQL network (`argos-postgres_default`) and the
  credentials under `~/.config/argos/jetstream/`. On a new machine, or to
  rebuild ingest and re-provision streams, use
  `server/ingest/.venv/bin/python server/nats/setup.py` instead: it
  writes credentials, runs `up -d --build` (which **recreates `argos-ingest`**)
  and reloads the broker. Check that the source matches what is deployed first.
- Map matching runs inside ingest and calls OSRM, so no `is_raw=false` rows
  appear until step 3 is up.
- Follow the [API upgrade order](api/README.en.md#deployment) for web recording,
  sensor sharing and phone GPS retries. API setup adds a separate
  `ARGOS_WEB_RIDE_TOKEN` for the web server. Broker setup adds permissions
  for the two replicas to exchange live summaries. Neither requires a new
  container.

### Optional

| Service | What runs | Start | Stop | Status | Docs |
| --- | --- | --- | --- | --- | --- |
| Grafana Cloud private tunnel | container `argos-grafana-cloud-pdc-1` (needs PostgreSQL) | `docker compose -f server/grafana-cloud/compose.yaml up -d` | same with `down` | same with `ps` | [grafana-cloud](grafana-cloud/README.en.md) |
| Simulated stack (ports 24222, 25432, 28767) | containers `argos-sim-*` | `tools/sim-stack/simctl start` | `tools/sim-stack/simctl stop` | `tools/sim-stack/simctl status` | [sim-stack](../tools/sim-stack/README.en.md) |
| Riding light (Matter bulb) | LaunchAgent `com.argos.light` | `server/light/lightctl start` | `server/light/lightctl stop` | `server/light/lightctl status` | [light](light/README.en.md) |
| Qwen3-TTS ride narration, `127.0.0.1:18769` | LaunchAgent `com.argos.qwen-tts` | `server/qwen-tts/qwenttsctl start` | `server/qwen-tts/qwenttsctl stop` | `server/qwen-tts/qwenttsctl status` | [qwen-tts](qwen-tts/README.md) |
| STM32 display feed | LaunchAgent `com.argos.reverse-geocoding` | `devices/stm32-display/tools/stm32ctl start` | `devices/stm32-display/tools/stm32ctl stop` | `devices/stm32-display/tools/stm32ctl status` | [STM32.md](../docs/hardware/STM32.en.md) |
| Ingest tunnel, pi0805 | LaunchAgent `com.argos.tailscale-ingest-tunnel` | `launchctl kickstart gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | `launchctl bootout gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | `launchctl print gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | [network](network/README.en.md) |
| Ingest tunnel, pi2305 | LaunchAgent `com.argos.pi2305-ingest-tunnel` | as above with `com.argos.pi2305-ingest-tunnel` | as above | as above | [network](network/README.en.md) |
| Beszel monitoring hub, `127.0.0.1:8090` | LaunchAgent `com.argos.beszel` | `launchctl kickstart gui/$(id -u)/com.argos.beszel` | `launchctl bootout gui/$(id -u)/com.argos.beszel` | `python3 server/beszel/setup.py status` | [beszel](beszel/README.en.md) |

Notes:

- The tunnels are what bring Pi data in: without them the core runs but receives
  nothing. After `bootout`, load an agent again with
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist`.
- `simctl start` rebuilds the simulated ingest, API and Pi images from the
  working tree. It shares only the live OSRM engine.

## Check everything (read-only)

```sh
docker ps --filter name=argos- --format 'table {{.Names}}\t{{.Status}}'
launchctl list | grep com.argos
tools/sim-stack/simctl status
server/light/lightctl status
devices/stm32-display/tools/stm32ctl status
tools/argosctl/argosctl --host pi0805 status --json
tools/argosctl/argosctl --host pi2305 status --json
```

Expected: nine live containers (`argos-postgres-postgres-1`,
`argos-jetstream-broker`, `argos-ingest`, `argos-osrm-osrm-1`,
`argos-api-caddy-1`, `argos-api-api-1`, `argos-api-api-2`,
`argos-api-tailscale-1`, `argos-grafana-cloud-pdc-1`) plus five `argos-sim-*` while the simulation is up,
and six LaunchAgents when ride narration is enabled: `com.argos.tailscale-ingest-tunnel`,
`com.argos.pi2305-ingest-tunnel`, `com.argos.light`,
`com.argos.reverse-geocoding`, `com.argos.beszel`, `com.argos.qwen-tts`. In `launchctl list` the first
column is the PID (`-` means not running) and the second is the last exit code;
a tunnel shows 255 there after any reconnect, which is normal while it has a PID.

`argosctl` exit 0 means the status was collected, not that the sensors have
valid data: read `health` and the freshness fields.

## Full backend tests

From the repository root, run both the [API](api/README.en.md#tests) and
[ingest](ingest/README.en.md#development-and-tests) suites with one command.

```sh
server/test-backend
```

The runner creates an empty PostgreSQL cluster on a private Unix socket
and starts JetStream on a random loopback port. The tests use the canonical
schema and their own fixtures. The runner ignores inherited database and
broker settings, stops the temporary services and removes their files on exit.
Both suites must run. Any failure or skipped test makes the command fail.

For a new checkout, use Python 3.11 or newer and put PostgreSQL 18
(`initdb`, `pg_ctl`, `createdb`) and `nats-server` 2.12 on `PATH`.
PostGIS and TimescaleDB must be installed for that PostgreSQL version.
Run as a regular user. No running server, Docker stack or device is needed.
Install the Python dependencies once from the repository root.

```sh
python3 -m venv server/.venv
server/.venv/bin/python -m pip install -r server/api/requirements.txt -r server/ingest/requirements.txt
```

The runner uses `server/.venv` when present. The individual component
commands remain available for quick checks without PostgreSQL or NATS.

## Other folders

| Folder | Purpose |
| --- | --- |
| [argosctl](../tools/argosctl/README.en.md) | Read-only Pi diagnostics over Tailscale SSH |
| [argos-sensor-sim](../tools/sensor-sim/README.en.md) | Synthetic sensor readings: CLI and the iOS HTTP contract |
| [db-viewer](db-viewer/README.en.md) | Read-only database login for Beekeeper Studio |
| [reverse-geocoding](reverse-geocoding/README.en.md) | Source of the STM32 display feed service (`com.argos.reverse-geocoding`) and the firmware's protobuf decoder |
| `ble/` | Host-side installer that pins a Pi's rear-radar receiver address, and its test |
| [deployments](deployments/README.en.md) | The current pi2305 preparation record |
| [records](../docs/records/README.en.md) | Read-only history. Nothing there is run |
| [backups](backups/README.md) | Recovery archives. Preserve byte for byte |
