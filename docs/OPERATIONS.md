# Operations

## Service ownership

- Canonical project: `~/Dropbox/Argos/argos-osrm`.
- Compose project/container: `argos-osrm` / `argos-osrm-osrm-1`.
- Environment: `.env` in this project.
- Map release: `data/releases/south-korea-09dde8629b9d5fd2/` in this project.
- Mac HTTP: `127.0.0.1:15000`; container HTTP: port 5000.
- Mac LaunchAgents: `com.argos.osrm-pi0805-tunnel` and
  `com.argos.osrm-pi2304-tunnel`, stored in `runtime/launchagents/` and symlinked
  from `~/Library/LaunchAgents/`.
- Tunnel diagnostics: macOS system logging (`ssh -y`); `make snapshot-logs`
  saves recent messages and service status under `runtime/logs/` here.
- Image archive and SHA-256 checksum: `artifacts/images/` in this project.
- Build source/intermediates: `data/build/` in this project.
- Pi matcher: `argos-gps-matcher.service`, using `--osrm-port 15000` and
  `~/.local/share/argos-gps/osrm/shared-mac/manifest.json`.

The SSH forwards bind only each Pi's loopback ports 15000 and 5000, forwarding
to Mac loopback 15000. The host names are pinned to the verified Tailscale names
in `install-tunnels.py`. Existing SSH aliases provide the username and key.
The tunnel installer does not manage NATS or video agents.

The source for the installed Pi matcher unit is
`argos-pi/config/systemd/argos-gps-matcher-remote.service`. It replaces the prior
unit under the same service name and has no local OSRM dependency. The native
matcher remains maintained and packaged in argos-pi.

## Updating a map

1. Build into a new directory with `bash build-korea.sh "$PWD/data/build/NEW-RELEASE"`.
   The build source, image and profile are pinned; update these together when
   intentionally changing the source or OSRM version.
2. Verify `runtime/SHA256SUMS` and the manifest, and copy the runtime into a new
   release directory under `data/releases/`. Keep the previous release available.
3. Run a separate candidate container on an unused loopback port and check it
   with `node verify.mjs local PORT`. Check the pinned image compatibility.
4. Pause the Pi matcher services while switching provenance. Point the Compose
   `.env` to the new release, run `make up`, and copy that release's exact
   manifest to each Pi's `shared-mac/manifest.json`.
5. Restart the two matcher services and run `make verify` and `make verify-pis`.
   Preserve all source databases, matcher state and publisher outboxes.

The one-time `activate-remote-matcher.sh` migration helper runs on a Pi via SSH.
It requires a stage directory containing a native sqlite3 helper, the served
manifest and the remote matcher unit from argos-pi. It creates per-Pi backups;
it is not required for ordinary Mac startup or this folder relocation.

## Migration and rollback record, 2026-10-11

The Pi-to-Mac migration was completed under tag
`shared-mac-20261011T173126`. Both Pis passed routing and native C matcher replay
against the Mac. Each replay used an isolated, marked synthetic 100-row fixture
with `--offline`: three matched windows, one low-confidence rejection and 250
inferred points. No synthetic data was published to production NATS.

Each Pi retains its prior service files and matching-state snapshot at
`~/.local/share/argos-backups/osrm-to-mac/shared-mac-20261011T173126/`.
The full original migration evidence, including the former Mac-to-Pi forward,
remains at
`~/Dropbox/Iot-Project-Prototype/Argos/mac-server/osrm/validation/shared-mac-20261011T173126/`.
That directory is historical evidence; current Mac deployment files live here.
Source/publisher database identities were preserved during migration. GPS had
no fix on both Pis, and pi2304 UWB was already stale before the OSRM switch.

To return to Pi-local OSRM, unload the two Mac OSRM LaunchAgents first, freeing
the Pi ports. On pi0805, restore the saved matcher unit, reload systemd, and
enable/start the retained local OSRM and matcher services. On pi2304, disable
the added matcher and preserve its state for a later retry. Stop the Mac
container before restoring the old `com.argos.osrm-tunnel` agent, which also
binds Mac port 15000. No database restore is needed for a service rollback.

To undo only the folder relocation, the previous Compose file is retained in
the local relocation backup under `runtime/backups/`. It uses
the same project, image, map and endpoint. Pi units and tunnels are independent
of the Mac project directory.

## Dropbox relocation

The active map, original build directory, local configuration and state were
moved into this project on 2026-10-11. The old Mac paths now contain symlinks,
so they do not retain separate external copies. The Compose bind mount points
directly to the map here. LaunchAgent files are also here; macOS loads them
through symlinks in its required system directory. macOS blocks background
log-file writes to CloudStorage, so SSH uses system logging; `make snapshot-logs`
saves diagnostics into the project without changing macOS privacy permissions.

`make backup-image` exports the exact pinned image and verifies the archive.
`make restore-image` checks SHA-256 before loading it. Restore requires Docker;
Pi connectivity also requires the existing SSH identity, known hosts and
Tailscale access on the destination Mac. Those account credentials are not
copied into this project. Historical migration evidence elsewhere under
`~/Dropbox/Iot-Project-Prototype/Argos/` is already in Dropbox.

Dropbox synchronization is independent of service health. The migration checks
local files and live routing; it does not claim that cloud sync has completed.
