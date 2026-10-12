# Argos central read API

Deployment note (2026-10-11): the running container was subsequently rebuilt
from `/Users/alexpereira/Library/CloudStorage/Dropbox/Argos/mac-server/api`.
That active source now preserves both `/v1/route` and `/v1/gps/latest`; the
latest-GPS route was restored there for the STM32 reverse-geocoding service.
This directory retains the earlier address-lookup implementation.

The MacBook serves authenticated JSON reads from the existing PostgreSQL database.
Sensors continue to publish through NATS → ingestion → PostgreSQL. This service
does not ingest data, control rides, or change the existing Pi/iPhone API.

## Start

Requires Docker, the running `argos-postgres` Compose stack, and the existing
`public.users`, `gps_ingest`, and `app` schemas. Install
[../address-data/schema.sql](../address-data/schema.sql) before deploying this
version; real address imports can follow later. The `app` views are installed by
the migrations in [../postgres/README.md](../postgres/README.md). From this directory:

```sh
python3 setup.py
docker compose up -d --build
curl --fail http://127.0.0.1:8767/health
```

Setup creates the dedicated `argos_api_reader` database role. It generates a
database password and a bearer token in `~/.config/argos/api/api.env` with mode
0600, outside the project/Dropbox directory. Re-running setup reuses those values.
`ARGOS_API_SECRET_DIR` overrides the directory for both setup and Compose.
Never commit that file or include its contents in logs.

The API starts automatically with Docker (`restart: unless-stopped`). The Mac
must stay awake, Docker must be running, and clients must be able to reach it.
Stop only this API with `docker compose down`; the database and ingestion keep running.

For the existing public HTTPS deployment, build and update with the Tailscale
overlay so its shared network connection follows the new API container:

```sh
docker compose -f compose.yaml -f compose.tailscale.yaml --profile tailscale up -d --build
```

This `argos-stm32/api` directory is now the deployment source. The original
`mac-server/api` copy is retained for reference; deploy updates from here. Credentials
remain in the existing private configuration directory. See [STM32.md](STM32.md)
for the latest GPS URLs and firmware response handling.

## Client access

Default base URL: `http://127.0.0.1:8767`. `/health` is public and reveals only
readiness. Every `/v1/` request requires `Authorization: Bearer YOUR_TOKEN`.
The token is a shared prototype credential granting read access to **all users**;
`user_id` is a filter, not an authorization boundary.

This example reads the token privately and requests users without printing it:

```sh
python3 - <<'PY'
from pathlib import Path
import json, urllib.request
settings = dict(line.split('=', 1) for line in
                (Path.home() / '.config/argos/api/api.env').read_text().splitlines())
request = urllib.request.Request('http://127.0.0.1:8767/v1/users',
    headers={'Authorization': 'Bearer ' + settings['ARGOS_API_TOKEN']})
with urllib.request.urlopen(request, timeout=10) as response:
    print(json.dumps(json.load(response), indent=2))
PY
```

For Pi/iPhone access on a trusted private LAN, set the Mac's actual private
interface address and recreate this API container:

```sh
ARGOS_API_BIND_IP=192.168.1.20 docker compose up -d
```

Replace the example address; clients then use `http://192.168.1.20:8767` and the
bearer token. Save `ARGOS_API_BIND_IP=...` in a local `.env` file for subsequent
Compose runs. `ARGOS_API_PORT` overrides the host port. PostgreSQL remains bound
to localhost on the host. HTTP does not encrypt the token or GPS data: use an
HTTPS reverse proxy or encrypted tunnel for access beyond a trusted LAN.
No browser CORS is enabled; cross-origin browser integration needs an explicit
origin policy or a same-origin proxy. Native clients can send bearer headers.

## Contract

Machine-readable schemas: [openapi.json](openapi.json).
GET and HEAD are supported; mutations and OPTIONS return 405 after authentication.
All responses use `Cache-Control: no-store`. Unknown/repeated query parameters
are rejected rather than silently ignored.

| Endpoint | Query | Response |
|---|---|---|
| `/health` | none | `{"status":"ok"}`; 503 when database/schema is unavailable |
| `/v1/users` | `cursor`, `limit` (default 100) | `users`, `next_cursor`, `more` |
| `/v1/gps/sessions` | optional `user_id`, `cursor`, `limit` (default 100) | `sessions`, `next_cursor`, `more` |
| `/v1/gps/points` | required `session_id`, `cursor`, `limit` (default 500) | `points`, `next_cursor`, `more` |
| `/v1/gps/latest` | required `user_id` | `user_id`, `point`, `has_fix`, `age_seconds`, `stale`, `address` |

Every limit is 1–500. URL-encode parameter values, particularly opaque session
IDs containing `/`, spaces, or non-ASCII characters. IDs are never cast to the
legacy numeric telemetry-session IDs. Unknown GPS sessions return 404; known
sessions with no points return an empty successful page. A user filter with no
matching sessions returns an empty page.

User fields: `user_id` (integer), `username` (string).
Session fields: `session_id` (string), `user_id` (integer), `first_received_at`
(UTC ISO 8601 string). First received time is not the ride's start time.

Point fields:

- Identity: `batch_id` (decimal **string**, safe for JavaScript bigint values),
  `point_index` (integer). Together they uniquely identify a stored reading.
