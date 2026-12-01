# pi0805 checklist: one-process sensor stream

[한국어](PI0805-CHECKLIST.md) · **English**

This is the historical migration checklist for the pi0805/pi2304 pair.
Rider 2 moved to pi2305 on 2026-10-12. For current deployment instructions,
use [SENSORS-DEPLOY.md](SENSORS-DEPLOY.en.md) and the parent workspace's `RASPI.md`.

First on-device run of branch `refactor/sensor-stream-consolidation`, where GPS,
UWB, LoRa and the rear radar run in one process (`argos-jetstream.service`).
Written for a session **with the Mac server off**: nothing below needs the
broker, and "disconnected" publishing is expected.

**Done.** The branch is merged into `main` and both Pis run it. On 2026-10-12
the old `argos-lora.service` and `argos-rear-radar.service` unit files and the
leftover `lora/`, `rear-radar-c/` and `jetstream/` build folders were removed
from both Pis. LoRa and the radar run inside `argos-jetstream.service`; there
is no separate unit to enable, disable or roll back to. For a new deployment
use [SENSORS-DEPLOY.md](SENSORS-DEPLOY.en.md).

SSH and sudo details for pi0805 are in `AGENTS.md`; do not copy them elsewhere.
Run everything on pi0805 as user `pi`.

| pi0805 | Value |
| --- | --- |
| Rider | 1 (peer is pi2304, rider 2) |
| GPSD device | `/dev/ttyAMA2` |
| LoRa UART | `/dev/ttyAMA0` |
| UWB | `/dev/serial/by-id/…5CDB259119…` |
| Radar address | `7C:E8:B1:D3:8B:4E` |

pi2304 can stay on the old services: the LoRa radio protocol is unchanged, so
the two Pis still talk to each other.

## 1. Stop automatic recovery and record the current state

- [ ] Stop the watchdog so it does not restart services mid-change:
  ```sh
  systemctl --user stop argos-watchdog.timer
  ```
- [ ] Save the current status and service list for comparison:
  ```sh
  mkdir -p ~/argos-backup-$(date +%Y%m%d)
  cd ~/argos-backup-$(date +%Y%m%d)
  ~/argos-pi/cli/build/argosctl status --json > status-before.json
  systemctl --user list-units 'argos-*' --all > units-before.txt
  ```
- [ ] Back up installed units and private configuration (stays on the Pi):
  ```sh
  cp -a ~/.config/systemd/user/argos-* .
  cp -a ~/.config/argos ~/.config/argos-lora .
  chmod -R go-rwx .
  ```

## 2. Get the branch

- [ ] Check for local edits first; stop if there are any you did not expect:
  ```sh
  cd ~/argos-pi && git status --short
  ```
- [ ] Switch to the branch:
  ```sh
  git fetch origin refactor/sensor-stream-consolidation
  git checkout refactor/sensor-stream-consolidation
  ```
  `jetstream/`, `lora/` and `rear-radar-c/` disappear as tracked directories;
  their old untracked `build/` folders may remain and are no longer used.
  Ignored recordings such as `lora/received/` are kept.

## 3. Build and test on the Pi

- [ ] Build and run the native tests:
  ```sh
  export PATH="$HOME/.local/bin:$PATH"
  make sensors && make test-sensors
  ```
- [ ] Expect, among others:
  - `PASS direct stream: … UWB AT start check, UWB reopen after read error, restart when the port stays gone`
  - `LoRa protocol: … passed`
  - `protocol and warning-level checks passed`
  - `argosctl: … passed`, `argos-watchdog: … passed`
- [ ] The new binary exists: `ls -l ~/argos-pi/src/build/argos-sensor-stream`

## 4. Check configuration (values only, never print the key)

- [ ] `grep -E '^(GPSD_DEVICE|UWB_DEVICE|ARGOS_PHONE_UDP|RADAR_ADDRESS)=' ~/.config/argos/direct-stream.env`
  shows `GPSD_DEVICE=/dev/ttyAMA2` and the pi0805 UWB path.
  `RADAR_ADDRESS` comes from the pi0805 drop-in below; leave it out here.
- [ ] `grep -E '^(LORA_PORT|LORA_RIDER)=' ~/.config/argos-lora/device.env`
  shows `LORA_PORT=/dev/ttyAMA0` and, if present, `LORA_RIDER=1`.
- [ ] The LoRa key is 32 characters: `wc -c < ~/.config/argos-lora/pair.key` prints `32`
  (or `33` with a trailing newline).
- [ ] `grep ARGOS_RIDER_ID ~/.config/argos/jetstream.env` shows `1`.

