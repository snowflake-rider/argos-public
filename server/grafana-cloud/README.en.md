# Grafana Cloud private PostgreSQL connection

[한국어](README.md) · **English**

Target stack: https://argos.grafana.net (ID `1861261`).

Deployed and verified on 2026-10-10. Open the dashboard:

https://argos.grafana.net/d/argos-pi-data-flow

The dashboard refreshes every 15 seconds and is accessible by signing into
Grafana Cloud from a phone or computer; viewers do not need Tailscale.

The Compose service runs Grafana's official PDC agent on the existing PostgreSQL
Docker network. `PermitRemoteOpen=postgres:5432` limits the SSH tunnel to that
database endpoint. It publishes no host ports. The Mac, Docker, and an Internet
connection must remain available for cloud queries to work.

Store the PDC signing token in `server/grafana-cloud/.secrets/pdc.env`, inside
Dropbox as requested, with mode 0600 (parent directory 0700):

```text
GCLOUD_PDC_SIGNING_TOKEN=<PDC signing token>
```

Start and inspect:

```sh
docker compose -f server/grafana-cloud/compose.yaml config --quiet
docker compose -f server/grafana-cloud/compose.yaml up -d
docker compose -f server/grafana-cloud/compose.yaml logs --tail=50 pdc
```

Cloud PostgreSQL data-source settings:

- Name: `Argos PostgreSQL`; cloud UID: `bg0sywtq5l340e`.
  The import JSON prompts for this data source.
- Host: `postgres:5432`; database: `argos`; username: `grafana_reader`.
- Existing password: `ARGOS_GRAFANA_DB_PASSWORD` in `~/.config/argos/grafana/grafana.env`.
  `python3 server/grafana-cloud/setup-db-role.py` creates or repairs the role.
- PDC: the stack's default private data source network.
- PostgreSQL 18 (UI version selector: `15+`); TimescaleDB enabled.
- Maximum open connections: 5; maximum lifetime: 300 seconds, as saved by Cloud.
- PostgreSQL currently has TLS disabled. The Cloud-to-agent hop is encrypted
  by PDC SSH; the agent-to-PostgreSQL hop stays on the local Docker network.

The existing role defaults to read-only transactions, has a 15-second statement
timeout and a 10-connection limit. Never use the
database owner as the dashboard connection.

Import `pi-data-flow.json` using the Grafana dashboard JSON import form, then
select `Argos PostgreSQL`. It preserves dashboard UID `argos-pi-data-flow`.
The cloud copy explicitly includes string fields in the two stat cards and
contains cloud-specific phone access instructions. Verify all five query panels.
The dashboard contains receipt monitoring queries; it does not upload stored
rows during import. Executing its queries sends their results to Grafana Cloud.

Stop the tunnel with `docker compose -f server/grafana-cloud/compose.yaml down`.

Reference: https://grafana.com/docs/grafana-cloud/observe-and-act/connect-externally-hosted/private-data-source-connect/configure-pdc/

## Rides view dashboard

