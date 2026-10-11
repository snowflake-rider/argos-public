# Bicycle routing and matching

## pi2304 direct streaming

The OSRM engine runs on the Mac. On pi2304, a native client worker in `argos-sensor-stream` takes current GPS readings from RAM, sends matching requests through the Mac OSRM tunnel, validates responses and publishes `gps.matched` events. It does not run `osrm-routed` or load the country graph. The separate SQLite follower is disabled there. Mac matched ingestion and pi0805 remain unchanged. UWB only updates local RAM status and is not sent to JetStream. See [direct streaming](../jetstream/README.md).


## Shared Mac deployment

As of 2026-10-11, production OSRM runs once on the Mac in the pinned ARM64
container. Both Pis retain a native C matcher client. pi0805 retains its source
SQLite database and durable matching state; pi2304 uses bounded RAM queues and
sends GPS history directly to Mac JetStream. The OSRM tunnel carries HTTP
matching/route requests and responses. The 2 GB pi2304 does not load the country graph.

```text
Pi matcher -> Pi 127.0.0.1:15000 -> SSH over Tailscale -> Mac 127.0.0.1:15000
                                                         -> OSRM container
Pi legacy routing callers -> Pi 127.0.0.1:5000 -----------^
```

The Mac keeps the verified South Korea bicycle graph under
`~/Dropbox/Argos/argos-osrm/data/releases/south-korea-09dde8629b9d5fd2/`.
Host deployment files are in the standalone `~/Dropbox/Argos/argos-osrm/` project:
`compose.yaml`, `install-tunnels.py`, and `activate-remote-matcher.sh`.
Run `make up`, `make status`, and `make verify-pis` from that project on the Mac.
Map builds, the saved Docker image, local configuration and tunnel logs are
also kept in the Dropbox project, outside Git.
Separate OSRM-only LaunchAgents reconnect each Pi tunnel; the existing NATS
and video tunnels are independent. The previous Mac-to-Pi OSRM forward is retired.

For the retained SQLite pipeline on pi0805 or rollback, install
`config/systemd/argos-gps-matcher-remote.service` under the existing
unit name `~/.config/systemd/user/argos-gps-matcher.service`. This is a replacement
unit, not a second matcher. It deliberately has no dependency on a local
`argos-osrm.service`. Its manifest is the exact served map manifest copied to
`~/.local/share/argos-gps/osrm/shared-mac/manifest.json`. When changing maps,
update that manifest and restart the matching client to reload provenance.
On pi2304, that client is part of `argos-gps-jetstream.service`; do not enable
the separate SQLite matcher alongside it.

Preserve existing source databases, outboxes and matcher state. pi2304 keeps its
historical source at `~/.local/state/argos-gps/gps.db`, with a symlink at
`src/gps.db`, for rollback; the direct stream does not write to it. pi0805 still
uses `src/gps.db`. Its SQLite matcher resolves the source path before binding
its state, so these locations must not be replaced or reset during migration.

Local `argos-osrm.service` is disabled on pi0805; its binary, graph, and prior
unit remain available for rollback. If the Mac sleeps or connectivity fails,
pi0805 continues recording GPS/UWB and retries matching from its durable
checkpoint. pi2304 continues GPS sampling and local UWB status updates, retrying
GPS/matched publication and matching from bounded RAM queues. A restart or power
loss loses unpublished pi2304 RAM contents; queue overflow is reported by
`argosctl`. Neither Pi can compute routes while the Mac is unreachable.

`argosctl logs osrm` reads the stream service on pi2304 and the optional local
OSRM service journal on the retained pi0805 deployment. Inspect the Mac container
and OSRM tunnel logs for the active shared backend. Pi `localhost:15000` is the
SSH tunnel endpoint, not a Pi OSRM server.

## Optional Pi-local runtime

The `argos-osrm.service` user-unit template serves a prepared South Korea
bicycle MLD graph using the existing native OSRM v26.10.0 ARM64 executable.
The service is separate from the sensor recorder/publisher and listens only
on `http://127.0.0.1:5000`.

```text
~/.local/share/argos-gps/osrm/bin/osrm-routed
~/.local/share/argos-gps/osrm/current/south-korea.osrm.*
~/.local/share/argos-gps/osrm/current/manifest.json
~/.config/systemd/user/argos-osrm.service
```

The map includes Ilsan/Goyang and the rest of South Korea. It uses
bicycle-accessible roads and paths, including pushing-bike sections, not only
dedicated cycleways. The build profile excludes rail/ferry travel. Access still
depends on OpenStreetMap tagging; routing is not a guarantee of road safety.

Map building and Mac service orchestration live outside this repository at
`~/Dropbox/Argos/argos-osrm/`. The historical optional Pi-local deployment tool
remains at `mac-server/osrm/deploy-korea.sh` in the original Argos workspace.
It preprocesses on the Mac, verifies
checksums and binary compatibility, tests a candidate on the Pi, and preserves
the previous deployment for rollback. Generated maps are not included in Git
or the slim sensor source package. The unit requires a separately installed
binary and prepared graph; copying the template alone is insufficient.

