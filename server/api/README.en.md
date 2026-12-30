# Argos central API

[한국어](README.md) · **English**

The iPhone app and web dashboard use the same rides in PostgreSQL
(`argos`, schema `app`). Two replicas of this Flask service handle requests.
The Mac's light and STM32 feed read GPS through the same API.

The API asks the private Mac OSRM engine for bicycle directions. Separately,
`argos-ingest` matches recorded GPS and stores the inferred paths for playback.
The API also calls Qwen3-TTS for narration and uses Core NATS for live updates.
The Pis never call it. The machine-readable contract is [openapi.json](openapi.json).

## Source

| File | What it holds |
|---|---|
| `argos_api/app.py` | The HTTP layer: the access table, request validation, the routes and error replies |
| `argos_api/store.py` | The connection pool and the plain reads (health, rider lookup, latest position, room reading, recent fixes) |
| `argos_api/sessions.py` | Rides: Start, Pause, Resume, Finish, expiry and phone GPS upload (the only writes) |
| `argos_api/history.py` | Finished rides and their routes; the route query is commented step by step |
| `argos_api/web_ride.py` | Shared ride summary and incremental Pi trail |
| `argos_api/routing.py` | Bicycle directions from the Mac's existing OSRM graph |
| `argos_api/sensors.py`, `argos_api/phone_feed.py` | Reading validation, expiration and live distribution |
| `argos_api/commentary.py` | The spoken line about the other rider (pure functions) |
| `argos_api/narration.py` | Current ride metric validation, Korean summary and internal Qwen3-TTS client |
| `argos_api/devices.py` | The rider → Pi and Pi → phone-label pairing, defined once |
| `argos_api/google_auth.py` | Google ID token verification |
| `argos_api/__main__.py` | Starts waitress |

## Authentication

All three families send `Authorization: Bearer …`. The path determines which applies
(the `RIDER_PATHS` table and `authenticate()` in `argos_api/app.py`). The check
runs before routing, so a missing path answers like an existing one until the
caller is authenticated.

| Family | Credential | Used by | Methods |
|---|---|---|---|
| Rider | Google ID token of the native iOS client | iOS app | GET, POST |
| Internal | shared `ARGOS_API_TOKEN` | Mac services and the web proxy | GET/HEAD only |
| Web ride | separate `ARGOS_WEB_RIDE_TOKEN` | Web proxy for `/v1/ride` only | GET, HEAD, POST |

- **Rider:** the server checks Google's signature, issuer, expiry, the iOS client
  audience (`ARGOS_IOS_GOOGLE_CLIENT_ID`) and the verified email, then requires an
  active `app.users` row whose `userid` is that email and whose Pi is the one
  assigned to that rider (1 → `pi0805`, 2 → `pi2305`; `argos_api/devices.py`). Every read and write is
  scoped to that rider; no `user_id` is accepted from the caller. Failures: 401
  (token), 403 (not an active rider), 503 (sign-in not configured or Google unreachable).
- The internal reader cannot change rides or call the iOS endpoints.
- For `/v1/ride` and `/v1/sensors`, the web server derives
  `X-Argos-User-Email` and `X-Argos-Rider-Id` from the verified Google session
  and the fixed roster. The Mac checks the active account, rider ID and Pi
  assignment on each request. A mismatch returns 403. Keep both web server
  credentials out of the browser and the iOS app.
- `/health` needs no credential.

Server secrets and the database password live in `~/.config/argos/api/api.env`
(mode 0600, created by `setup.py`), never in the repository.

## Endpoints

