# Argos OSRM

- This project owns the Mac OSRM container, bicycle map build and verification.
  Only Mac programs use the engine: the argos-ingest map matcher and the central
  API. The Pis have no OSRM tunnel and do not match.
- Use `make status`, `make logs` and `make verify` to inspect.
- Keep all OSRM project assets in this Dropbox folder, including maps under
  `data/releases/`, builds under `data/build/`, the saved image under
  `artifacts/images/`, and configuration/logs/backups under `.env` and `runtime/`.
  Generated data, local configuration, logs and backups stay excluded from Git.
  Mac installation paths may symlink here. Never copy unrelated credentials.
- Preserve the pinned OSRM image and map manifest together. Validate a new map
  before switching; both Pi matchers must receive its exact provenance manifest.
- A routing change must preserve sensor recording, source databases, matcher
  state, publisher outboxes and the independent NATS/video tunnels.
- Synthetic checks must remain labelled and isolated. API verification does not
  publish to production NATS. Diagnostics do not authorize radio/sensor changes.
- Use Tailscale for private networking and the existing Pi SSH aliases.
