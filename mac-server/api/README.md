# Argos API for iOS sessions and internal GPS readers

The native app in `argos-ios` controls one ride with
**Start → Pause → Resume → Finish**. The Mac API writes `argos.app.sessions`.
Pi collection keeps running in every state. All sensor samples remain stored;
only samples inside an active recording interval receive the ride's session ID.

## iOS authentication and session contract

`GET /v1/session` and `POST /v1/session` require a **Google ID token** in
`Authorization: Bearer …`. The server checks Google's signature, issuer, expiry,
the native iOS client audience, verified email, and the active user/Pi assignment.
The app refreshes its token through GoogleSignIn. No shared server credential is
embedded in the app. The internal reader token cannot control sessions.

Configure `ARGOS_IOS_GOOGLE_CLIENT_ID` in the private
`~/.config/argos/api/api.env` to match the app's `GOOGLE_CLIENT_ID`.
Configure `ARGOS_SESSION_API_URL` in the iOS xcconfig. The deployed HTTPS address
is `https://argos-web-api.example-tailnet.ts.net`; this is the existing API service identity.

A GET returns `{"session": null}` or the latest owned session. A session has
`id`, `device`, `revision`, `status` (`recording`, `paused`, `finished`),
`started_at_ms`, nullable `paused_at_ms` and nullable `stopped_at_ms`.
All timestamps are UTC Unix milliseconds.

Commands:

```json
{"action":"start","request_id":"a-client-generated-retry-uuid"}
{"action":"pause","session_id":"the-server-returned-uuid","revision":0}
{"action":"resume","session_id":"the-server-returned-uuid","revision":1}
{"action":"finish","session_id":"the-server-returned-uuid","revision":2}
```

PostgreSQL generates `session_id`. The Start request ID only prevents duplicates
if a reply is lost, including across an app restart. A user can have one active
session; a different Start key returns 409 until it is resumed or finished. Pause and Resume retain the same session ID. Finish also works while
recording. Revision checks reject stale commands with 409; another user's
session returns 404. Repeating the immediately preceding command returns its
committed result. Sessions expire after 12 hours.

The iOS controls change their displayed state after server confirmation. If a
request fails, the app displays an error and can retry; it never displays an
unconfirmed write as saved. A session is restored from the API on app activation.
Starting or resuming requires a fresh iPhone GPS fix. Phone route/metric snapshots
remain local per Google account; the phone also uploads recorded GPS through the
points endpoint below.

## iPhone ride GPS

`POST /v1/session/points` (Google ID token) appends the phone's GPS for one of
the rider's own sessions:

```json
{"session_id":"the-server-returned-uuid","points":[
  {"t_ms":1791737691205,"lat":37.5,"lon":126.9,"accuracy_m":5,
   "altitude_m":20,"speed_mps":5,"course_deg":90}]}
```

1 to 200 points; `altitude_m`, `speed_mps` and `course_deg` are optional; times
may be up to seven days old and at most two minutes ahead. The reply is
`{"stored": n}`; another rider's or an unknown session returns 404. Rows go to
`app.gps_points` as `device='iphone08'` for a `pi0805` ride or `device='iphone23'`
for a `pi2304` ride, `is_raw=true`, with
`source_session_id='iphone-<session id>'`; the insert trigger links each point
to the ride containing its time, so a point from a pause or before Start has a
NULL `session_id`. Storage is append-only: an upload repeated after a lost reply
is stored twice. `/v1/gps/latest` does not filter by device, so the newest raw
point can be the Pi's or the iPhone's.

The server derives the phone name from the authenticated user's requested ride,
not a caller-supplied device or the user's current Pi assignment. These are paired
rider labels, not hardware identifiers. History uses the matching named phone but
keeps its existing `source='iphone'` API category and pagination contract.

## iOS History (read-only)

Both endpoints require the same Google ID token as native sessions and always
scope reads to the authenticated rider. The shared internal reader token is
rejected. Only sessions with both `started_at` and `stopped_at` appear; recording
and paused sessions are excluded.

| Endpoint | Query | Response |
|---|---|---|
| `GET /v1/history` | `limit` (default 30, max 100), `cursor` | `sessions`, `next_cursor`, `more` |
| `GET /v1/history/{session_id}/points` | `limit` (default/max 2000), `cursor` | `session`, `source`, `pauses`, `snapshot_at_ms`, `points`, `next_cursor`, `more` |