[Argos rides](https://argos.grafana.net/d/argos-rides/argos-rides) uses
`app.rides` for every data query and both query variables. Portable import:
[`rides.json`](rides.json), UID `argos-rides`, using the existing read-only
`Argos PostgreSQL` data source. Added on 2026-10-12.

- **Rider / Session:** select one, several, or All. The time range selects ride
  start dates; maps show each selected ride in full. Defaults: All, last 30 days,
  Asia/Seoul, one-minute refresh.
- **Selected rides:** distinct sessions and riders, raw and map-matched row counts.
- **Rides:** one summary row per session, with start/finish, point counts, the
  map's selected GPS source and route status. Click a Session link to open that
  ride alone.
- **Session maps:** a repeated Geomap, two per row, with one map per selected
  session. Each has coordinate-derived speed colors, a blue route, and
  START/FINISH markers. New sessions in the view appear on refresh.
- **Ride GPS points:** the newest 5,000 rows from the selected sessions, including
  rows without coordinates and both raw and map-matched points. Null values stay
  unavailable rather than becoming zero.

**GPS type** selects raw or map-matched coordinates. **GPS source** selects
Auto, Pi only, or iPhone only. Auto prefers the paired phone when it has timed
coordinates of the selected type, otherwise the Pi. A map never joins devices
or mixes raw and matched chains. These selectors affect maps and the summary's
map-status columns; row counts and the GPS table still include all stored rows.

Coordinates need a measurement time and valid latitude/longitude. The view
does not expose accuracy or fix-quality fields, so this dashboard does not
claim to filter by those. Its map source selection is intentionally simpler
than the older rider-stats distance calculation. The route line is suppressed
if any consecutive interval is nonpositive, over 10 seconds, or faster than
72 km/h; the points remain visible and the summary explains the missing line.
Sessions with no rows in `app.rides` are not listed.

Initial validation under `grafana_reader`: four sessions, two riders, 4,504 raw
rows and zero matched rows. Maps contain 7, 910, 1,776 and 1,785 timed coordinates;
the 26 remaining rows have no coordinates. All panel/variable queries, empty
selections, and Pi/phone/matched filters passed. Read-only fixtures verified
that gaps, duplicate timestamps and jumps suppress the line. No database or
sensor-service changes were needed.

Recovery exports and query validation:
`~/.local/state/argos/grafana-cloud/rides-view-20261012/`.

Verified in Grafana Cloud: all four repeated maps, a single-session selection,
the KHS rider filter, and the empty matched-GPS selection. The rider-stats
dashboard now has a **Rides · session maps** link; its queries were preserved.
Both Pis continued delivering fresh GPS points after publishing.
The final cloud export's panel SQL and map settings match `rides.json`.
Screenshots: `../../docs/records/grafana-cloud/rides-view-overview-20261012.png` and
`../../docs/records/grafana-cloud/rides-session-maps-20261012.png`.

Reference: [Grafana Geomap](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/geomap/).

## Rider stats dashboard

`rider-stats.json` is a second dashboard for the same data source: per-rider
totals, distance per day, average moving speed per ride, a ride table, and
selected-session GPS maps, speed profiles, and GPS details.
Import it the same way (Dashboards → New → Import → upload the file → select
`Argos PostgreSQL`). It keeps dashboard UID `argos-rider-stats`.

Imported into Grafana Cloud and verified on 2026-10-12:
https://argos.grafana.net/d/argos-rider-stats/argos-rider-stats

All four panels returned data through the existing `Argos PostgreSQL` data
source. The two rides dated 2026-10-11 19:00 KST are explicitly synthetic demo
records (`details.synthetic=true`, `details.is_demo=true`), not measured trips.
Both initially showed 4.88 km and 9.9 km/h. The ride table also showed LJH's
21-second app session: one usable phone point is insufficient to calculate
distance, although the current query displays 0 km and `no GPS` for that case.
The query currently includes demo records in the totals. The saved default is
the last 30 days in Asia/Seoul, refreshing every five minutes. Initial screenshot:
`../records/grafana-cloud/rider-stats-20261012.jpg`.

At the user's request on 2026-10-12, KHS's existing 1,776 synthetic points were
adjusted to increase both distance and moving speed by 10%. The synthetic path
was spatially scaled and its speed and course values updated; point IDs,
measurement/receipt times, ride membership, and synthetic labels were preserved.
Grafana now shows KHS at **5.37 km / 10.9 km/h**, while LJH remains at
**4.88 km / 9.9 km/h**. All four queries and ongoing Pi ingestion were verified.
The other 1,792 ride-linked GPS rows and all three sessions were unchanged.
Updated dashboard screenshot: `../records/grafana-cloud/rider-stats-khs-plus10-20261012.jpg`.

After the cleanup below, session counts were pi0805: 1 and pi2304: 1, both demo rides.
At the user's request on 2026-10-12, LJH's 21-second app session
`25cec46c-5e0c-4fed-abee-5252015ab4ff` was backed up and deleted. Its seven GPS
rows and 13 telemetry rows were preserved with `session_id=NULL`; all other
fields and the 3,561 demo GPS rows were unchanged. Both Grafana and Beekeeper
now show two sessions, and new GPS ingestion from both Pis was verified.
Recovery backup and guarded restore SQL:
`~/.local/state/argos/database-maintenance/remove-ljh-short-session-20261011T190948Z/`.
Screenshot: `../../docs/records/grafana-cloud/sessions-demo-only-20261012.png`.

Beekeeper had previously displayed five old sessions with an
`Updated 3 hours ago` status; refreshing showed the then-current three before
the short-session deletion. The KHS +10% backup, guarded update/restore SQL,
and verification are retained privately
at `~/.local/state/argos/database-maintenance/khs-demo-plus10-20261011T190319Z/`.

Since 2026-10-12 the totals, daily distance, average speed and ride table read
the PostGIS view `app.ride_paths` instead of repeating a haversine formula in
each panel; the figures are unchanged (KHS 6.63 km / 8.9 km/h, LJH 4.88 km /
9.9 km/h). Distance is the sum of the gaps between consecutive measured GPS fixes of a
ride, ignoring gaps over 10 seconds and jumps faster than 72 km/h. Average
moving speed counts only time moving at 1.8 km/h or more. Each ride uses one
GPS source. The paired phone takes priority with at least 11 usable fixes.
Otherwise the source with the most usable fixes wins. All four
queries were run with the read-only `grafana_reader` role on 2026-10-12.

The current view also excludes short pauses from both totals and splits the
route at each pause, outage over 10 seconds or jump over 72 km/h. For an
existing database, [update just the view](../postgres/README.en.md#updating-ride-statistics-on-an-existing-database).
The panels use the same columns and need no edits.

### Session GPS map and speed profile

Added to the existing cloud dashboard on 2026-10-12. The **세션** dropdown
lists finished rides whose start time is in the dashboard time range, including
the rider, KST start time, and a short session ID. It controls the
three new query panels; the original four panels still compare all rides in
the dashboard time range. An explanatory text panel makes this distinction
visible. The saved default selection is KHS's 19:00 ride. At the user's request,
the session dropdown, notice, GPS details and map tooltips omit synthetic/demo
classification. The underlying database provenance flags are preserved.

- **선택 세션 · GPS 경로**: OpenStreetMap with raw GPS points colored by
  coordinate-derived segment speed, a route line, and START/FINISH markers.
  The map fits the selected data automatically. It shows one session and one
  GPS source at a time, using the same phone preference as the ride totals.
- **선택 세션 · 경과 시간별 속도**: speed against minutes since the ride started.
  Using an XY chart keeps a 30-minute ride readable while the dashboard covers
  30 days. It includes stationary intervals; it is not an average-moving-speed
  chart. Invalid segments are null, and the chart uses points without joining
  gaps.
- **선택 세션 · GPS 정보**: rider, GPS source, usable point count, first/last GPS
  timestamps, gap/jump count and route-line status.

Only raw points with valid coordinates and acceptable fix/phone accuracy are
included. Points are ordered by measurement time and point ID. The selected
source prefers a paired phone with at least 11 usable points, otherwise the
source with the most points. Points are also restricted to the dashboard time
range; START/FINISH refer to the first/last visible point in that range.

The native route layer connects its entire point sequence. To avoid fabricating
a connection, its line is suppressed if any consecutive interval is nonpositive,
over 10 seconds, or faster than 72 km/h. The individual GPS points remain
visible, and the details panel explains that the line is hidden. Both initial
demo sessions have zero such intervals. The map depicts coordinates as stored;
it does not snap the displayed route to roads.

Verified both dropdown selections in Grafana: KHS has 1,776 points and a speed
profile around 8.8–13.0 km/h; LJH has 1,785 points around 8.5–11.2 km/h. Existing
totals remain KHS 5.37 km / 10.9 km/h and LJH 4.88 km / 9.9 km/h. All new SQL was
run with `grafana_reader`, including empty-session behavior. Read-only fixtures
verified that gaps, jumps, and duplicate timestamps suppress the route line.
No database rows or ingest services were changed for this dashboard addition.

The saved Grafana export is the source of the portable import JSON. Keep its
panel `pluginVersion` values: the XY chart's configuration is versioned. Map
fit uses `view.zoom=16` as well as `maxZoom=16`, because an omitted `zoom` is
defaulted to 1 by this Grafana version. Endpoint text requires `mode: field`.
Before/after exports and query results are retained privately at
`~/.local/state/argos/grafana-cloud/maps-20261012/`.

Screenshots: `../records/grafana-cloud/session-gps-khs-20261012.jpg`,
`../records/grafana-cloud/session-gps-ljh-20261012.jpg`, and
`../records/grafana-cloud/session-speed-ljh-20261012.jpg`.
Reference: [Grafana Geomap documentation](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/geomap/).

### KHS Madu station → Hosu-ro 550

On 2026-10-12 the user changed the requested destination from the lake-park
footbridge to **550 Hosu-ro**, the Judicial Research and Training Institute
([official address](https://jrti.scourt.go.kr/jrti_e/intro/intro_07/index.html)).
One additional finished KHS session was appended, without changing the existing
two sessions or their 3,561 GPS rows:

- Session `a42831a7-3043-4577-952c-a9b76a5030e8`, user 2 / `pi2304`.
- 2026-10-11 **20:00:00–20:15:09 KST**, 910 raw points at 1 Hz.
- **1.26 km**, average moving speed **5.0 km/h**; zero gap/jump intervals.
- Neutral route name in GPS details: `마두역 → 사법연수원 (호수로 550)`.

This is an explicitly synthetic fixture, not a measured trip. The deterministic
`argos-sensor-sim` GPS speed profile was resampled along the existing local OSRM
bicycle route, from Madu station exit 3 to the road beside the institute's main
building. Public endpoints came from OpenStreetMap (© OpenStreetMap contributors,
ODbL 1.0); the arrival point is about 44 m from the building's mapped center.
The route uses Jangbaek-ro, Norumok-ro and Hosu-ro. `details.synthetic` and
`details.is_demo` remain true. Unknown altitude and HDOP are NULL; the latter
also keeps generated points out of the running matcher's quality gate.
`received_at` records actual insertion time, while `point_time` is historical.
No services were restarted, no live GPS was changed, and no NATS test messages
were published.

Current counts are **KHS 2 / LJH 1**. KHS's original +10% ride remains
5.37 km / 10.9 km/h; including the slower added ride, KHS totals become
6.63 km / 8.9 km/h. LJH remains 4.88 km / 9.9 km/h.

All nine panel queries passed under the read-only `grafana_reader` role.
Full-record fingerprints confirmed both original sessions and all their GPS
were unchanged; both Pis continued delivering 60 raw points per minute.
The notice sentence, classification row, and map tooltip classification field
were removed entirely, rather than relabeling synthetic data as measured.
The cloud dashboard and portable JSON were both updated.

Private recovery files, generated points, route, guarded append SQL, and query
verification: `~/.local/state/argos/database-maintenance/add-khs-hosu550-20261012/`.
Dashboard before/after exports:
`~/.local/state/argos/grafana-cloud/hosu550-20261012/`.
Screenshots: `../records/grafana-cloud/session-hosu550-map-20261012.jpg` and
`../records/grafana-cloud/session-hosu550-info-20261012.jpg`.

## Validation

- PDC agent v0.0.66 authenticated; Grafana reported one connected agent.
- Cloud data source Save & test returned `Database Connection OK`.
- Both stat cards reported FLOWING; the arrival table returned both Pis; the
  time-series panel returned both series; the recent-batches table returned rows.
- At approximately 20:59 KST, both Pis had 900 points received in the last 15 minutes.
- PostgreSQL confirmed the connection role can SELECT GPS points and cannot
  INSERT, UPDATE, or DELETE them.
- Screenshot: `../records/grafana-cloud/dashboard.jpg`.

The user supplied the PDC token after creating it in Grafana; the UI showed
`No expiry`. The token is stored only in `.secrets/pdc.env` inside this Dropbox
project as requested (file mode 0600, directory mode 0700, ignored by Git).
The former copy outside Dropbox was moved, not retained.
