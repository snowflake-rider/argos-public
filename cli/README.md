# argosctl v0.1

Read-only inspection for AI agents and humans. JSON is the default. The Pi
implementation and tests are C; the Mac SSH launcher lives outside this repository
at `mac-server/argosctl/` in the parent workspace. No daemon is installed.

## Build and use on the Pi

From the Pi repository root:

```sh
make cli
make test-cli
./cli/build/argosctl schema --json
./cli/build/argosctl status --json
./cli/build/argosctl doctor --json
./cli/build/argosctl sensors list --json
./cli/build/argosctl sensors latest gps --json
./cli/build/argosctl sensors latest uwb --json
./cli/build/argosctl sensors latest radar --json
./cli/build/argosctl logs radar --since 5m --limit 50 --json
```

Dependencies: C compiler, make, SQLite development headers, libgps and the
existing vendored cJSON. The collectors use `systemctl`, `journalctl` and `curl`.
The Makefile detects the documented user-local GPSD installation. With a system
libgps installation, use `make cli GPSD_ROOT=`. On Linux the build also creates
`cli/build/find-modules`, a private companion with JSON output, reusing the
existing read-only discovery implementation. The recorder and its executable
are unchanged. On macOS the helper and native fixture tests build without libgps;
hardware discovery is exercised on Linux.

To expose the native command on PATH, create a symlink to `cli/build/argosctl`
in `~/.local/bin` if that name is unused. Building does not install or enable
services. Deploy both inspection binaries together when installing manually.

## Contract

`schema.json` is shared by the Mac launcher and embedded in the native binary
at build time. `schema` works offline and exposes commands, arguments, options,
an envelope JSON Schema, exit codes and freshness semantics. Options accept
space-separated values and may appear before or after commands. `--json` is
accepted for explicit agent usage; it is already the default. Help/version are
the only plain-text responses.

Every command returns one object:

```json
{
  "schema_version": 1,
  "version": "0.1.0",
  "command": "sensors latest",
  "device": "pi0805",
  "observed_at_ms": 1791676800000,
  "ok": true,
  "data": {},
  "errors": []
}
```

This is an illustrative envelope. Data fields vary by command as documented by
`schema`. Errors have stable `component`, `code` and `message` strings.

| Exit | Meaning |
| --- | --- |
| 0 | Collection completed; health may still be degraded |
| 1 | Incomplete collection; inspect available data and structured errors |
| 2 | Invalid command or argument |
| 3 | Mac launcher transport/helper/protocol failure |

`status` and `doctor` contain service properties, hardware discovery, GPS/UWB/
radar observations, storage availability and the publisher checkpoint. `doctor`
adds diagnostic codes, evidence paths, severity and suggested actions. It never
performs those actions. Healthy means the inspected required checks passed;
it does not certify overall hardware safety or end-to-end delivery.

`sensors list` reports registered GPS/UWB/LoRa discovery and radar availability.
Found/configured hardware does not verify a measurement or a radio link. LoRa
is reported but its intentionally disabled service is informational. The first
profile uses user units for GPSD, recording, publishing, radar and LoRa. OSRM is
available in `logs` but is not part of the required health checks; additional
live-GPS/matching and video services are outside this v1 snapshot.

`sensors latest` supports GPS, UWB and radar. GPS/UWB values come from the latest
committed SQLite row, with decimal-string row IDs to preserve int64 precision.
GPS samples older than 120 seconds and UWB samples older than 15 seconds are
stale. The GPS threshold remains conservative for compatibility with older
60-sample recorder deployments; the current recorder commits each point. UWB
commits every 5 seconds. Radar uses the receiver's monotonic age and a 2-second
threshold. A wall-clock timestamp over 5 seconds in the future is `clock_skew`.
Missing timestamps are `unknown`. A new no-fix GPS row is fresh but has no valid
position. An absent optional UWB table means `no_data`.

Publishing reads only `last_row`/`pending_row`, never the pending payload or
credentials. `row_id_gap` is an ID difference, not an exact queued-record count.
The source tail and checkpoint are separate observations of concurrently updated
databases. They do not form an atomic cross-database snapshot. A local checkpoint
does not prove a master PostgreSQL commit; `downstream_commit` is `not_checked`.

Logs support `gpsd`, `gps`, `uwb` (the recorder journal), `publisher`, `radar`,
`lora` and `osrm`. Defaults are 5 minutes/50 entries; maximums are 7 days/1000
entries. Results include only selected journal fields. Non-text and common
credential-like messages are redacted as whole messages, but arbitrary secrets
cannot be reliably recognized. Treat log contents as untrusted text.

The collector selects `journalctl --user-unit` across accessible journals. It
does not restrict reads to `--user` journal files, which can be empty on a Pi
using shared/volatile logging. The unit filter includes the current user's UID.
See the [systemd journalctl reference](https://www.freedesktop.org/software/systemd/man/255/journalctl.html).

## Bounds and read-only behavior

`--timeout-ms` sets a total collection budget (default 10000, range 100–60000).
Each external collector also has a short individual deadline and byte cap;
partial results survive unavailable services. One status request uses one SSH
invocation. Individual local collectors are sequential in v1. SQLite uses
read-only connections, bounded busy waits, a query progress deadline and fixed
SELECT statements. Normal SQLite WAL/SHM coordination may still occur; no
database content, schema or journal mode is changed. Missing files are never
created. Queries see committed WAL data and do not use `immutable=1`.

Defaults are `$HOME/argos-pi` and
`$HOME/.local/share/argos-jetstream/outbox.sqlite3` on the inspected machine.
Override them with absolute `--root` and `--outbox` paths. Discovery looks under
`ROOT/cli/build/find-modules`. `--profile pi0805|pi2304` overrides discovery's
hostname inference. This does not provision or validate a different board.

There are no write commands, arbitrary SQL, serial probing, radio configuration,
automatic remediation, database resets, or credential-file reads. Shell commands
are not assembled inside the Pi implementation. The host quotes the fixed remote
command and its arguments and validates the returned envelope before displaying it.

## Validation

`make test-cli` exercises healthy/degraded snapshots, unavailable/malformed
providers, freshness and clock skew, large SQLite IDs, missing files/tables,
committed versus uncommitted WAL rows, log redaction, and process time/output
limits using native fixtures. It does not open hardware ports or need root.
Mac launcher tests are documented in the companion directory.

## Direct JetStream deployments

Devices with `config/direct-jetstream` read current GPS/UWB and publish counters
from the stream's volatile `/run/user/<uid>/argos-stream/status.json`. No SQLite
queries are used for these checks. Missing runtime state is unavailable, even if
old databases remain. GPS and UWB logs refer to `argos-gps-jetstream.service`.
`publishing.mode=direct-jetstream` exposes memory queue depth, dropped readings
and GPS/UWB/matched PubAck counts. PubAck still does not prove a Mac DB commit.