| Path | Method | Auth | Caller |
|---|---|---|---|
| `/health` | GET | none | Caddy and container health checks |
| `/v1/session` | GET, POST | rider | iOS `Sources/RideSession.swift` |
| `/v1/session/points` | POST | rider | iOS `Sources/PhoneGPSUpload.swift` |
| `/v1/session/sensors` | POST | rider | iOS `Sources/WebSensorSharing.swift` |
| `/v1/session/narration` | POST | rider | iOS Doraemon voice command |
| `/v1/history` | GET | rider | iOS `Sources/RideHistory.swift` |
| `/v1/history/{session_id}/points` | GET | rider | iOS `Sources/RideHistory.swift` |
| `/v1/history/points` | GET | rider | iOS `Sources/RideHistory.swift` for legacy ride IDs |
| `/v1/commentary` | POST | rider | iOS `Sources/RideCommentary.swift` |
| `/v1/team` | GET | rider | iOS `Sources/TeamView.swift` |
| `/v1/environment/latest` | GET | rider | iOS `Sources/RoomEnvironment.swift` |
| `/v1/gps/latest?user_id=N` | GET, HEAD | internal | Ride light, STM32 feed and web connection check |
| `/v1/gps/latest?user_id=N&source=pi` | GET, HEAD | internal | Web map and team positions |
| `/v1/route` | GET | internal | Bicycle route planner |
| `/v1/sensors` | GET | internal | Signed-in rider's sensor panel |
| `/v1/ride` | GET, POST | web ride | Web recorder |

The caller-less `/v1/users`, `/v1/gps/sessions` and `/v1/gps/points` were removed
on 2026-10-12. Errors are always `{"error": {"code", "message"}}`; unknown or repeated query
parameters return 400; a database failure returns 503 with `Retry-After: 5`.
Every response carries `Cache-Control: no-store`.

### Ride session: `/v1/session`

GET returns `{"session": null}` or the rider's latest session: `id`, `device`,
`revision`, `status` (`recording`, `paused`, `finished`), `started_at_ms`,
nullable `paused_at_ms` and `stopped_at_ms` (UTC Unix milliseconds).

`GET /v1/session?session_id=<uuid>` returns that rider's specific session even
after the web dashboard has stopped it and started a new ride. The phone uses
the returned cutoff to reconcile background recording. An unknown ID or a
different rider's ID returns `{"session": null}`. Use one canonical lower-case
UUID. Both forms apply the same 12-hour expiry.

POST accepts one command per request.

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
automatically 12 hours after its start. The API checks expiry after acquiring
the rider lock and uses that same instant for the command. If the server
clock moves backwards, a change that would reverse or overlap ride intervals
returns 409 until the clock catches up.

Pi collection continues throughout a ride. A transition only rechecks stored
GPS points and telemetry from that instant through the ride's 12-hour limit.
Repeating a successful Start does not rescan old rides. The insert trigger
assigns late arrivals by sample time, so samples from a pause or outside a
ride have no `session_id`.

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
never from the caller.
The database assigns one receipt time to an entire batch after acquiring the
rider lock. This keeps phone and Pi inserts in the order the matcher reads.

For a ride upload, send a new canonical lowercase UUID in `Idempotency-Key`
and keep the key and ordered points together until receipt. After a lost
reply, either API replica can return the original `stored` count without
writing or announcing the points again. Reuse with different retained
measurements, a different ride or count returns 409. This check uses the
request ID on the stored points, under the rider lock. It covers the seven-day
upload window while any point remains. If a retry has crossed the time limit,
the API checks all retained receipts before rejecting the batch. Once all
out-of-ride points expire, their request ID expires with them.

Only HTTP 400 with `error.code` equal to `point_time_out_of_range` confirms that
the keyed upload has no retained receipt and wrote no points. Keep the points
whose timestamps fall between `error.min_t_ms` and `error.max_t_ms` inclusive.
Send a nonempty, strictly smaller batch under a new key. Never split the
original on a transport error, an ambiguous 400 or a conflict. Different keys,
legacy unkeyed requests and all Pi deliveries remain append-only. Deploy the
API before the new app.
See the [optional lookup index](../postgres/sql/phone-upload-index.sql).

