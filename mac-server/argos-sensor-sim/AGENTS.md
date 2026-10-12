# Sensor simulator CLI

- This is host-side simulation code. Keep one deterministic model behind all
  CLI and HTTP adapters; the future app should invoke these CLI contracts.
- Start with `argos-sensor-sim schema`, `sensors`, `scenarios`, or `sample`.
  Use `run --fast --duration 10 --epoch-ms 1800000000000 --run-id test` for
  repeatable fixtures; use current timestamps and real-time mode for freshness.
- Preserve `synthetic: true`, vision `source_kind: validation`, null missing
  measurements, units and individual sensor cadences. Never label stale radar
  SAFE or turn scalar UWB range into a bearing.
- Runtime stdout is JSON/NDJSON; errors go to stderr as JSON. Do not add banners
  to streams. Help may be text. Keep `schema.json` and README aligned with code.
- There is no NATS publisher (the `publish` command was removed on 2026-10-12;
  nothing subscribed to it). Readings keep a `sim.*` subject label; keep that
  prefix. Do not add a broker client, use production NATS credentials or write
  live GPS databases. To test the Mac pipeline use `mac-server/sim-stack`.
  The simulator must not touch serial ports or reconfigure devices.
- Run `make test`. Preserve the production-protocol comparison tests when
  changing radar fields.
- The separate `argos-ios/tools/argos-sim` prototype may be
  edited concurrently. Do not move or overwrite it while building this CLI.