- `received_at`: batch receive time, a UTC ISO 8601 string.
- `latitude_deg`, `longitude_deg`, `altitude_m`, `speed_kmh`, `course_deg`, `hdop`:
  numbers or null, preserving explicit zero and missing values.
- `utc_year`, `utc_month`, `utc_day`, `utc_hour`, `utc_minute`: integers or null;
  `utc_second`: number or null, preserving fractional/leap seconds.
- `satellites_used`, `fix_quality`: integers.

Receiver UTC components remain separate to preserve the source representation.
Receive time does not replace missing GPS time. Coordinates are returned as
stored; clients should inspect fix quality before treating a position as valid.
This API does not provide matched paths, inferred ride state, or telemetry counts.

### Latest GPS per user

`GET /v1/gps/latest?user_id=1` selects one point across all the user's sessions.
Ordering is receiver `recorded_at`, falling back to `received_at` for a point
without a valid receiver timestamp. Equal times are resolved by descending
`received_at`, `batch_id`, then `point_index`. A late upload with an older known
measurement time cannot displace a more recent measurement.

`point` contains `session_id`, `batch_id` (decimal string), `point_index`,
`recorded_at`, `received_at`, coordinates, altitude, speed, course, satellite
count, fix quality, and HDOP. Timestamps use UTC ISO 8601; `recorded_at` is null
when unknown. The existing history endpoint retains its original UTC components.

`has_fix` means both coordinates are present; valid zero coordinates stay valid.
The newest sample is returned even when it has no position, so an older good
fix does not hide loss of GPS. `age_seconds` measures server time minus receiver
time, rounded to milliseconds. It is null without receiver time and negative
for a future timestamp. `stale` is true when time is unknown, in the future,
or at least 10 seconds old; it is computed before age rounding. A usable current
position requires both `has_fix=true` and `stale=false`.

A known user with no points returns HTTP 200 with `point: null`, `has_fix: false`,
`age_seconds: null`, and `stale: true`. An unknown user returns 404. Missing,
invalid, repeated, and extra query parameters return 400. Authentication and
the shared-token permissions are the same as other API routes.

### Official road-name address

`address` is an additive object on the latest-GPS response. It reports
`nearby`, `not_loaded`, `no_match`, `no_fix`, or `no_data`. A nearby match
includes the official full `road_address`, compact `display_address`,
`match_type: nearest_entrance`, `distance_m`, source month and checksum.
Only entrances within 100 meters are eligible. The lookup does not change
GPS coordinates or imply the point belongs to the matched building.
See [../address-data/README.md](../address-data/README.md) for provenance and
nationwide import. The API role still cannot write to the database.

### Pagination

Treat cursors as opaque. Each cursor is tied to its endpoint and filter; reuse
the same `session_id`/`user_id` when following it. Changing the limit is allowed.
Use `next_cursor` on the next request and continue while `more=true`.

Points are ordered by `(batch_id, point_index)`, not receiver timestamp. At the
tail (`more=false`), retain the cursor and poll again for newly committed points.
An empty response preserves the supplied cursor. An initially empty collection
returns `next_cursor: null`; omit the cursor parameter on the next poll.
Ingestion serializes batches within each session before allocating batch IDs,
so a later commit for that session cannot hide behind an already returned ID.
This depends on preserving that ingestion contract for all writers.

Users are ordered by ID; sessions are ordered by session ID with C collation.
Those lists are browse pagination, not change feeds: restart listing without a
cursor to discover newly inserted IDs that sort before an earlier page. Responses
use a consistent database snapshot per request, not across the entire traversal.
After a database restore/replacement, discard old cursors and reload.

### Errors

```json
{"error":{"code":"invalid_request","message":"limit must be between 1 and 500"}}
```

400 invalid parameters/cursors; 401 missing/wrong bearer token; 404 unknown path
or session; 405 unsupported method; 503 database unavailable or busy (retry after
5 seconds); 500 unexpected server error. Errors never expose SQL or credentials.

## Implementation and tests

Flask + Waitress provide the HTTP service; Psycopg uses a pool of at most four
connections, a five-second pool wait and SQL timeout, and read-only transactions.
The dedicated database role has SELECT only on needed tables/batch columns.
Raw protobuf payloads are not accessible to that role. The container runs as an
unprivileged user with a read-only filesystem and no Linux capabilities.

```sh
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
```

Set `ARGOS_TEST_ADMIN_DSN` to an administrative PostgreSQL DSN to enable the seven
database tests. They create a uniquely named disposable database, apply the real
schemas and current migrations, test with synthetic data, and drop only that
database afterward. The existing `argos_viewer`, `grafana_reader`, and
`argos_api_reader` roles must be provisioned for the migrations' grants. The ten
boundary tests run without PostgreSQL. Do not put a password in shell history.

For running outside Docker, supply standard `PGHOST`, `PGPORT`, `PGDATABASE`,
`PGUSER`, `PGPASSWORD` variables and `ARGOS_API_TOKEN`, then run
`.venv/bin/python -m argos_api`. `ARGOS_DATABASE_URL` can replace the PG connection
variables. Use the provisioned reader role, not a database administrator.

References: [Flask/Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/),
[Psycopg pools](https://www.psycopg.org/psycopg3/docs/advanced/pool.html).
