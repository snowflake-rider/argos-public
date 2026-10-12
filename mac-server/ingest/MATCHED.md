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
matcher runs inside the shared `argos-ingest` container and builds each match as
a schema-v2 event (the format the Pi used to publish), which
`argos_ingest/matched.py` validates and stores in the same process. From `mac-server`:

```sh
python3 ingest/setup-matched-role.py
docker compose -f nats/compose.yaml up -d --build ingest
docker compose -f nats/compose.yaml logs --tail=20 ingest
```

Setup provisions the existing `argos_matched_ingest` role for the unified GPS
and session tables. Credentials stay in
`~/.config/argos/matched-ingest/ingest.env`.

## Tests and stopping

Mac unit tests, from `mac-server/ingest` with requirements installed:
`python -m unittest tests.test_matcher tests.test_matched -v`.
Set `ARGOS_MATCH_TEST_POSTGRES=1`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `PGHOST`
and `ARGOS_MATCH_SCHEMA` to run database tests. They create and remove only a
uniquely named `argos_matched_test_*` database; `ARGOS_MATCH_SCHEMA` is the path
to `../postgres/sql/schema.sql`. `ARGOS_MATCH_PI_EVENTS` can point
to `../records/ingest/matched-validation/complete-events.json`, events recorded
from the former Pi matcher.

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

- Rows are in `app.gps_points` with `is_raw=false`; `app.matched_gps_points` is
  a compatibility view over them.
- `details` records `timestamp_method=uniform_index_v1`, `event_id`,
  `point_index`, confidence, the source session and `after_row`/`before_row`,
  the two raw fixes that bound the interpolation.
- Identity is `(event_id, point_index)`; time is not unique. Rounding or slightly
  different OSRM leg endpoints can produce equal timestamps.
- Only accepted matches have points. Low-confidence, long-gap and other rejected
  pairs are logged for diagnosis without manufacturing a path.
- PostgreSQL appends every point of a match in one transaction. No
  event-ID/hash deduplication exists. Synthetic events are refused in production.
- `session_id` is a nullable user-ride link assigned from the inferred time;
  matching continues outside recording and never creates sessions.

```sql
SELECT user_id, source_session, recorded_at, latitude_deg, longitude_deg,
       inferred, timestamps_inferred, timestamp_method, after_row, before_row
FROM app.matched_gps_points
ORDER BY recorded_at, event_id, point_index LIMIT 100;
```

## History

Until 2026-10-12 each Pi ran its own matcher (Pi GPS SQLite → OSRM →
`matches.sqlite3` → `argos.rider{1,2}.gps.matched` → Mac consumer). Events and
verification recorded from it are in
[../records/ingest/matched-validation/](../records/ingest/matched-validation/).
