# Simulator fixtures

`ride-stop-outage.json` and `stationary.json` are offline inputs for the C
simulator (`--sim-file`). The GPSD replay archive that exercised the removed
SQLite recorder was last present at commit `ae756f6`.

## Ilsan bicycle fixture

`ilsan-100.json` is the canonical, versionable test input.

The file preserves all ten supplied names and original coordinates separately
from their bicycle-road snaps. It contains exactly 100 synthetic GPS observations
at 20-second intervals, with small deterministic position noise. The reference
route visits all ten snapped stops in order and closes back to the first stop.
Distance: 6.8221 km. Maximum anchor snap: 41.45 m. No altitude was invented.
This is not an independently measured ride; the synthetic reference route and
matcher share a map, so it proves pipeline behavior, not real-world accuracy.

The SQLite replay databases once generated from this file fed the removed
SQLite matcher; the stream's matching is covered by `tests/test_match.c` and
`tests/test_sensor_stream.c`. A 2026-10-11 replay through that matcher matched
the complete ride, rejected the 320-second gap and left one low-confidence
(0.447) window without inferred geometry.

The host HTML comparison embeds the JSON and actual Pi output. It switches
between complete and gapped datasets and marks uncertain results. Basemap tiles
need internet; the coordinate plot and embedded dataset also work offline.