## Retained SQLite pipeline (pi0805 / rollback)

The following pipeline and SQLite state describe pi0805 and the retained rollback
path. The active pi2304 path is documented above and in [direct streaming](../jetstream/README.md).

```text
GPSD TPV -> argos-gps-live -> argos.rider1.gps.live (immediate JSON)
GPSD -> existing recorder -> src/gps.db -> existing .gps.batch (protobuf)
                                  |
                         argos-gps-matcher -> Mac OSRM /match
                                  |
                         matches.sqlite3 -> .gps.matched (JSON + PubAck)
                                  |                 |
                           matched_points     Mac matched consumer
                                                    |
                                          PostgreSQL matched_points
```

`argos-gps-matcher` independently follows the same committed SQLite rows used
by the history JetStream publisher. In the shared deployment it sends matching
windows to Mac OSRM while keeping its cursor and derived history on the Pi;
it does not wait for PostgreSQL ingestion. Recording commits each approximately
1 Hz sample immediately.
The history publisher and matcher poll committed rows every 100 ms while idle.
Matching starts with the available valid observations once there are at least
two; it does not wait for a full 24-point window. OSRM computation and transport
add their own latency, and invalid fixes cannot produce corrected geometry.
The live channel does not wait for these commits or OSRM. No measured fix is overwritten, and no inferred coordinate is
inserted into the source `fix` table or the original protobuf history channel.

The local matcher state is `~/.local/share/argos-gps-matcher/matches.sqlite3`.
First start tails the current source; restarts resume its durable checkpoint.
State is bound to source path/inode and rider. Do not replace/VACUUM the source
or delete matcher state while the service is running. Matching a window and
advancing its cursor are one SQLite transaction. Exact JSON bytes remain in the
outbox until a JetStream PubAck. Stable `event_id`/`Nats-Msg-Id` prevent duplicate
delivery within the broker's 20-minute deduplication window; downstream durable
consumers must also deduplicate by `event_id` for retries beyond that window.
The broker's `ARGOS_GPS_MATCHED` file stream retains up to seven days/256 MiB.
Matched events and normalized points remain in SQLite after acknowledgement;
they are persistent history, with no automatic pruning. At 1,000 unacknowledged
events, matching pauses without advancing past unread history. It resumes when
delivery recovers. OSRM failures similarly retain the source checkpoint.

### Matching policy

- Windows have 2–24 available valid observations with one-point overlap. With
  steady 1 Hz input and no processing backlog, each new point forms a window
  with the previous valid anchor. During catch-up, a window can contain more.
- Invalid/stale fixes are omitted; sessions are never joined.
- Between successive valid observations, timestamps must increase, gaps must
  be at most 120 seconds, and straight-line speed must be at most 15 m/s.
- OSRM receives timestamps, 15 m GPS standard-deviation radiuses, full GeoJSON,
  steps, `tidy=false` and `gaps=ignore`. The latter is bounded by our 120-second
  check; it does not permit arbitrary time gaps.
- Accept only one matching, all observations matched in order, confidence
  at least 0.5, snap distances at most 50 m, and per-leg speed at most 15 m/s.
- Every returned step must be `cycling` or `pushing bike`. The actual bicycle
  graph is established at extraction; `/bike` in the URL is not sufficient.
- Rejected windows publish a status such as `low_confidence`, `gap_too_long`,
  `split_match` or `implausible_speed`, with no inferred geometry.

Accepted schema-v2 JSON contains original observations and row IDs, full inferred
LineString geometry, per-gap geometry, confidence, the map manifest, and
`timed_points`. For each consecutive pair of observations at `t0` and `t1`,
the matcher joins that OSRM leg's step geometries and removes consecutive
duplicate coordinates. For its `N` coordinates, it assigns
`t[i] = t0 + round(i * (t1 - t0) / (N - 1))` in integer milliseconds.
This is equal time per coordinate interval, independent of segment distance.
It is applied after OSRM returns; only measured timestamps are sent to OSRM.

Identical endpoints shared by adjacent legs appear once in a window. Slightly
different OSRM endpoints at the same observation are both retained with the
same timestamp. A stationary leg retains its position at both observation times.
Rounding can also produce equal timestamps: `(event_id, point_index)` is the
identity and ordering key, never timestamp alone. Overlapping windows can each
retain their shared anchor; retries of an event cannot duplicate its points.

All derived positions have `inferred=true`; accepted point timestamps have
`timestamps_inferred=true` and `timestamp_method="uniform_index_v1"`. Original
observation timestamps are unchanged, and no altitude is assigned. Rejected
windows have no timed points and keep `timestamps_inferred=false`. Events use
the `bike-v2` ID suffix. Payloads exceeding the existing 512 KiB stream limit
produce `geometry_too_large` with no inferred points.

