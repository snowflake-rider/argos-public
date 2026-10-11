# Argos Pi handoff (2026-10-11 night)

Paste this into the new session, or tell it to read `~/argos-pi/HANDOFF.md` on pi0805.

## State

- Both Pis (`pi0805` rider 1, `pi2304` rider 2) are on `main` at `b32de57`, clean trees.
- Access and passwords are in `AGENTS.md` ("Device access"). pi2304 is `pi@100.64.10.2`.
- One service, `argos-gps-jetstream.service` (binary `argos-sensor-stream`), sends
  everything to Mac JetStream with no SQLite on the Pi:
  - GPS: `argos.riderN.gps.batch` (stream `ARGOS_RIDERN_GPS`), `.gps.live`, `.gps.matched`
  - UWB, radar, LoRa: `argos.riderN.telemetry.uwb|radar|lora` (stream `ARGOS_EVENTS`)
- The broker acknowledged all of these from both Pis. Whether the Mac consumers
  store them in PostgreSQL is NOT verified (Pi credentials cannot query the broker).
- Radar runs the C receiver (`rear-radar-c`) on both Pis. pi2304's radar device
  reports `disconnected` (not investigated; probably powered off).
- `argos-watchdog.timer` runs every minute on both Pis (`watchdog/README.md`).
  Stop it before manual sensor work. USB power recovery exists only on pi0805 (Pi 5).
- Check health with `~/argos-pi/cli/build/argosctl status --json`. GPS is `no_fix` indoors.

## Open items

1. Mac side: confirm rider 1 GPS on the new subject and the UWB/radar/LoRa events
   reach PostgreSQL. This needs a session on the Mac (`mac-server/` in the parent workspace).
2. Remove the remaining SQLite code once item 1 is confirmed: `gps-recorder`,
   `jetstream` forwarder and matcher, `src/src/uwb_recorder.c`, the SQLite mode in
   `cli/src/inspect.c`, their tests, unit templates and docs.
3. Delete old data only with the owner's go-ahead: pi0805 `src/gps.db`,
   `~/.local/share/argos-jetstream/outbox.sqlite3`, `~/.local/share/argos-gps-matcher/`.
4. Left on purpose, owner said "leave for now": `gps-logger/data` (old GPS
   recordings), `video-relay/` and the `mediamtx` service.
5. pi2304 has no USB power recovery (Pi 4 needs `uhubctl`).
6. `iphone-stream-ai/private.json` was deleted from the tree but its token is still in git history.

## Rollback

- pi0805 old publisher unit and enable states: `~/.local/state/argos-backup/pre-direct-20261011/`.
  The recorder, live and matcher units are still installed, only disabled.
- pi2304 pre-sync backup: `~/.local/state/argos-backup/pre-sync-20261011/`.

## Known quirks

- pi0805 has no RTC; timestamps right after boot are wrong until time sync.
- The pi0805 UWB module froze once after a reboot and needed a USB power cycle
  (`sudo /usr/local/sbin/argos-usb-power-cycle`, drops USB Wi-Fi for ~20 s).
