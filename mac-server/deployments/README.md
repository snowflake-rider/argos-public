# Deployment records (historical)

These folders are evidence from the 2026-10-11 deployments: before/after status,
logs, hashes, recovery archives and the scripts that were run then. They are
kept as a record only.

**Do not rerun the scripts here.** They target a system that no longer exists:

- The Pi SQLite recorder, forwarder and matcher were removed on 2026-10-12; the
  Pis now run one process, `argos-sensor-stream`, built from `argos-pi` `main`.
- UWB, radar and LoRa are no longer sent to the Mac. The broker accepts only
  `argos.riderN.gps.batch` from a Pi, and `ARGOS_EVENTS` holds only video clip
  events, so `extend-events-stream.py`, `verify-all-uwb.py` and the
  `verify-mac-db.py` checks no longer apply.
- `argos-lora.service` and `argos-rear-radar.service` are retired; both run
  inside the sensor stream.
- The iOS Telemetry screen reads the Pi's UDP feed. `GET /v1/telemetry` and
  `GET /v1/lora` were removed from `gps-api` and both Pis on 2026-10-12.

For the current system see [AGENTS.md](../../AGENTS.md), [RASPI.md](../../RASPI.md)
and `argos-pi/docs/`. To deploy a Pi today: pull `main` on the Pi, run
`make -C src`, and restart `argos-jetstream.service`.
