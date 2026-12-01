# Current PostgreSQL storage

[한국어](SCHEMA_REVIEW.md) · **English**

The live database is `argos`. Application storage is five physical tables in
`app`: users, sessions, gps_points, telemetry, environment. The two views are `rides`
(the GPS points of each ride) and `ride_paths` (each ride's distance and route line, PostGIS). GPS is append-only. User identity is independent of a
ride; paused/out-of-session samples remain queryable.

Only the native iOS app controls rides through the Mac session API. Session IDs
are generated in PostgreSQL. The schema includes pause intervals and revisions
for correct late delivery and command retry behavior.

Leave PostgreSQL, PostGIS and TimescaleDB catalog/extension schemas system-managed,
including spatial_ref_sys and timescaledb_experimental. Do not infer unused data
from a schema name. Fresh database installation uses sql/schema.sql.

See [current contract](README.en.md) and [verification](../../docs/records/postgres/ios-sessions-verification.md).
