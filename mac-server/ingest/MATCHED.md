# Map matching on the Mac

Since 2026-10-12 the Mac does the matching. `argos_ingest/matcher.py`, running
inside `argos-ingest`, reads each rider's newly committed raw fixes from
`app.gps_points`, asks the local OSRM engine (`ARGOS_OSRM_URL`, default
`http://host.docker.internal:15000`) about each consecutive pair, and appends
the inferred points as `is_raw=false` rows. It is a port of the former Pi
matcher with the same policy and row format:

- Every GPS source is matched, each as its own chain: a rider's Pi
  (`pi0805`/`pi2304`) and paired phone (`iphone08`/`iphone23`) are never mixed
  in one pair. The inferred rows keep the `device` they were matched from.
- A Pi fix is usable with a position, a GPS time and HDOP of 10 or better; a
  phone fix with a position, a time and an accuracy radius of 25 m or better.
- A pair is never bridged across a session change, a non-increasing second, a
  gap over 120 seconds or a speed over 15 m/s.
- OSRM's answer is used only as one matching with confidence 0.5 or more, every
  point snapped within 50 m, bicycle modes only and a plausible leg speed.
- `after_row` and `before_row` are now Mac `point_id` values of the two raw fixes.
- It starts at the newest raw point after a restart and does not backfill.
  If OSRM is unreachable it retries the same pair; raw GPS storage is unaffected.

Ride history (`mac-server/api/argos_api/history.py`) uses both sources in one
ride: the phone is preferred, and Pi fixes fill the times where the phone has no
usable fix within five seconds. It returns matched points in place of the
measured fixes they cover, keeps measured fixes no match covers, and marks each
point with `matched`. Speed on a
matched point is the measured speed of the fix it follows.

The Pi matcher, its SQLite database, the `argos.rider*.gps.matched` channel and
the `ARGOS_GPS_MATCHED` stream were removed on 2026-10-12 and are not to be
reintroduced. Nothing travels over NATS for matching.

## Setup

Requires the PostgreSQL container and the OSRM engine on Mac port 15000. The
matcher runs inside the shared `argos-ingest` container. For each accepted pair
`matcher.py` passes the two fixes, OSRM's confidence and the timed points to
`argos_ingest/match_store.py`, which checks them once more and inserts the rows.
The check refuses a path that is not consistent with its fixes: points out of
order, a point's time outside its pair of fixes, endpoints that do not keep the
GPS times, a coordinate out of range, a gap over 120 seconds, confidence under
0.5, or fewer than 2 or more than 20,000 points. From `mac-server`:

```sh
python3 ingest/setup-matched-role.py
docker compose -f nats/compose.yaml up -d --build ingest
docker compose -f nats/compose.yaml logs --tail=20 ingest
```

Setup creates the ingest role `argos_matched_ingest`, which the whole container
logs in as (see [README.md](README.md)); the matcher has no login of its own.
Credentials stay in `~/.config/argos/matched-ingest/ingest.env`.

## Tests and stopping

Mac unit tests, from `mac-server/ingest` with requirements installed:
`python -m unittest tests.test_matcher tests.test_match_store -v`.
Set `ARGOS_MATCH_TEST_POSTGRES=1`, `ARGOS_MATCH_SCHEMA` and an administrator
login in `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` to run database tests. They create and remove only a
uniquely named `argos_matched_test_*` database, connecting to the `postgres`
maintenance database to do so; `ARGOS_MATCH_SCHEMA` is the path
to `../postgres/sql/schema.sql`. `ARGOS_MATCH_PI_EVENTS` can point
to `../records/ingest/matched-validation/complete-events.json`, events recorded
from the former Pi matcher: its accepted matches must still pass the check.

The matcher cannot be stopped on its own: stopping `argos-ingest` also pauses raw
GPS and telemetry storage. Raw rows are kept either way, and matching resumes at
the newest raw point when the container starts again.

## Stored rows

The matcher assigns evenly spaced timestamps to the OSRM coordinates between
each consecutive pair of real GPS observations. For `N` coordinates spanning
`t0` to `t1`, coordinate `i` receives `t0 + round(i*(t1-t0)/(N-1))` milliseconds.
For example, five coordinates between 10:00:00 and 10:00:20 receive times
00, 05, 10, 15 and 20 seconds. Coordinate spacing does not affect this formula;
it does not estimate actual speed or stops. Original GPS timestamps remain intact.

- Rows are in `app.gps_points` with `is_raw=false`. They have a time and a
  position; altitude, speed, course and the receiver columns are NULL.
- `details` records `timestamp_method=uniform_index_v1`, `event_id`
  (`r<rider>:<source session>:<first row>:<last row>:bike-v2`),
  `point_index`, `ts_ms`, confidence, the source session, `synthetic=false` and
  `after_row`/`before_row`, the two raw fixes that bound the interpolation.
- `source_session_id` is that of the raw fixes. Only when no row of that source
  session is left (points outside a ride are deleted after a minute) is it
  stored as `r<rider>-<source session>`.
- Identity is `(event_id, point_index)`; time is not unique. Rounding or slightly
  different OSRM leg endpoints can produce equal timestamps.
- Only accepted matches have points. Low-confidence, long-gap and other rejected
  pairs are logged for diagnosis without manufacturing a path.
- PostgreSQL appends every point of a match in one transaction. No
  event-ID/hash deduplication exists.
- `session_id` is a nullable user-ride link assigned from the inferred time;
  matching continues outside recording and never creates sessions.

```sql
SELECT user_id, device, source_session_id, point_time, lat, lon,
       details->>'event_id' AS event_id,
       (details->>'point_index')::integer AS point_index,
       (details->>'after_row')::bigint AS after_row,
       (details->>'before_row')::bigint AS before_row,
       (details->>'confidence')::float8 AS confidence
FROM app.gps_points
WHERE NOT is_raw
ORDER BY point_time, event_id, point_index LIMIT 100;
```

## History

Until 2026-10-12 each Pi ran its own matcher (Pi GPS SQLite → OSRM →
`matches.sqlite3` → `argos.rider{1,2}.gps.matched` → Mac consumer). Events and
verification recorded from it are in
[../records/ingest/matched-validation/](../records/ingest/matched-validation/).
