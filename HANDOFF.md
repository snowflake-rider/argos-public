# Argos Pi handoff (2026-10-11 night)

Paste this into the new session, or tell it to read `~/argos-pi/HANDOFF.md` on pi0805.

## State

- Both Pis (`pi0805` rider 1, `pi2304` rider 2) track `main`; check `git log -1` for the deployed commit.
- Access and passwords are in `AGENTS.md` ("Device access"). pi2304 is `pi@100.64.10.2`.
- One service, `argos-jetstream.service` (binary `argos-sensor-stream`), sends
  everything to Mac JetStream with no SQLite on the Pi:
  - GPS: `argos.riderN.gps.batch` (stream `ARGOS_RIDERN_GPS`), no live or matched subject (both removed 2026-10-12; the Mac matches)
  - UWB, radar, LoRa: phone feed only since 2026-10-12, not JetStream
- The broker acknowledged all of these from both Pis. Whether the Mac consumers
  store them in PostgreSQL is NOT verified (Pi credentials cannot query the broker).
- Radar runs the C receiver (`src/radar_receiver.c`, inside the stream) on both Pis. pi2304's radar device
  reports `disconnected` (not investigated; probably powered off).
- `argos-watchdog.timer` runs every minute on both Pis (`watchdog/README.md`).
  Stop it before manual sensor work. USB power recovery exists only on pi0805 (Pi 5).
- Check health with `~/argos-pi/cli/build/argosctl status --json`. GPS is `no_fix` indoors.

## Open items

1. Done 2026-10-12: Mac PostgreSQL receives both riders' GPS (`app.gps_points`)
   and UWB/radar/LoRa events (`app.events`, no sequence gaps). Both Pis were
   indoors (`no_fix`), so stored coordinates and matched points from a real fix
   are still unverified.
2. Done 2026-10-12: SQLite code removed from the repository (`gps-recorder`,
   forwarder, matcher, `uwb_recorder.c`, the SQLite mode and `--outbox` option of
   `argosctl`, their tests, unit templates and docs). Last commit with that
   code: `ae756f6`. Not touched: the installed, disabled units and old binaries
   on the Pis (see Rollback), and the standalone `argos-gps-live` publisher.
3. Delete old data only with the owner's go-ahead: pi0805 `src/gps.db`,
   `~/.local/share/argos-jetstream/outbox.sqlite3`, `~/.local/share/argos-gps-matcher/`.
   The disabled `gps-sensor-gpsd`, `argos-gps-live` and `argos-gps-matcher` units
   and their binaries under `build/` can go at the same time.
4. Left on purpose, owner said "leave for now": `gps-logger/data` (old GPS
   recordings), `video-relay/` and the `mediamtx` service.
5. pi2304 has no USB power recovery (Pi 4 needs `uhubctl`).
6. `iphone-stream-ai/private.json` was deleted from the tree but its token is still in git history.
7. pi0805 reported `telemetry_dropped: 44` in `argosctl status` on 2026-10-12
   (pi2304: 0); cause not investigated. Telemetry publishing and this counter
   were removed the same day.
8. Mac workspace: `mac-server/nats/install-pi.py` and
   `mac-server/osrm/activate-remote-matcher.sh` still deploy the removed
   forwarder/matcher, and the Mac's own `argos-pi` checkout is behind `main`
   with uncommitted changes.

## Rollback

- pi0805 old publisher unit and enable states: `~/.local/state/argos-backup/pre-direct-20261011/`.
  The recorder, live and matcher units are still installed, only disabled.
  Their binaries remain under `build/` until cleaned; rebuilding them needs commit `ae756f6`.
- pi2304 pre-sync backup: `~/.local/state/argos-backup/pre-sync-20261011/`.

## Known quirks

- pi0805 has no RTC; timestamps right after boot are wrong until time sync.
- The pi0805 UWB module froze once after a reboot and needed a USB power cycle
  (`sudo /usr/local/sbin/argos-usb-power-cycle`, drops USB Wi-Fi for ~20 s).
