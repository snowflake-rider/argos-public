# Argos central API

[한국어](README.md) · **English**

One small Flask service on the Mac (`argos_api/`, served by waitress). It is the
only thing the iPhone app and the Mac helper services talk to for stored data:

- the iOS app controls a ride (**Start → Pause → Resume → Finish**), uploads the
  phone's GPS, and reads ride history, the other rider's position and the room reading;
- Mac services read each rider's latest GPS position.

It reads and writes PostgreSQL (`argos`, schema `app`) and nothing else. **It does
not call OSRM**: map matching is done by `argos-ingest`, and the API only reads
the matched rows. It holds no state, so either replica can answer any request.
The Pis never call it. The machine-readable contract is [openapi.json](openapi.json).

## Source

| File | What it holds |
|---|---|
| `argos_api/app.py` | The HTTP layer: the access table, request validation, the routes and error replies |
| `argos_api/store.py` | The connection pool and the plain reads (health, rider lookup, latest position, room reading, recent fixes) |
| `argos_api/sessions.py` | Rides: Start, Pause, Resume, Finish, expiry and phone GPS upload (the only writes) |
| `argos_api/history.py` | Finished rides and their routes; the route query is commented step by step |
| `argos_api/commentary.py` | The spoken line about the other rider (pure functions) |
| `argos_api/narration.py` | Current ride metric validation, Korean summary and internal Qwen3-TTS client |
| `argos_api/devices.py` | The rider → Pi and Pi → phone-label pairing, defined once |
| `argos_api/google_auth.py` | Google ID token verification |
| `argos_api/__main__.py` | Starts waitress |

## Authentication

Both families send `Authorization: Bearer …`; the path decides which one applies
(the `RIDER_PATHS` table and `authenticate()` in `argos_api/app.py`). The check
runs before routing, so a missing path answers like an existing one until the
caller is authenticated.

| Family | Credential | Used by | Methods |
|---|---|---|---|
| Rider | Google ID token of the native iOS client | iOS app | GET, POST |
| Internal | shared `ARGOS_API_TOKEN` | Mac services | GET/HEAD only |

- **Rider:** the server checks Google's signature, issuer, expiry, the iOS client
  audience (`ARGOS_IOS_GOOGLE_CLIENT_ID`) and the verified email, then requires an
  active `app.users` row whose `userid` is that email and whose Pi is the one
  assigned to that rider (1 → `pi0805`, 2 → `pi2305`; `argos_api/devices.py`). Every read and write is
  scoped to that rider; no `user_id` is accepted from the caller. Failures: 401
  (token), 403 (not an active rider), 503 (sign-in not configured or Google unreachable).
- **Internal:** `user_id` is a filter, not an authorization. The token cannot
  reach the rider endpoints, and a Google token cannot reach the internal ones.
- `/health` needs no credential.

Both secrets and the database password live in `~/.config/argos/api/api.env`
(mode 0600, created by `setup.py`), never in the repository.

## Endpoints

| Path | Method | Auth | Caller |
|---|---|---|---|
| `/health` | GET | none | Caddy and container health checks |
| `/v1/session` | GET, POST | rider | iOS `Sources/RideSession.swift` |
| `/v1/session/points` | POST | rider | iOS `Sources/PhoneGPSUpload.swift` |
| `/v1/session/narration` | POST | rider | iOS Doraemon voice command |
| `/v1/history` | GET | rider | iOS `Sources/RideHistory.swift` |
| `/v1/history/{session_id}/points` | GET | rider | iOS `Sources/RideHistory.swift` |
| `/v1/commentary` | POST | rider | iOS `Sources/RideCommentary.swift` |
| `/v1/team` | GET | rider | iOS `Sources/TeamView.swift` |
| `/v1/environment/latest` | GET | rider | iOS `Sources/RoomEnvironment.swift` |
| `/v1/gps/latest?user_id=N` | GET | internal | `server/light/argos_light.py`; STM32 feed `server/reverse-geocoding/argos_reverse/clients.py` |

