# pi2304 deployment — 2026-10-11

[한국어](README.md) · **English**

Deployed the current pi0805 sensor source snapshot and ARM64 executables to pi2304 at 17:23 KST. The recorder, history publisher, and new immediate live publisher are running and enabled for boot; GPSD starts through the recorder dependency. The native inspection CLI is available through `argosctl --host pi2304` on the Mac and `~/.local/bin/argosctl` on the Pi.

Source revision: `0160a2acf93c0e815d143cd5fd27051a69b9612b`, including the uncommitted deployed changes captured in `deployment.json`. The source was read without restarting pi0805. The archive SHA-256 is `65aa602a1918e31c6365762d41cdae1e43d9fc064686e7589c80373ae5f9bbf5`; all 139 installed source/binary files matched the archive checksums.

## Preserved pi2304 configuration and state

- Rider 2 credentials and private environment unchanged.
- GPS remains on `/dev/ttyAMA3`; UWB adapter `5CDB259220` observes peer `AA01`.
- Existing C radar receiver and BLE binding `7C:E8:B1:D3:A6:AA` retained.
- Recorder database stays at `/home/pi/.local/state/argos-gps/gps.db`. A symlink at `~/argos-pi/src/gps.db` makes it visible to the inspection CLI.
- The GPS database and publisher outbox retain their original inodes and row progression. Consistent SQLite backups and previous code/units are stored at `/home/pi/.local/share/argos-backups/pi2304-20261011T172022` on pi2304.
- No radio settings, boot settings, Pi reboot, broker ACLs, or PostgreSQL consumer state changed.

## Verification

Thirteen existing native test suites passed on pi2304, including a native build of the per-point recording regression test. Fixture tests used isolated temporary state; the optional disposable-broker test was skipped. The actual production path was checked with naturally occurring data: five rider2 live messages reached the Mac broker, while the history stream sequence advanced from 6408 to 6410. The publisher checkpoint caught up with the source, and fresh UWB ranges were recorded. Updated services remained active with zero automatic restarts.

Evidence: `candidate-tests.log`, `activation.log`, `after-doctor.json`, `broker-after.json`, `final-services.txt`, and before/after database counters.

## Limits

The target is a 2 GB Pi 4 (about 1.8 GiB usable). The country-wide OSRM graph used about 1.9 GiB of process memory on pi0805, so local routing/map matching were not activated and the large map was not copied. The current matcher executable, source, and service template are included for later use with a suitable map/runtime.

GPS reports fresh observations but no satellite fix. The radar was disconnected before deployment and remains disconnected. LoRa is not expected in pi2304's discovered hardware profile. The pre-existing rider2 PostgreSQL consumer remains paused for the separate demo, so broker arrival does not establish a new database commit.

## Rollback

`rollback.sh` restores the previous recorder path and publisher executable while preserving all new recordings and outbox progress. Run it through SSH only when rollback is desired. The full previous repository, unit configuration, and consistent databases are also retained in the backup directory above. Activation itself included automatic rollback on failure; no rollback was needed.