Without `session_id` the points are the rider's position outside a ride, which
the iOS app sends every 3 seconds while it is open so the other rider still sees
this one (`GET /v1/team`). They are stored with the phone label of the rider's
current Pi, `source_session_id='iphone'` and no `session_id`.

### Web recording

`GET /v1/ride` returns the latest ride, its elapsed seconds excluding pauses
and up to 500 Pi trail points in arrival order. An empty account gets
`ride: null`. Continue with `?cursor=…`, including after `more` becomes false,
to collect late GPS and matches. Replace the displayed trail on `reset: true`.
Keep measured points separate from inferred points. Connect estimates only
within the same `segment`, ordered by `index`. Matches across gaps over two
minutes and Pi timestamps at least ten seconds ahead of receipt are excluded
from the trail. All raw reports remain in storage under the normal retention
rules. Full two-source history is on iOS.

`POST /v1/ride` starts or finishes the same session as iOS. To start, send
`{"action":"start","id":"<new request UUID>"}` and reuse that UUID if the reply
is lost. To finish a recording or paused ride, send
`{"action":"stop","id":"<ride UUID>","revision":0}` with the revision currently
displayed. The web status for a finished ride is `saved`. Refresh after a
409 conflict. Pause and resume stay on iOS.

### Live sensors

`POST /v1/session/sensors` accepts the paired `device`, `sent_at_ms` and optional
`uwb` (distance in metres), `radar` (target count) and `lora` (link status).
Each included reading carries `age_ms`. Omitted readings clear earlier values.
The iPhone sends these summaries only when **Share live sensors** is enabled
and the app is active, including outside rides. Raw frames and LoRa positions
stay on the phone. Sending without a broker connection returns 503.

`GET /v1/sensors` combines the newest summary with satellite count from the
assigned Pi's latest raw report. GPS remains independent of the phone.
Readings expire after 5 seconds for GPS, 8 for UWB, 2 for radar and 15 for
LoRa. The browser includes transport time and clears expired values between
polls. The API retains only one summary per rider in memory for up to 15
seconds. The direct UDP route still supplies the phone's local radar alerts.

### Bicycle directions

`GET /v1/route` accepts only `origin_lat`, `origin_lon`, `destination_lat` and
`destination_lon` in decimal degrees. It returns the snapped waypoints, GeoJSON
line, distance, duration and ordered turns from the private South Korea graph.
Every turn includes a `mode` of `cycling` or `pushing bike` so clients can
indicate where to dismount and when to resume cycling.
The API checks that both snaps stay within the requested 200 m radius, that
turns occur in travel order and that the line starts and ends at those snaps.
It allows 2 m for vertex rounding or trimmed edges and the larger of 5 m or
10 percent for differences between the full line and reported distance.
Malformed coordinates return 400. Disconnected or uncovered endpoints return
422. A busy, unavailable or invalid engine response returns 503. Each replica
limits routing to two concurrent calls with a ten-second deadline.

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

### Ride history

The signed-in rider can read their own finished sessions.

| Endpoint | Query | Response |
|---|---|---|
| `GET /v1/history` | `limit` (default 30, max 100), `cursor` | `sessions`, `next_cursor`, `more` |
| `GET /v1/history/{session_id}/points` | `limit` (default and max 2000), `cursor` | `session`, `source`, `pauses`, `snapshot_at_ms`, `points`, `next_cursor`, `more` |
| `GET /v1/history/points` | `session_id` (required), `limit`, `cursor` | Same route and pagination for legacy identifiers |

Use the query form for identifiers containing slashes, question marks or other
reserved characters. Encode the stored ID as one UTF-8 query value, including
`%2B` for a literal plus sign. Ride commands still require canonical UUIDs.