The caller-less `/v1/users`, `/v1/gps/sessions` and `/v1/gps/points` were removed
on 2026-10-12. Errors are always `{"error": {"code", "message"}}`; unknown or repeated query
parameters return 400; a database failure returns 503 with `Retry-After: 5`.
Every response carries `Cache-Control: no-store`.

### Ride session: `/v1/session`

GET returns `{"session": null}` or the rider's latest session: `id`, `device`,
`revision`, `status` (`recording`, `paused`, `finished`), `started_at_ms`,
nullable `paused_at_ms` and `stopped_at_ms` (UTC Unix milliseconds). POST takes
one command:

```json
{"action":"start","request_id":"a-client-generated-retry-uuid"}
{"action":"pause","session_id":"the-server-returned-uuid","revision":0}
{"action":"resume","session_id":"the-server-returned-uuid","revision":1}
{"action":"finish","session_id":"the-server-returned-uuid","revision":2}
```

PostgreSQL generates the session ID (`app.sessions`). `request_id` only makes
Start safe to repeat after a lost reply. A rider has one unfinished session; a
second Start returns 409. Each change increases `revision`; a command carrying an
old revision returns 409, another rider's session 404, and repeating the command
that was just applied returns its result. An unfinished session is closed
automatically 12 hours after its start. Pi collection never stops: after each
change the API re-links the rider's GPS points and telemetry to the ride that
contains their time, so samples from a pause or outside a ride have no `session_id`.

### iPhone GPS: `POST /v1/session/points`

```json
{"session_id":"the-server-returned-uuid","points":[
  {"t_ms":1791737691205,"lat":37.5,"lon":126.9,"accuracy_m":5,
   "altitude_m":20,"speed_mps":5,"course_deg":90}]}
```

1 to 200 points; `altitude_m`, `speed_mps` and `course_deg` are optional; a time
may be up to seven days old and at most two minutes ahead. The reply is
`{"stored": n}`; an unknown or other rider's session returns 404. Rows go to
`app.gps_points` with `is_raw=true`, `horizontal_accuracy_m`,
`source_session_id='iphone-<session id>'` and the ride's paired phone label
(`iphone08` for a `pi0805` ride, `iphone23` for `pi2305` or a historical `pi2304` ride), taken from the ride,
never from the caller. Storage is append-only: a repeated upload is stored twice.

Without `session_id` the points are the rider's position outside a ride, which
the iOS app sends every 3 seconds while it is open so the other rider still sees
this one (`GET /v1/team`). They are stored with the phone label of the rider's
current Pi, `source_session_id='iphone'` and no `session_id`.

### Current ride voice: `POST /v1/session/narration`

The iPhone's EmbeddingGemma 2 classifier recognizes “아르고스 도라에몽” and
submits the current phone metric snapshot, using the same Google identity as
ride controls:

```json
{"session_id":"8ec63d7b-dbcf-46b0-b973-6eec51d73e99","distance_m":5200,
 "moving_seconds":1200,"current_speed_kmh":18,"max_speed_kmh":28}
```

All five fields are required. Distances are 0–10,000,000 metres, moving time
0–604,800 seconds and speeds 0–162 km/h. Send null for unknown current speed.
The API checks that this is the caller's unfinished session (under 12 hours),
builds a factual Korean summary from those totals and calls the native Mac
[Qwen3-TTS service](../qwen-tts/README.md) with the 16-second reference voice.
The JSON reply contains `session_id`, `line` and `audio_wav_base64` (PCM16 mono
24 kHz WAV). Neither audio nor the metric snapshot is stored. There is no
generative language model between the ride facts and TTS.

The session is checked again after synthesis; a finished or changed session
returns 409. These checks use read-only connections and never expire or relink
rides. Invalid metrics return 400, unavailable/busy TTS 503, invalid upstream
audio 502, and a synthesis timeout 504. The client allows 120 seconds; the
internal synthesis call allows 90 seconds. Microphone recognition and periodic
commentary pause during this request/playback so the app cannot hear its own
reply. Leaving Navigation, backgrounding, disabling the microphone or changing
the ride discards pending audio.

