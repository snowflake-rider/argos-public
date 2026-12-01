# Test fixture

[한국어](README.md) · **English**

## Ilsan bicycle fixture

`ilsan-100.json` is the canonical, versionable test input, and the only fixture
kept here. The package test (`tests/test_sensor_package.sh`) requires it.

The file preserves all ten supplied names and original coordinates separately
from their bicycle-road snaps. It contains exactly 100 synthetic GPS observations
at 20-second intervals, with small deterministic position noise. The reference
route visits all ten snapped stops in order and closes back to the first stop.
Distance: 6.8221 km. Maximum anchor snap: 41.45 m. No altitude was invented.
This is not an independently measured ride; the synthetic reference route and
matcher share a map, so it proves pipeline behavior, not real-world accuracy.

History: this file fed the Pi-side matcher that was removed (last present at
commit `ae756f6`); a 2026-10-11 replay through it matched the complete ride,
rejected the 320-second gap and left one low-confidence (0.447) window without
inferred geometry. Matching now runs on the Mac. The two small inputs of the
removed C simulator (`ride-stop-outage.json`, `stationary.json`) were deleted
with it on 2026-10-12.