Sessions are the session fields plus `synthetic`, newest first. History retains
fractional milliseconds on both ride boundaries so that a point exactly at
Start or Finish stays inside the playback window. Live session commands keep
integer milliseconds. Points are `id`
(decimal string), `time_ms`, `lat`, `lon`, nullable `speed_kmh`, `synthetic` and
`matched`, ordered by measurement time. A route uses both GPS sources: the paired
phone is preferred and the Pi fills the times where the phone has no usable fix
within 5 seconds. Road-matched points (`matched=true`) replace the measured fixes
they were inferred from only when those fixes are still consecutive in playback.
Each endpoint is checked separately. If an older match rounded a point into a
pause or outside the ride, playback keeps the original measurement there and
uses the surviving matched points between the fixes.
If the other receiver or a late upload fills an interval, its measurements take
precedence over a previously inferred path through that interval. `source`
is `iphone` when the ride has a usable phone fix, otherwise the Pi name. The
cursor keeps the first page's receipt time and last committed point ID. A batch
still being written at that time becomes visible on a fresh read. Follow
`next_cursor` while `more` is true. `pauses` are
`[start_ms, end_ms)` intervals. Phone preference applies separately on each
side of a pause. Invalid references, points outside their two fixes and matches
across a pause, receiver restart or gap over two minutes leave the original
measurements visible. For long rides the query reads an hour at a time, including
neighbouring fixes for matching and phone preference. It checks the remaining
ride when there are too few points to fill the page.
Both the route and the ride list mark
rides containing synthetic data, even if the preferred source hides all the
labelled points. An unfinished, missing or other rider's ride returns 404.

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
caller is not moving. Heading and estimated speed compare fixes from the same
device and source session. After a receiver change or restart, the API uses
a compass side and leaves estimated speeds unknown until it has comparable
fixes. No language model, no stored state. Both riders always see
each other; this is independent of Pi team sharing.

### Other riders' position: `GET /v1/team`

`{"members":[{"id":"rider2","name":"KHS","position":{"lat":37.5,"lon":127.0},"sample_age_s":2.4}]}`:
every other active rider with the newest usable raw fix from the last 15 seconds,
from the Pi or the paired phone, in a ride or not. The team map and commentary
exclude synthetic samples, future times and undated positions. A Pi report
of lost fix clears that receiver's earlier positions, even if the receiver
lost its clock. A recent phone position remains eligible. `position` and `sample_age_s`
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
`app.gps_points` (`is_raw`). For compatibility with the two Mac callers,
`batch_id` is the point's `point_id` and `point_index` is always 0. Use the position as current only
when `has_fix` is true and `stale` is false. A Pi reporting zero quality has
no fix even if coordinates remain. A live position requires both measurement
and receipt times to be less than 10 seconds old and neither may be in the
future. A timestamp at least 10 seconds ahead of receipt can never meet both
conditions. Such reports and receipts still in the future after a server clock
correction cannot hide a corrected reading. The API returns them as stale
when there is no other report. Undated reports use receipt time for
ordering and remain stale. A known rider without points
returns 200 with `point: null`; an unknown `user_id` returns 404. `batch_id` is a
decimal string. Both callers read it on Mac loopback (`http://127.0.0.1:8767`).
The STM32 board itself does not call this API; it polls the Mac feed described in
the workspace [STM32 guide](../../docs/hardware/STM32.en.md).

The [web proxy](../../apps/web/README.en.md) adds `source=pi` and sends the
target account in `X-Argos-User-Email`. The shared reader token is still
required. This filter only returns a raw, non-synthetic report from the
currently assigned Pi. The response adds `device` even when `point` is null.
An absent, ambiguous or inactive account, a different rider ID, or a mismatched
Pi returns 403. The proxy checks the viewer's assignment with HEAD before
requesting a teammate's report. It enforces a five-second limit on both
measurement and receipt times.

## Deployment

`compose.yaml` runs two `api` replicas (read-only containers, user `nobody`)
behind one Caddy load balancer ([Caddyfile](Caddyfile), round robin), published
on `127.0.0.1:8767`. The replicas reach the database as `postgres:5432` on the
`argos-postgres_default` network with the login `argos_api_reader`.

