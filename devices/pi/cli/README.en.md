# argosctl v0.1

[한국어](README.md) · **English**

Read-only inspection for AI agents and humans. JSON is the default. The Pi
implementation and tests are C; the Mac SSH launcher lives outside this repository
at `tools/argosctl/` in the parent workspace. No daemon is installed.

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

Dependencies: C compiler, make, libgps and the
existing vendored cJSON. The collectors use `systemctl`, `journalctl` and `curl`.
The Makefile detects the documented user-local GPSD installation. With a system
libgps installation, use `make cli GPSD_ROOT=`. On Linux the build also creates
`cli/build/find-modules`, a private companion with JSON output, reusing the
existing read-only discovery implementation. On macOS the helper and native fixture tests build without libgps;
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
radar observations, storage availability and the stream's publish counters. `doctor`
adds diagnostic codes, evidence paths, severity and suggested actions. It never
performs those actions. Healthy means the inspected required checks passed;
it does not certify overall hardware safety or end-to-end delivery.

`sensors list` reports registered GPS/UWB/LoRa discovery and radar availability.
Found/configured hardware does not verify a measurement or a radio link. The
profile uses two user units: GPSD and the sensor stream, which also runs LoRa
and the radar. A radar without a configured address is `disabled`
(`RADAR_DISABLED`, informational). Map matching runs on the Mac and is not part
of the health checks or the log components; video services are outside this v1
snapshot.

`sensors latest` supports GPS, UWB, radar and LoRa. All values come from the
stream's volatile `/run/user/<uid>/argos-stream/status.json`; nothing is read
from disk. GPS samples older than 5 seconds and UWB samples older than 15 seconds
are stale. Radar uses the receiver's monotonic age plus the snapshot's age and a
2-second threshold. A wall-clock timestamp over 5 seconds in the future is `clock_skew`.
Missing timestamps are `unknown`. GPS freshness measures the stream heartbeat.
A valid position reports `fix`. An indoor receiver reporting without a position
reports `no_fix`. An explicit `fix_valid=false` and `receiver_reporting=false`
reports `receiver_silent` and raises `GPS_RECEIVER_SILENT` in `doctor`, even
when the heartbeat is fresh. Older numeric fix flags (1 or 0) still work.
A missing receiver flag preserves the previous `fix` or `no_fix` result.
The GPS and UWB `sample` is the stream's own reading, passed through unchanged; its
fields are listed in [docs/STREAM.md](../docs/STREAM.en.md#phone-feed-udp). A sensor absent from the snapshot is `no_data`; a missing snapshot is
`unavailable`.

Publishing (`publishing.mode=direct-jetstream`) exposes memory queue depth,
dropped readings and GPS PubAck counts from the same
snapshot, never payloads or credentials. A PubAck
does not prove a master PostgreSQL commit; `downstream_commit` is `not_checked`.

Logs support `gpsd`, `gps`, `uwb`, `publisher`, `radar` and `lora`. `gpsd` reads
the journal of `argos-gpsd.service`; the other five all read the journal of
`argos-jetstream.service` (`gps` and `publisher` are two names for that unit). Defaults are 5 minutes/50 entries; maximums are 7 days/1000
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
invocation. Individual local collectors are sequential in v1. Missing files
are never created.

The default project path is `$HOME/argos-pi` on the inspected machine.
Override it with an absolute `--root` path. Discovery looks under
`ROOT/cli/build/find-modules`. `--profile pi0805|pi2304|pi2305` overrides discovery's
hostname inference. This does not provision or validate a different board.
`pi2305` is the Pi 5 replacement for Rider 2: it expects that rider's UWB
adapter (`5CDB259220`) and LoRa on `/dev/ttyAMA0`. The retained `pi2304` profile
uses the Pi 4's `/dev/ttyS0`. Neither profile probes the radio or starts sensors.

There are no write commands, serial probing, radio configuration,
automatic remediation, or credential-file reads. Shell commands
are not assembled inside the Pi implementation. The host quotes the fixed remote
command and its arguments and validates the returned envelope before displaying it.

## Validation

`make test-cli` exercises healthy/degraded snapshots, unavailable/malformed
providers, freshness and clock skew, stale and missing stream snapshots,
log redaction, and process time/output
limits using native fixtures. It does not open hardware ports or need root.
Mac launcher tests are documented in the companion directory.
