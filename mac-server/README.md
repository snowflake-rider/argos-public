# Mac server

Everything except the sensors runs on this Mac. The Pis only send.

```text
Pi argos-sensor-stream → SSH tunnel → argos-jetstream-broker → argos-ingest → PostgreSQL
                                                                    ↕ OSRM (map matching)
iPhone → argos-web-api (Tailscale) → Caddy → 2 × API → PostgreSQL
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
| 1 | PostgreSQL, database `argos` | `argos-postgres-postgres-1` | `docker compose -f mac-server/postgres/compose.yaml -f mac-server/postgres/environment.yaml up -d` | same with `stop` | same with `ps` | [postgres](postgres/README.md) |
| 2 | Broker and ingest (GPS, video clip events, map matching) | `argos-jetstream-broker`, `argos-ingest` | `docker compose -f mac-server/nats/compose.yaml up -d` | same with `stop` | same with `ps` | [nats](nats/README.md), [ingest](ingest/README.md) |
| 3 | OSRM bicycle routing, Mac port 15000 | `argos-osrm-osrm-1` | `make -C argos-osrm up` | `make -C argos-osrm stop` | `make -C argos-osrm status` | [argos-osrm](../argos-osrm/README.md) |
| 4 | API behind Caddy, published over Tailscale | `argos-api-caddy-1`, `argos-api-api-1`, `argos-api-api-2`, `argos-api-tailscale-1` | `docker compose -f mac-server/api/compose.yaml -f mac-server/api/compose.tailscale.yaml --profile tailscale up -d` | same with `stop` | same with `ps` | [api](api/README.md), [TAILSCALE](api/README.md) |

Notes:

- Always pass both files for PostgreSQL and for the API; the running containers
  were created that way. Without `--profile tailscale` the phone endpoint is not
  managed.
- Step 2 needs the PostgreSQL network (`argos-postgres_default`) and the
  credentials under `~/.config/argos/jetstream/`. On a new machine, or to
  rebuild ingest and re-provision streams, use
  `mac-server/ingest/.venv/bin/python mac-server/nats/setup.py` instead: it
  writes credentials, runs `up -d --build` (which **recreates `argos-ingest`**)
  and reloads the broker. Check that the source matches what is deployed first.
- Map matching runs inside ingest and calls OSRM, so no `is_raw=false` rows
  appear until step 3 is up.
- First-time API credentials: `python3 mac-server/api/setup.py`.

### Optional

| Service | What runs | Start | Stop | Status | Docs |
| --- | --- | --- | --- | --- | --- |
| Webcam recorder | container `argos-recording-video-recorder-1` (needs the broker) | `docker compose -f mac-server/video-ingest/compose.yaml up -d` | same with `stop` | same with `ps` | [video-ingest](video-ingest/README.md) |
| Grafana Cloud private tunnel | container `argos-grafana-cloud-pdc-1` (needs PostgreSQL) | `docker compose -f mac-server/grafana-cloud/compose.yaml up -d` | same with `down` | same with `ps` | [grafana-cloud](grafana-cloud/README.md) |
| Simulated stack (ports 24222, 25432, 28767) | containers `argos-sim-*` | `mac-server/sim-stack/simctl start` | `mac-server/sim-stack/simctl stop` | `mac-server/sim-stack/simctl status` | [sim-stack](sim-stack/README.md) |
| Riding light (Matter bulb) | LaunchAgent `com.argos.light` | `mac-server/light/lightctl start` | `mac-server/light/lightctl stop` | `mac-server/light/lightctl status` | [light](light/README.md) |
| Qwen3-TTS ride narration, `127.0.0.1:18769` | LaunchAgent `com.argos.qwen-tts` | `mac-server/qwen-tts/qwenttsctl start` | `mac-server/qwen-tts/qwenttsctl stop` | `mac-server/qwen-tts/qwenttsctl status` | [qwen-tts](qwen-tts/README.md) |
| STM32 display feed | LaunchAgent `com.argos.reverse-geocoding` | `argos-stm32/tools/stm32ctl start` | `argos-stm32/tools/stm32ctl stop` | `argos-stm32/tools/stm32ctl status` | [STM32.md](../STM32.md) |
| Ingest tunnel, pi0805 | LaunchAgent `com.argos.tailscale-ingest-tunnel` | `launchctl kickstart gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | `launchctl bootout gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | `launchctl print gui/$(id -u)/com.argos.tailscale-ingest-tunnel` | [network](network/README.md) |
| Ingest tunnel, pi2304 | LaunchAgent `com.argos.pi2304-ingest-tunnel` | as above with `com.argos.pi2304-ingest-tunnel` | as above | as above | [network](network/README.md) |
| Beszel monitoring hub, `127.0.0.1:8090` | LaunchAgent `com.argos.beszel` | `launchctl kickstart gui/$(id -u)/com.argos.beszel` | `launchctl bootout gui/$(id -u)/com.argos.beszel` | `python3 mac-server/beszel/setup.py status` | [beszel](beszel/README.md) |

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
mac-server/sim-stack/simctl status
mac-server/light/lightctl status
argos-stm32/tools/stm32ctl status
mac-server/argosctl/argosctl --host pi0805 status --json
mac-server/argosctl/argosctl --host pi2304 status --json
```

Expected: ten live containers (`argos-postgres-postgres-1`,
`argos-jetstream-broker`, `argos-ingest`, `argos-osrm-osrm-1`,
`argos-api-caddy-1`, `argos-api-api-1`, `argos-api-api-2`,
`argos-api-tailscale-1`, `argos-recording-video-recorder-1`,
`argos-grafana-cloud-pdc-1`) plus five `argos-sim-*` while the simulation is up,
and six LaunchAgents when ride narration is enabled: `com.argos.tailscale-ingest-tunnel`,
`com.argos.pi2304-ingest-tunnel`, `com.argos.light`,
`com.argos.reverse-geocoding`, `com.argos.beszel`, `com.argos.qwen-tts`. In `launchctl list` the first
column is the PID (`-` means not running) and the second is the last exit code;
a tunnel shows 255 there after any reconnect, which is normal while it has a PID.

`argosctl` exit 0 means the status was collected, not that the sensors have
valid data: read `health` and the freshness fields.

## Other folders

| Folder | Purpose |
| --- | --- |
| [argosctl](argosctl/README.md) | Read-only Pi diagnostics over Tailscale SSH |
| [argos-sensor-sim](argos-sensor-sim/README.md) | Synthetic sensor readings: CLI and the iOS HTTP contract |
| [db-viewer](db-viewer/README.md) | Read-only database login for Beekeeper Studio |
| [team](team/README.md) | Notes on the two-rider GPS pairing |
| `ble/` | Host-side installer that pins a Pi's rear-radar receiver address, and its test |
| [deployments](deployments/README.md) | The current pi2305 preparation record |
| [records](records/README.md) | Read-only history. Nothing there is run |
| [backups](backups/README.md) | Recovery archives. Preserve byte for byte |