The replicas also join `argos-nats_default` and, as the broker login `api`,
announce the newest point of each stored `POST /v1/session/points` batch on
`argos.riderN.phone.gps` for the STM32 feed ([argos_api/phone_feed.py](argos_api/phone_feed.py)).
The selection prefers a plausible timestamp and the last point wins a tie.
This is best effort and independent of the upload receipt. Each replica also
publishes and subscribes to `argos.*.phone.sensors` on Core NATS.

**Upgrade order**

1. Between rides, run the [broker setup](../nats/README.en.md#start-and-deploy)
   to reload the new permissions and rebuild ingest. It preserves the existing
   broker credentials. Confirm the [Mac OSRM engine](../osrm/README.en.md)
   is running. The API uses `ARGOS_OSRM_URL`, defaulting to
   `http://host.docker.internal:15000` in Compose.
2. Run API setup and rebuild both replicas as below. Setup adds the missing
   `ARGOS_WEB_RIDE_TOKEN` without rotating the existing reader token. For
   existing databases the owner can apply the [optional retry lookup index](../postgres/sql/phone-upload-index.sql)
   between rides. Fresh installs include it.
3. Put the same `ARGOS_WEB_RIDE_TOKEN` in the [web server environment](../../apps/web/README.en.md#database-connection)
   and redeploy the web app. Keep it separate from the reader and session
   secrets. An unconfigured web recorder stays disabled.
4. Update iOS after the Mac accepts upload keys. Sensor sharing defaults to
   off for each account and requires the rider's own Pi and a physical phone.

`compose.tailscale.yaml` adds a Tailscale sidecar in Caddy's network namespace
(profile `tailscale`, node `argos-web-api`). `tailscale/serve.json` serves
`https://argos-web-api.example-tailnet.ts.net` and proxies it to port 8767; this is
the address in the iOS app's `ARGOS_SESSION_API_URL`. Funnel is enabled there, so
the address is also reachable from outside the tailnet; set `AllowFunnel` to
false to stop that. The node identity is in the `tailscale-state` volume: keep it.

```sh
cd server/api
python3 setup.py     # creates or upgrades api.env and provisions the database role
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

For the full API and ingest suites with temporary PostgreSQL and NATS, run
[`server/test-backend`](../README.en.md#full-backend-tests) from the repository root.
Run `make test-python` at the repository root for a quick check, or use the commands below.

```sh
cd server/api
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
env -u ARGOS_TEST_ADMIN_DSN -u ARGOS_TEST_NATS_SERVER \
  PYTHONPATH=.:../ingest .venv/bin/python -m unittest discover -s tests
```

`PYTHONPATH` must include `../ingest` because some test modules import the ingest
code; `requirements-dev.txt` adds the ingest requirements for the same reason.

- `ARGOS_TEST_ADMIN_DSN` enables the database tests. They create a new database
  from `schema.sql`, use it and drop it, so the DSN needs a login that may create
  databases. **Never give it the live server (port 5432).** Use the simulation's
  PostgreSQL on `127.0.0.1:25432` (`../../tools/sim-stack/simctl start`; credentials in
  `~/.config/argos/sim/postgres.env`).
- Set `ARGOS_TEST_NATS_SERVER` to the path of a local `nats-server` executable
  for cross-replica tests. They start a temporary loopback broker with fresh
  credentials, verify expiration and delivery, and stop it on exit.
- To try the HTTP API by hand, use the simulation's API on
  `http://127.0.0.1:28767` (token in `~/.config/argos/sim/api.env`), not port 8767.
  See [sim-stack](../../tools/sim-stack/README.en.md).

Earlier validation reports are in [`../../docs/records/api/VALIDATION.md`](../../docs/records/api/VALIDATION.en.md).