A gap is inferred after invalid source rows or a time
interval greater than 1.5 times the expected sampling interval (live history:
one second; this sparse synthetic fixture: 20 seconds).

This is map matching, not recovery of actual missing measurements. It cannot
prove which route the rider took. The legacy Python GPS API is not rewired;
clients must consume the new JSON subjects separately. The separate Mac consumer
under `mac-server/matched-ingest/` stores v2 events and points in PostgreSQL
`gps_ingest.matched_events` and `gps_ingest.matched_points`, exposed through
`app.matched_gps_points`. Existing raw GPS ingestion and its demo remain separate.

SQLite `matched_points` records each coordinate, inferred `ts_ms`, source row
pair, rider, session, point index and provenance flags in the same transaction
as its event and checkpoint. The Mac preserves those exact values and ACKs
only after PostgreSQL commits. No v1 timestamps are backfilled: v1 events do
not retain every observation pair's leg geometry.

## Enable live and matched channels (Pi-local OSRM alternative)

On the Mac, after existing broker setup, run the host-only
`mac-server/osrm/provision-gps-channels.mjs --apply` with Node. It creates the
bounded live/matched streams, adds only the two publish subjects to each rider,
backs up the private broker config and reloads it. It does not restart/purge
history consumers. Reapply it if legacy provisioning regenerates broker ACLs.

For the optional Pi-local deployment, after separately deploying the bicycle
graph/native OSRM binary and building the Pi package:

```sh
cp config/systemd/argos-gps-live.service config/systemd/argos-gps-matcher.service \
  "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now argos-gps-live argos-gps-matcher
```

The live device defaults to pi0805's `/dev/ttyAMA2`; set `GPSD_DEVICE` in the
private `jetstream.env` for another Pi. Both publishers share the existing
Tailscale-only loopback broker credentials, never credentials in arguments.
The matcher restarts with OSRM so map provenance is reloaded after a map switch.
OSRM may be unavailable temporarily without stopping GPS recording or live data.

To disable only these additions, stop/disable `argos-gps-live` and
`argos-gps-matcher`. Leave their state and history databases intact. No history
service or map deployment needs to be rolled back.

## Reproducible test ride

See [100-point Ilsan fixture](../jetstream/fixtures/README.md). The JSON is the
source of truth; generated SQLite DBs exercise the actual native pipeline.
The host's `mac-server/osrm/validation/ilsan-gps-comparison.html` embeds all
100 synthetic readings and actual Pi OSRM results, with complete/gapped views.
It contains no real recorded GPS data.

The canonical unit configures two serving threads and `MemoryMax=2G`. On the
current pi0805 kernel the memory cgroup controller is absent, so that limit is
not enforced. Deployment checks actual peak RSS and available memory instead.
The existing Seoul graph is retained outside the project for rollback.

## pi0805 verification: 2026-10-11

- Production release: `south-korea-09dde8629b9d5fd2`; active and enabled for boot.
- Geofabrik input: `south-korea-261009.osm.pbf` (South Korea, including Jeju).
- Prepared serving data: about 2.2 GiB; observed process peak RSS: about 1.91 GiB.
- Pi 5 has 8 GiB RAM; about 5.2 GiB remained available, with no swap in use.
- Nearby-edge checks passed for Ilsan, Goyang, Seoul, Daejeon, Busan and Jeju.
- Four local routes and a 17.84 km Goyang-to-Seoul route passed.
- Candidate and production each passed 61 requests, including 50 repeated
  matches of a 48-point synthetic Ilsan trace. Confidence was 0.9803.
- Production local HTTP p95 was 1.435 seconds across this match-heavy test;
  synthetic matches do not prove accuracy on independent measured GPS tracks.
- GPS recording and JetStream-to-PostgreSQL delivery continued during the switch.

Subsequent integration verification:

- Complete synthetic 100-point ride: five matched windows.
- Ten intentionally missing readings: two gaps accepted; the first window's
  confidence 0.447 was rejected. No confident path is asserted there.
- A 320-second dropout was rejected with `gap_too_long`.
- Native disposable-broker tests passed PubAck, restart, lost-ACK deduplication,
  missing stream, unavailable OSRM, read-only source and GPSD device filtering.
- Fake GPSD to live JetStream latency was 8.9 ms in the isolated test; this is
  not a guaranteed production latency or an outdoor GPS measurement.
- Both new production services are enabled. Actual indoor no-fix readings arrive
  on the live stream; the matcher waits for valid history observations.
- Existing Mac PostgreSQL GPS consumers had separately been paused for a demo;
  they were left paused. New live/matched subjects do not write that demo DB.

Initial Seoul rollback unit:
`~/.local/state/argos-osrm-rollback.EaVdvF/argos-osrm.service`.
Copy it over `~/.config/systemd/user/argos-osrm.service`, then run
`systemctl --user daemon-reload` and `systemctl --user restart argos-osrm`.
The original graph under `~/.local/share/argos-gps/osrm/maps/` is unchanged.
