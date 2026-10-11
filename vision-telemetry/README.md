# Pi vision count receiver

This directory owns the existing receiver for Jetson Nano object counts.
Nano's detector, launcher, fixture checks, and hardware evidence now live in
[argos-nano](https://github.com/snowflake-rider/argos-nano). The Mac video sender
remains in `mac-server/vision-replay/` in the shared Argos workspace.

```text
Nano YOLO → nanopb HTTP POST over Tailscale → Pi nanopb decoder → SQLite / latest JSON
```

Only counts and metadata arrive here. Video frames are not stored or forwarded
by this receiver. This component remains outside the sensor-only release package.

## Operation

Deployment: `/home/pi/argos-pi/vision-telemetry`.

```sh
systemctl --user status argos-vision-receiver
systemctl --user restart argos-vision-receiver
curl -s http://100.64.10.1:8767/health
curl -s http://100.64.10.1:8767/latest
```

The service binds to Pi's Tailscale IP `100.64.10.1:8767`, and accepts count
POSTs only from Nano `100.64.10.6` with source ID `nano08`. Both are configurable
in receiver arguments. Tailnet peers able to reach the port can read health and
latest endpoints. HTTP is protected in transit by Tailscale encryption.

`/latest` returns the newest `source_kind=webcam` report and its age. It is stale
when more than five seconds old or implausibly ahead of the Pi clock, and returns
`counts: null` before any webcam report exists. Saved-image and Mac replay reports
are tagged `validation`; they are stored but never replace the live reading.

Counts are per sampled frame: `humans`, `cars`, `bicycles`, and `motorcycles`.
`bikes` is bicycles plus motorcycles; cars excludes buses and trucks. These are
not cumulative unique-object counts. Nano normally sends a report about twice
per second; this is separate from video FPS.

## Storage and wire contract

`POST /v1/counts`, `Content-Type: application/x-protobuf`, with one raw
`argos.Counts` message. No JSON/base64 framing is used on the wire. The receiver
acknowledges only after committing JSON and the original protobuf to
`data/counts.sqlite3`. Duplicate `(source_id, session_id, sequence)` reports are
idempotent. Records older than 24 hours are pruned once per minute while reports
arrive; SQLite can retain free pages for reuse afterward.

`codec.py`, `bridge.c`, `proto/`, and `vendor/nanopb/` remain here because the Pi
must build and load its own native codec. The same sources exist in `argos-nano`;
coordinate wire changes on both sides. Do not copy native build output between
Mac, Nano, and Pi.

## Build and local tests

The existing receiver has no Python protobuf package dependency: it uses the
vendored nanopb C codec through ctypes. Use the existing Pi environment when
operating it. Run development tests on the Mac:

```sh
sh build.sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

These tests cover codec rejection/roundtrip and HTTP storage, deduplication,
restart persistence, and exclusion of validation data from live readings.
Nano counting, stream input, and launcher tests moved to `argos-nano/tests`.

Generated schema files and nanopb 0.4.9.2 are committed, so normal builds need
only a C compiler. If changing the schema, the existing Pi generator is at
`/home/pi/argos-pi/src/build/nanopb-tools/venv/bin/python`, with the generator
script under `src/build/nanopb-tools/source/generator/nanopb_generator.py`.
Regenerate both repositories' protocol files together and rerun both test suites.