Set `ARGOS_TTS_URL=http://host.docker.internal:18769` and `ARGOS_TTS_TOKEN` in
the private `~/.config/argos/api/api.env`; the token must match the native
service's private configuration. It is separate from the shared reader token
and is never sent to the iPhone. Recreate only the API replicas after changing
their environment. Start the native service using `server/qwen-tts/qwenttsctl start`.

### History: `/v1/history`, `/v1/history/{session_id}/points`

Read-only; only finished sessions of the signed-in rider.

| Endpoint | Query | Response |
|---|---|---|
| `GET /v1/history` | `limit` (default 30, max 100), `cursor` | `sessions`, `next_cursor`, `more` |
| `GET /v1/history/{session_id}/points` | `limit` (default and max 2000), `cursor` | `session`, `source`, `pauses`, `snapshot_at_ms`, `points`, `next_cursor`, `more` |

Sessions are the session fields plus `synthetic`, newest first. Points are `id`
(decimal string), `time_ms`, `lat`, `lon`, nullable `speed_kmh`, `synthetic` and
`matched`, ordered by measurement time. A route uses both GPS sources: the paired
phone is preferred and the Pi fills the times where the phone has no usable fix
within 5 seconds. Road-matched points (`matched=true`) replace the measured fixes
they were inferred from; fixes no match covers are returned as measured. `source`
is `iphone` when the ride has a usable phone fix, otherwise the Pi name. The
cursor keeps a receipt cutoff, so points arriving later do not enter a route that
is being paged; follow `next_cursor` while `more` is true. `pauses` are
`[start_ms, end_ms)` intervals. An unfinished, missing or other rider's ride returns 404.

### Other rider: `POST /v1/commentary`

Body `{}` or `{"uwb_m": 12.4}` (a UWB distance replaces the GPS gap). Returns one
Korean sentence for the phone to speak, plus the facts behind it:

```json
{"line":"KHS, 앞쪽 40미터, 시속 14킬로미터. 나는 시속 22킬로미터.",
 "facts":{"gap_m":40,"where":"ahead","my_speed_kmh":22,"other_speed_kmh":14}}
```

Both are null unless each rider has a usable raw fix (Pi or phone, in a ride or
not) from the last 15 seconds. `where` is `ahead`, `behind` or `beside` relative
to the caller's travel over the last 20 seconds, or a compass side while the
caller is not moving. No language model, no stored state. Both riders always see
each other; this is independent of Pi team sharing.

### Other riders' position: `GET /v1/team`

`{"members":[{"id":"rider2","name":"KHS","position":{"lat":37.5,"lon":127.0},"sample_age_s":2.4}]}`:
every other active rider with the newest usable raw fix from the last 15 seconds,
from the Pi or the paired phone, in a ride or not. `position` and `sample_age_s`
are null without one. The iOS map uses it when the Pi-to-Pi position is missing.
Riders always see each other; independent of Pi team sharing.

### Room reading: `GET /v1/environment/latest`

`{"environment": null}` or the newest STM32 row of `app.environment` from the
last day: `device`, `temperature_c`, `humidity_pct`, nullable `light_pct`
(relative, not lux), `received_at_ms`, `age_seconds`. Shared by all riders.

### Latest position: `GET /v1/gps/latest?user_id=N`

```json
{"user_id":1,"point":{"session_id":null,"batch_id":"84851","point_index":0,
 "recorded_at":"…Z","received_at":"…Z","latitude_deg":37.5,"longitude_deg":126.9,
 "speed_kmh":14.2,"…":"…"},"has_fix":true,"age_seconds":1.2,"stale":false}
```

The newest raw point of the rider by measurement time, **including points outside
a ride** and from either the Pi or the phone. It is read straight from
`app.gps_points` (`is_raw`); the field names are kept for the two callers:
`batch_id` is the point's `point_id` and `point_index` is always 0. Use the position as current only
when `has_fix` is true and `stale` is false: a point 10 seconds old or more, or
with a missing or future measurement time, is stale. A known rider without points
returns 200 with `point: null`; an unknown `user_id` returns 404. `batch_id` is a
decimal string. Both callers read it on Mac loopback (`http://127.0.0.1:8767`).
The STM32 board itself does not call this API; it polls the Mac feed described in
the workspace [STM32 guide](../../docs/hardware/STM32.en.md).

