# pi2304 UWB publication disabled — 2026-10-11

[한국어](README.md) · **English**

Applied at about 19:46:16 KST. Only pi2304 changed. Commit `92e2e4e` is pushed to argos-pi main. OSRM documentation commit `28e842e` is local to the standalone argos-osrm repository (no remote configured).

UWB readings continue updating the local RAM status for diagnostics, but the runtime has no UWB publish subject or queue kind. GPS raw/live and matched event publication remain enabled. New Pi SQLite recording remains disabled; existing records were preserved.

OSRM computation is on the Mac: Docker argos-osrm-osrm-1 is running and healthy, with osrm-routed serving the South Korea MLD graph on Mac localhost:15000. pi2304 has no osrm-routed process. Its C worker is an HTTP client: prepares requests, validates responses and publishes matched events. The existing SSH tunnel forwards Pi localhost:15000 to Mac localhost:15000. No routing engine was migrated in this change.

## Verification

- Native C unit tests and build pass with warnings treated as errors.
- Isolated integration against a disposable broker: 8 GPS messages, zero UWB messages, 6 matched/rejected events; all 10 injected UWB ranges were reflected locally. Fake GPSD and PTY only; test data labeled synthetic on sim.direct.*. The test used real Mac OSRM. It is not evidence of a new accepted real field path.
- An initial test ran the previous binary while compilation was still pending, showing 10 UWB publications. That control result is saved separately. The final test above ran after compilation finished.
- At 19:46:31 and 19:47:00 KST, this new source session increased from 15 to 44 GPS points in the production Mac database, with contiguous source sequence numbers and zero UWB events. The complete rider-2 UWB history remained at 1,548 records, latest timestamp 19:46:15 KST.
- Real GPS currently reports no_fix, so these new GPS records have no coordinates and there are no new real matched paths in this session. No coordinates were invented or synthetic data injected into production.
- Runtime reports uwb_forwarding=disabled, available UWB local status, available publishing, and zero dropped/queued messages after activation.
- Disposable broker and dedicated test tunnel removed. Prior binary, service and source are backed up in this Dropbox directory. Unrelated test_forwarder.c changes remain uncommitted and untouched.

See native-build-tests.log, native-pipeline-tests.log, after-status.json, mac-db-first.json, mac-db-final.json, all-uwb-first.json, all-uwb-final.json, and osrm-and-runtime-evidence.txt.