Sessions use the native session fields plus `synthetic`, ordered by start time
descending. Points contain `id` (decimal string), `time_ms`, `lat`, `lon`, nullable
`speed_kmh` and `synthetic`, ordered by measurement time then point ID. Times are
UTC Unix milliseconds. `pauses` contains `[start_ms, end_ms)` intervals.

A route selects usable raw iPhone points from the ride's paired phone, or its
Pi if no phone points are available. `source` is `iphone`, `pi0805` or `pi2304`.
Pagination retains this source and a receipt cutoff so newly arriving samples
do not enter an already-open route. Refreshing loads a new snapshot. Follow
`next_cursor` while `more` is true; cursors are scoped to the rider and endpoint.
The iOS app interpolates the marker by time and breaks trails across pauses,
missing fixes and implausible jumps. No session or point is written by History.

An unfinished, missing or other rider's session returns 404; invalid query or
cursor returns 400, expired/invalid Google credentials 401. An empty completed
session returns an empty point list. All responses use `Cache-Control: no-store`.

## Where the other rider is

`POST /v1/commentary` (Google ID token) returns one Korean sentence for the
phone to speak about the other active rider: which side they are on, how far,
and both speeds. The phone calls it about every 30 seconds while recording.
The body is `{}` or `{"uwb_m": 12.4}`; a UWB distance replaces the GPS gap.

```json
{"line":"KHS, 앞쪽 40미터, 시속 14킬로미터. 나는 시속 22킬로미터.",
 "facts":{"gap_m":40,"where":"ahead","my_speed_kmh":22,"other_speed_kmh":14}}
```

Both are null unless each rider has a usable raw fix (Pi or phone) from the
last 15 seconds. `where` is `ahead`, `behind` or `beside` relative to the
caller's travel over the last 20 seconds, or a compass side (`N`, `NE`, …)
while the caller is not moving. Speeds are null when unknown.

Both riders always see each other; this is independent of Pi team sharing.
The sentence is built here from `app.gps_points`, with no language model and no
stored state, so either replica can answer.

## STM32 room reading

`GET /v1/environment/latest` uses the same Google ID token as sessions and
returns `{"environment": null}` or the newest `app.environment` row from the
last day: `device`, `temperature_c`, `humidity_pct`, nullable `light_pct`
(relative, not lux), `received_at_ms` and server-computed `age_seconds`. It is
read-only and shared by all active riders; the reading is the board's room.

## Internal read endpoints

Existing trusted device services retain their private `ARGOS_API_TOKEN`:

| Endpoint | Query | Purpose |
|---|---|---|
| `/health` | none; no authentication | DB connectivity/schema health |
| `/v1/users` | cursor, limit | Registered users |
| `/v1/gps/latest` | user_id | Latest raw GPS, including outside sessions |
| `/v1/gps/sessions` | user_id, cursor, limit | User rides |
| `/v1/gps/points` | session_id, cursor, limit | Raw points within a ride |

These endpoints support GET/HEAD only. The shared reader token is intended for
trusted services; user_id is a filter, not per-user authorization. Missing GPS
values are NULL, unknown/future timestamps are stale, and a successful DB read
does not prove a valid position fix. Large point identifiers are decimal strings.
See [OpenAPI](openapi.json) and [STM32 integration](STM32.md).

## Deploy and verify

The two API replicas share the existing read/write-limited database role.
Caddy distributes requests on port 8767; the existing Tailscale HTTPS sidecar
provides the phone's endpoint. Private credentials remain outside the repository.

```sh
python3 mac-server/api/setup.py
docker compose -f mac-server/api/compose.yaml -f mac-server/api/compose.tailscale.yaml build api
docker compose -f mac-server/api/compose.yaml -f mac-server/api/compose.tailscale.yaml up -d --no-deps api
```

For a fresh DB use `mac-server/postgres/sql/schema.sql`. Existing DBs at the
previous session schema use migrations 016 and 017 after a backup. Do not run
bootstrap against a populated DB. [Database contract](../postgres/README.md).

API tests use `ARGOS_TEST_ADMIN_DSN` to create and remove disposable databases.
Set PYTHONPATH to `mac-server/api:mac-server/ingest`,
then run `python -m unittest discover -s mac-server/api/tests -v`.
Use the API and ingestion test requirements on the Mac. No Python is added to Pi.

Authentication follows Google's [native backend guidance](https://developers.google.com/identity/sign-in/ios/backend-auth).
