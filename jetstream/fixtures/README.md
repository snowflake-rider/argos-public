# Ilsan bicycle fixture

`ilsan-100.json` is the canonical, versionable test input. SQLite is the generated
replay format because the native matcher consumes the recorder's SQLite schema.
Use both: JSON for inspection and reproducibility, SQLite for realistic tests.
Generated DBs live in ignored `jetstream/build/fixtures/`, never `src/gps.db`.

The file preserves all ten supplied names and original coordinates separately
from their bicycle-road snaps. It contains exactly 100 synthetic GPS observations
at 20-second intervals, with small deterministic position noise. The reference
route visits all ten snapped stops in order and closes back to the first stop.
Distance: 6.8221 km. Maximum anchor snap: 41.45 m. No altitude was invented.
This is not an independently measured ride; the synthetic reference route and
matcher share a map, so it proves pipeline behavior, not real-world accuracy.

Host orchestration in the parent workspace:

```sh
node mac-server/osrm/make-gps-fixture.mjs pi0805 --from-json
```

Requires Node with built-in `node:sqlite`. Without `--from-json`, regenerate
the reference through the Pi's local OSRM over SSH/Tailscale. Existing generated
DB files are never overwritten by the generator. Use a fresh output directory
or deliberately remove only those disposable fixtures before regeneration.

- `complete.sqlite3`: 100 valid observations.
- `gapped.sqlite3`: 100 recording slots, 90 valid; three gaps remove 3, 4 and
  3 observations. Gap spans are 80, 100 and 80 seconds between known endpoints.
- `long-gap.sqlite3`: 15 missing observations; a 320-second gap must be rejected.

On Pi, replay into a separate state file:

```sh
jetstream/build/argos-gps-matcher \
  jetstream/build/fixtures/gapped.sqlite3 \
  jetstream/build/fixtures/gapped-matched.sqlite3 --replay --offline
```

`--replay` is accepted only for a marked synthetic fixture; it starts at row 0.
`--offline` disables publishing, not local OSRM matching. Without `--offline`,
synthetic events can only publish to `argos.rider1.gps.match.test` and
`ARGOS_GPS_MATCH_TEST`, neither of which is granted/provisioned on production.
Use the disposable broker described in the JetStream README.

The 2026-10-11 Pi replay matched the complete 100-point ride. For the dropout
variant, two gaps were accepted; the first window's confidence was 0.447,
below the 0.5 threshold, so it has no inferred geometry. The long-gap variant
returned `gap_too_long` without drawing a bridge. Raw inputs remain unchanged.

The host HTML comparison embeds the JSON and actual Pi output. It switches
between complete and gapped datasets and marks uncertain results. Basemap tiles
need internet; the coordinate plot and embedded dataset also work offline.
