# Argos database viewer

Use the installed **Beekeeper Studio** app on the Mac. TablePlus was removed
on 2026-10-11 at the user's request.

Saved connection: **Argos PostgreSQL**

| Setting | Value |
|---|---|
| Type | PostgreSQL |
| Host / port | 127.0.0.1 / 5432 |
| Database | argos |
| User | argos_viewer |
| Schema | app |

The password is recorded in the workspace AGENTS.md at the user's request and
in `~/.config/argos/db-viewer/login.json` (mode 0600). Beekeeper saves the
connection details without persisting the password; enter it when connecting.
The role has SELECT privileges, read-only transactions by default, and a
30-second statement timeout. It cannot modify application tables.

Expand **app** and open **gps_points** for GPS readings. The five physical tables
and three derived views (`location`, `matched_gps_points`, `rides`) all belong to app. Hide Routines in the entity filter to
avoid the many PostgreSQL/PostGIS/Timescale functions.

Open **telemetry** for video references and detection counts. Sort
**received_at descending** and filter **kind** (`video`, `detections`, or
`other`). UWB, radar and LoRa rows were removed on 2026-10-12, when the Pis
stopped sending them to the Mac. `events` has been retired.

For recent arrivals, run:

```sql
SELECT point_id, received_at, point_time, session_id, is_raw, lat, lon,
       ground_speed_kmh, satellites_used, fix_quality
FROM app.gps_points
ORDER BY received_at DESC, point_id DESC
LIMIT 100;
```

Beekeeper 6.1.6 has manual refresh (Cmd+R or the refresh button); no periodic
auto-refresh setting was available in the installed app.

`python3 setup.py` provisions the read-only viewer account. Requires
`argos-postgres-postgres-1`. Retired pilot databases and old ingestion schemas
must not be recreated.
