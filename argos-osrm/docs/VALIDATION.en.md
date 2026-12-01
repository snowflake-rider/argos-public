# Standalone Mac deployment — 2026-10-11

[한국어](VALIDATION.md) · **English**

The running container was recreated from `~/Dropbox/Argos/argos-osrm/compose.yaml`
using the existing Compose project, exact image, verified map release and port.
Docker reports healthy, and its Compose labels point to this standalone project.

- Mac, pi0805 and pi2304 each passed 12 API checks: six coverage locations,
  five bicycle routes and one 48-point synthetic match (confidence 0.9803).
- The tiny profile map passed all six rules: cycleways, residential roads and
  dismount footways allowed; prohibited motorways, railways and ferries excluded.
- Both native Pi matchers remained active and enabled with zero restarts.
  Their process IDs remained 62283 (pi0805) and 5092 (pi2304).
- pi0805 local OSRM remained inactive and disabled. The graph remains on the Mac.
- Checks did not alter source databases, matching state, sensor configuration,
  NATS subjects or unrelated tunnels. Synthetic API requests were not published.

Generated reports are retained locally in `validation/` and excluded from Git.
The previous Compose configuration and container metadata are saved under
`~/.local/state/argos-osrm/backups/standalone-20261011T084413Z/`.

## All project assets in Dropbox

The active map, original build directory, local configuration and state were
moved into this project. Existing Mac locations now symlink here. Both serving
and cached-build runtime checksums passed. Docker's actual bind mount points to
`data/releases/`; its environment file is this project's `.env`.

The pinned image was exported to `artifacts/images/`, SHA-256 checked, and loaded
back into Docker successfully with the exact expected image ID. After moving
the map and reinstalling the tunnel agents, all 12 API checks passed again on
the Mac and on each Pi. Both legacy Pi port-5000 endpoints also returned `Ok`.
Pi matchers stayed active with zero restarts.

macOS rejected direct background log-file writes to CloudStorage. The final
LaunchAgents use SSH system logging and run successfully; `make snapshot-logs`
saves diagnostics in `runtime/logs/`. No privacy permissions were changed.
The project occupies approximately 9.3 GiB, including generated assets excluded
from Git. Cloud sync completion is not part of these local checks.