## 5. Switch services

- [ ] Confirm the retired LoRa and radar units are not installed (they would
  hold the LoRa UART and the BLE link that the stream needs). This prints
  nothing on a current Pi:
  ```sh
  systemctl --user list-unit-files 'argos-lora*' 'argos-rear-radar*' --no-legend
  ```
- [ ] Install the new stream unit and the pi0805 drop-ins:
  ```sh
  cd ~/argos-pi
  cp config/systemd/argos-jetstream.service ~/.config/systemd/user/
  cp -R config/pi0805/argos-gpsd.service.d config/pi0805/argos-jetstream.service.d ~/.config/systemd/user/
  systemctl --user daemon-reload
  systemctl --user cat argos-jetstream.service
  ```
  Confirm `ExecStart=…/src/build/argos-sensor-stream`, the
  `argos-lora/device.env` line, and `RADAR_ADDRESS=7C:E8:B1:D3:8B:4E`.
- [ ] Start it:
  ```sh
  systemctl --user restart argos-gpsd.service argos-jetstream.service
  ```

## 6. Verify (Mac off)

- [ ] The start line names rider 1 and the radar, with no `failed … exiting for restart`,
  and `UWB opened` follows it (`UWB unavailable: …; retrying` means the adapter is missing; the stream still runs):
  ```sh
  journalctl --user-unit argos-jetstream.service -n 30 --no-pager
  ```
  Expected: `Direct JetStream started rider=1 … radar 7C:E8:B1:D3:8B:4E …`
  and `Address-pinned radar 7C:E8:B1:D3:8B:4E`.
- [ ] The stream is not restart-looping. Run twice, a minute apart; the number must not grow:
  ```sh
  systemctl --user show argos-jetstream.service -p NRestarts -p ActiveState
  ```
- [ ] Inspect the status (`doctor` adds the reasons):
  ```sh
  ~/argos-pi/cli/build/argosctl doctor --json
  ```

  | Field | Expected with the Mac off |
  | --- | --- |
  | `services.gpsd`, `services.gps` | `active` |
  | `sensors.gps.state` | `fix` outdoors, `no_fix` indoors; `freshness` `fresh` either way |
  | `sensors.uwb` | `fresh` only while pi2304's UWB is on; otherwise `no_data` or `stale` |
  | `sensors.lora.state` | `available` while pi2304 is on and in range; `waiting` otherwise |
  | `sensors.radar.state` | `ok` with the ESP32 powered; `disconnected` or `waiting` without it |
  | `publishing.state` | `disconnected`, with a `STREAM_DISCONNECTED` warning. Expected. |
  | `publishing.queued_messages` | Grows while the Mac is off (RAM only, at most 2048) |

- [ ] LoRa and radar have no unit of their own: `systemctl --user is-active argos-lora.service argos-rear-radar.service`
  prints `inactive` twice.
- [ ] If `ARGOS_PHONE_UDP` is set, `publishing.phone_push_sent` increases between
  two `argosctl status` runs. The phone feed works without the Mac.

## 7. Optional fault checks

Only with someone at the bicycle. Watch `journalctl --user-unit argos-jetstream.service -f`.

- [ ] Radar off (power down the ESP32): radar becomes `disconnected`; the
  stream keeps running and `NRestarts` does not change. Power it back on:
  `ok` again within a few seconds.
- [ ] UWB unplugged, for any length of time: journal shows `UWB read error: …;
  reopening` and `UWB unavailable: …; retrying`, then `UWB opened` after you plug
  it back in. GPS and the radar keep running and `NRestarts` does not change.

## 8. Finish

- [ ] Re-enable recovery: `systemctl --user start argos-watchdog.timer`
- [ ] Save the new status next to the old one:
  `~/argos-pi/cli/build/argosctl status --json > ~/argos-backup-$(date +%Y%m%d)/status-after.json`
- [ ] When the Mac is back: `publishing.state` becomes `available`, and
  `gps_acked` rises while `queued_messages` drains.

## Rollback

The separate LoRa and radar services no longer exist, so a rollback means
rebuilding an earlier commit of the one stream and restoring the saved unit
files and settings:

```sh
systemctl --user stop argos-jetstream.service
cd ~/argos-pi && git checkout <previous commit>
export PATH="$HOME/.local/bin:$PATH" && make sensors
B=~/argos-backup-YYYYMMDD   # the folder from step 1
cp -a "$B"/argos-jetstream.service* "$B"/argos-gpsd.service* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user restart argos-gpsd.service argos-jetstream.service
systemctl --user start argos-watchdog.timer
```
