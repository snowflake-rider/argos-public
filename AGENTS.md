# Argos OSRM

- This project owns the Mac OSRM container, bicycle map build, verification and
  OSRM-only SSH tunnels. Native Pi matchers belong to the separate argos-pi repo.
- Use `make status`, `make logs`, `make verify` and `make verify-pis` to inspect.
  Keep SSH on the existing Tailscale aliases with host-key checking enabled.
- Keep map files, build output, credentials, databases and deployment backups
  outside Git. Runtime maps live under `~/.local/share/argos-osrm/releases/`;
  the Compose environment is `~/.config/argos/osrm/compose.env`.
- Preserve the pinned OSRM image and map manifest together. Validate a new map
  before switching; both Pi matchers must receive its exact provenance manifest.
- A routing change must preserve sensor recording, source databases, matcher
  state, publisher outboxes and the independent NATS/video tunnels.
- Synthetic checks must remain labelled and isolated. API verification does not
  publish to production NATS. Diagnostics do not authorize radio/sensor changes.
- When interacting with Cloudflare, use `cf` unless a Wrangler config exists.
