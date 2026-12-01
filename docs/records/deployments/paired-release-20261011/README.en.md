# Common Argos sensor release — 2026-10-11

[한국어](README.md) · **English**

Release **`paired-20261011-0358ef7fe459`** uses one frozen package of 136 source
files and 11 native ARM64 executables for both pi0805 and pi2304. The release ID
is derived from the complete SHA-256 source manifest; the Pis' older Git HEADs
are not used as evidence of installed software.

The deployment preserves each Pi's live systemd units, hardware configuration,
credentials, and existing data. pi0805 retains its SQLite recorder/publisher
flow and Python radar receiver. pi2304 retains its direct GPS-to-JetStream
flow, RAM publish queue, local-only UWB state, and C radar receiver. The common
package includes the existing C radar component on both Pis without selecting
it on pi0805. GPSD and third-party runtime dependencies are unchanged.

## Build and validation

All production binaries were built once from the frozen source in an isolated
directory on pi0805, using GCC 14.2.0 and the existing GPSD and static NATS
dependencies. Those exact executable bytes were staged on pi2304. Shared-library
resolution passed on both Pis. The same 15 native fixture executables passed
on both, covering discovery, GPS, UWB, database/protobuf behavior, JetStream
queue/checkpoints, matching, live GPS, direct-stream RAM bounds, CLI diagnostics,
LoRa protocol, and radar parsing. The source-package allowlist test also passed.

The optional live isolated-broker branch of `test-forwarder` was skipped
because `NATS_TEST_URL` was unset. This release test did not publish synthetic
readings to production or reopen live sensor ports. Runtime activation and
subsequent live delivery checks are a separate step.

- `release.json`: release identity, source/binary archive hashes, architecture,
  compiler, and dependency hashes.
- `source.sha256` / `source.tar.gz`: exact common source manifest and package.
- `binaries.sha256` / `binaries-and-tests.tar.gz`: exact production binary
  hashes and the production/fixture executables.
- `build-and-native-tests.log`, `pi2304-native-tests.log`, `package-test.log`:
  validation results. Test diagnostics include intentionally rejected fixture
  data; they are not production errors.
- `pi0805-library-resolution.txt`, `pi2304-library-resolution.txt`: runtime
  dependency resolution.
- `*-before-install.json`, `*-after-install.json`: sanitized health/queue state,
  process and disk hashes, and proof that live sensor unit files were unchanged.

## Installation and activation boundary

`release.py install` backs up every replaced source file and binary, including
copies of the currently running native executable inodes. It then replaces
allowlisted source files and native binaries atomically, verifies both complete
manifests, and writes `/home/pi/argos-pi/ARGOS_RELEASE.json`. It never changes
`~/.config`, databases, outboxes, service enablement, or running processes.
Packaged configuration templates are source files; installed device settings
remain separate and unchanged.

The `running_matches_installed` fields in the after-install reports identify
processes that still need activation. The parent task owns these minimal
service restarts and the live checks afterwards. Until activation is verified,
the common release is installed on disk but older processes may still be
running. pi2304's volatile publish queue must be checked immediately before
restarting its direct-stream service.

Read-only verification from the workspace root:

```sh
python3 mac-server/deployments/paired-release-20261011/release.py verify
```

Do not rerun installation merely to verify. The helper refuses to overwrite an
existing recovery archive or silently reinstall this release.

## Recovery

Each Pi retains recovery files under:

`~/.local/state/argos-releases/paired-20261011-0358ef7fe459/backup/`

The same backups are copied into this directory as `pi0805-recovery.tar.gz`
and `pi2304-recovery.tar.gz`. `replaced-source-and-binaries.tar.gz` contains
only the files that were overwritten; `running/` also preserves native
executables that were still active, including any deleted old inode. No live
credential/configuration files or sensor databases are included.

Any rollback must be deliberate and coordinated with the owning services.
Restore only the required source/binary paths from that host's backup, keep
its existing service configuration, and verify ingestion afterwards. Data and
outboxes were not changed by this installation and must not be replaced by
an unrelated historical snapshot.

## Preserved failed snapshots

`failed-snapshots/` retains two packages that were never installed. The first
exposed the obsolete discovery fixture expecting no LoRa on pi2304. The second
caught a declaration error in the fixture edit. The final fixture verifies a
missing UART followed by a configured `ttyS0` at 115200 baud, and passed on both
Pis. Neither failed build changed a live service.