## Deployment

`compose.yaml` runs two `api` replicas (read-only containers, user `nobody`)
behind one Caddy load balancer ([Caddyfile](Caddyfile), round robin), published
on `127.0.0.1:8767`. The replicas reach the database as `postgres:5432` on the
`argos-postgres_default` network with the login `argos_api_reader`.

The replicas also join `argos-nats_default` and, as the broker login `api`,
announce the newest point of each stored `POST /v1/session/points` batch on
`argos.riderN.phone.gps` for the STM32 feed ([argos_api/phone_feed.py](argos_api/phone_feed.py)).
This is best effort and never delays or fails an upload. Run
`server/nats/setup.py` first: it creates `~/.config/argos/jetstream/api.json`.

`compose.tailscale.yaml` adds a Tailscale sidecar in Caddy's network namespace
(profile `tailscale`, node `argos-web-api`). `tailscale/serve.json` serves
`https://argos-web-api.example-tailnet.ts.net` and proxies it to port 8767; this is
the address in the iOS app's `ARGOS_SESSION_API_URL`. Funnel is enabled there, so
the address is also reachable from outside the tailnet; set `AllowFunnel` to
false to stop that. The node identity is in the `tailscale-state` volume: keep it.

```sh
cd server/api
python3 setup.py     # first install only: creates api.env and the database role
docker compose -f compose.yaml -f compose.tailscale.yaml build api
docker compose -f compose.yaml -f compose.tailscale.yaml up -d --no-deps api
docker compose -f compose.yaml -f compose.tailscale.yaml --profile tailscale exec tailscale tailscale funnel status
curl --fail https://argos-web-api.example-tailnet.ts.net/health
```

Before rebuilding, check that the running containers match the source: other
work may have left undeployed edits here. If Caddy is recreated, recreate the
sidecar too (`--profile tailscale up -d --no-deps --force-recreate tailscale`).

### Database role

The login `argos_api_reader` is defined in
[`../postgres/sql/roles/argos_api_reader.sql`](../postgres/sql/roles/argos_api_reader.sql):
it may read users, GPS points, telemetry and environment readings, write ride
sessions, insert phone GPS points and re-link rows to a ride, and nothing else.
The name is historical. `setup.py` (live) and `sim-stack/simctl` (simulation)
apply that file and set the password in one transaction. The schema itself comes
from [`../postgres/sql/schema.sql`](../postgres/sql/schema.sql) for a new
database; the numbered migrations that brought the live database to that state
are kept as records in `docs/records/postgres/migrations/` and are not rerun.
See the [database notes](../postgres/README.en.md).

## Tests

```sh
make test-python          # from the repository root: builds build/venv/api and runs these
```

or by hand:

```sh
cd server/api
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
env -u ARGOS_TEST_ADMIN_DSN PYTHONPATH=.:../ingest .venv/bin/python -m unittest discover -s tests
```

This runs the tests that need no database (stub stores; the rest are skipped).
`PYTHONPATH` must include `../ingest` because some test modules import the ingest
code; `requirements-dev.txt` adds the ingest requirements for the same reason.

- `ARGOS_TEST_ADMIN_DSN` enables the database tests. They create a new database
  from `schema.sql`, use it and drop it, so the DSN needs a login that may create
  databases. **Never give it the live server (port 5432).** Use the simulation's
  PostgreSQL on `127.0.0.1:25432` (`../../tools/sim-stack/simctl start`; credentials in
  `~/.config/argos/sim/postgres.env`).
- To try the HTTP API by hand, use the simulation's API on
  `http://127.0.0.1:28767` (token in `~/.config/argos/sim/api.env`), not port 8767.
  See [sim-stack](../../tools/sim-stack/README.en.md).

Earlier validation reports are in [`../../docs/records/api/VALIDATION.md`](../../docs/records/api/VALIDATION.en.md).
