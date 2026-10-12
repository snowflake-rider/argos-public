# Sensor simulator CLI

- This is host-side simulation code. Keep one deterministic model behind all
  CLI, HTTP and NATS adapters; the future app should invoke these CLI contracts.
- Start with `argos-sensor-sim schema`, `sensors`, `scenarios`, or `sample`.
  Use `run --fast --duration 10 --epoch-ms 1800000000000 --run-id test` for
  repeatable fixtures; use current timestamps and real-time mode for freshness.
- Preserve `synthetic: true`, vision `source_kind: validation`, null missing
  measurements, units and individual sensor cadences. Never label stale radar
  SAFE or turn scalar UWB range into a bearing.
- Runtime stdout is JSON/NDJSON; errors go to stderr as JSON. Do not add banners
  to streams. Help may be text. Keep `schema.json` and README aligned with code.
- Publish only under simulator `sim.*` subjects to an explicitly selected test
  broker. Do not reuse production NATS credentials or write live GPS databases.
  The simulator must not touch serial ports or reconfigure devices.
- Run `make test`. For NATS changes also run opt-in tests using
  `ARGOS_SIM_TEST_NATS_URL` against a disposable broker and `.venv/bin/python`.
  Preserve the production-protocol comparison tests when changing radar fields.
- The separate `argos-ios/tools/argos-sim` prototype may be
  edited concurrently. Do not move or overwrite it while building this CLI.
