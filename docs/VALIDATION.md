# Standalone Mac deployment — 2026-10-11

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
