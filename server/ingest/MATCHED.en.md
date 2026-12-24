# Map matching on the Mac

[한국어](MATCHED.md) · **English**

Since 2026-10-12 the Mac does the matching. `argos_ingest/matcher.py`, running
inside `argos-ingest`, reads each rider's raw fixes newly committed during a
ride from `app.gps_points`, asks the local OSRM engine (`ARGOS_OSRM_URL`, default
`http://host.docker.internal:15000`) about each consecutive pair, and appends
the inferred points as `is_raw=false` rows. It keeps the former Pi row format.

- Only fixes that belong to a ride (`session_id` set) are matched. Fixes outside
  a ride are skipped: only ride history reads matched points, and points outside
  a ride are deleted after a minute.
- Every GPS source is matched, each as its own chain. A rider's Pi
  (`pi0805`/`pi2305`, historically `pi2304`) and paired phone (`iphone08`/`iphone23`) are never mixed
  in one pair. The inferred rows keep the `device` they were matched from.
- Both sources need a position and measurement time. A Pi needs positive fix
  quality and HDOP from 0 through 10. The phone needs horizontal accuracy from
  0 through 25 m.
- The [OSRM match service](https://project-osrm.org/docs/v5.24.0/api/#match-service)
  uses each positive phone accuracy as the measurement uncertainty in metres.
  Pi HDOP has no distance unit, so the Pi uses OSRM's default. A zero phone
  radius also uses the default. The 50 m acceptance limit below still applies.
- A pair is never bridged across a source session change, a ride change, a
  pause, a non-increasing second, a gap over 120 seconds or a speed over 15 m/s.
  The recorded pause intervals split the chain even if neither device sent a
  fix during the pause.
- Every delivery is stored. For each device, the matcher remembers the latest
  usable time for up to 32 recent combinations of source session and ride.
  Replaying an older batch from one of them leaves the current path intact.
  A new source session can start with an earlier time, and a fix still ahead
  of the server's clock can be replaced by a corrected time. This check
  compares the original GPS timestamp with the exact receipt time.
- OSRM must return one matching with confidence 0.5 or more and bicycle steps
  that connect end to end. The matcher checks that both snapped positions
  and the actual path endpoints are within 50 m of their measured fixes.
  Both the reported leg distance and the length of the step geometry must
  imply a speed of at most 15 m/s.
- `after_row` and `before_row` are now Mac `point_id` values of the two raw fixes.
- On restart, the matcher records both riders' latest committed raw points
  before either GPS consumer starts. It skips those points and earlier history
  while still processing queued batches. The first scan uses the same ten-minute
  arrival window as the startup cursor so a batch still committing at startup
  can be read afterward. Later scans also look back ten minutes from the last
  receipt so a small backward adjustment of the database clock cannot hide
  new points. The point ID determines which rows have already been processed.
- The OSRM response has a ten-second deadline, including the headers and the
  entire body. If OSRM is unreachable or sends an incomplete reply, the matcher
  retries the same pair up to 30 times. A genuine `NoMatch` or `NoSegment`
  ends the attempt. Raw GPS storage continues independently.

Ride history (`server/api/argos_api/history.py`) uses both sources in one
ride: the phone is preferred, and Pi fixes fill the times where the phone has no
usable fix within five seconds in the same continuous recording segment.
It returns matched points in place of the
measured fixes they cover, keeps measured fixes no match covers, and marks each
point with `matched`. Speed on a
matched point is the measured speed of the fix it follows.

The Pi matcher, its SQLite database, the `argos.rider*.gps.matched` channel and
the `ARGOS_GPS_MATCHED` stream were removed on 2026-10-12 and are not to be
reintroduced. Nothing travels over NATS for matching.

## Setup

Requires the PostgreSQL container and the OSRM engine on Mac port 15000. The
matcher runs inside the shared `argos-ingest` container. For each accepted pair
`matcher.py` gives every coordinate of OSRM's path a time and inserts the rows
in one transaction (`store`). A path of more than 20,000 points is not used.
From `server`:

```sh
python3 ingest/setup-matched-role.py
docker compose -f nats/compose.yaml up -d --build ingest
docker compose -f nats/compose.yaml logs --tail=20 ingest
```

Setup creates the ingest role `argos_matched_ingest`, which the whole container
logs in as (see [README.md](README.en.md)); the matcher has no login of its own.
Credentials stay in `~/.config/argos/matched-ingest/ingest.env`.

## Tests and stopping

Mac unit tests, from `server/ingest` with requirements installed:
`python -m unittest tests.test_matcher -v`.
Set `ARGOS_MATCH_TEST_POSTGRES=1`, `ARGOS_MATCH_SCHEMA` and an administrator
login in `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` to run database tests. They create and remove only a
uniquely named `argos_matched_test_*` database, connecting to the `postgres`
maintenance database to do so; `ARGOS_MATCH_SCHEMA` is the path
to `../postgres/sql/schema.sql`.

Stopping `argos-ingest` pauses both matching and raw GPS storage.
On a graceful stop, both consumers finish writes already underway.
The matcher then checks for their final commits using its existing cursors.
It allows ten seconds to start outstanding pairs and finishes any pair already
in progress. A database or OSRM outage, a longer backlog or an abrupt exit
can leave some raw fixes unmatched. Restart still skips committed history.

## Stored rows

The matcher assigns evenly spaced timestamps to the OSRM coordinates between
each consecutive pair of real GPS observations. For `N` coordinates spanning
`t0` to `t1`, coordinate `i` receives `t0 + round(i*(t1-t0)/(N-1))` milliseconds.
For example, five coordinates between 10:00:00 and 10:00:20 receive times
00, 05, 10, 15 and 20 seconds. Coordinate spacing does not affect this formula.
It does not estimate actual speed or stops. When storing a path, coordinates
at either endpoint's millisecond keep the exact timestamp of that GPS sample.
This keeps even sub-millisecond ride and pause boundaries intact.

- Rows are in `app.gps_points` with `is_raw=false`. They have a time and a
  position; altitude, speed, course and the receiver columns are NULL.
- `details` records `event_id`
  (`r<rider>:<source session>:<first row>:<last row>:bike-v2`), `confidence` and
  `after_row`/`before_row`, the two raw fixes that bound the interpolation. Rows
  stored before 2026-10-12 also carry `point_index`, `ts_ms`, `source_session`,
  `synthetic` and `timestamp_method`; nothing reads those.
- `source_session_id` and `device` are those of the raw fixes.
- Time is not unique: a fix shared by two pairs is stored at the end of one
  path and the start of the next, and rounding can produce equal timestamps.
  The points of one match are in `point_id` order.
- Only accepted matches have points. Low-confidence, long-gap and other rejected
  pairs are logged for diagnosis without manufacturing a path.
- PostgreSQL appends every point of a match in one transaction. No
  event-ID/hash deduplication exists.
- `session_id` is the user-ride link assigned from the inferred time; matching
  never creates sessions.

```sql
SELECT user_id, device, source_session_id, point_time, lat, lon,
       details->>'event_id' AS event_id,
       (details->>'after_row')::bigint AS after_row,
       (details->>'before_row')::bigint AS before_row,
       (details->>'confidence')::float8 AS confidence
FROM app.gps_points
WHERE NOT is_raw
ORDER BY point_time, point_id LIMIT 100;
```

## History

Until 2026-10-12 each Pi ran its own matcher (Pi GPS SQLite → OSRM →
`matches.sqlite3` → `argos.rider{1,2}.gps.matched` → Mac consumer). Events and
verification recorded from it are in
[../records/ingest/matched-validation/](../../docs/records/ingest/matched-validation/).
