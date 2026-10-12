# Sensor auto-recovery

`argos-watchdog` is a temporary project aid. `argos-watchdog.timer` runs one
pass a minute: it reads `argosctl status --json` and acts on what it finds.
`argosctl` itself stays read-only.

| Finding | Action |
| --- | --- |
| Required or enabled service is `failed` or `inactive` | Restart that service |
| GPS samples stale (no-fix is not a fault) | Restart the sensor stream, then GPSD |

LoRa and the radar run inside the sensor stream. A LoRa module reset exits the stream (fail-fast), and
`Restart=always` brings it back, so the watchdog does not act on it. UWB is optional:
the stream retries a missing port every second, and the watchdog never acts on
stale UWB ranges (the automatic USB power cycle was removed on 2026-10-12,
because it also restarted the stream and interrupted GPS). The optional radar
reconnects by itself, and a stale LoRa peer alone is not a fault of this Pi.

A finding must appear on two consecutive passes before the first action.
Further attempts for the same finding wait 5, 15 and then 60 minutes; the
history clears when the finding goes away. Every action is logged:

```sh
journalctl _SYSTEMD_USER_UNIT=argos-watchdog.service --since today
```

## Frozen UWB module

A frozen EBYTE UWB module ignores AT commands and USB re-enumeration; only
removing USB power recovers it. Nothing does this automatically. On a Pi 5,
`watchdog/argos-usb-power-cycle` is a manual helper: it switches all four USB
ports off for four seconds, so USB Wi-Fi or a webcam also drops briefly. Run it
by hand when the phone shows no UWB distance although the other rider is close:

```sh
sudo install -o root -g root -m 755 watchdog/argos-usb-power-cycle /usr/local/sbin/   # once
sudo /usr/local/sbin/argos-usb-power-cycle
```

The stream reopens the port by itself afterwards (`UWB opened` in its journal).
A Pi 4 (pi2304) has no such switch; unplug and replug the adapter.

## Install

```sh
make -C watchdog all test
cp config/systemd/argos-watchdog.service config/systemd/argos-watchdog.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now argos-watchdog.timer
```

## Maintenance and removal

Stop the timer before working on a sensor by hand, otherwise the watchdog
restarts what you stopped: `systemctl --user stop argos-watchdog.timer`.

To remove it, disable the timer and delete the two unit files and
`~/.local/state/argos-watchdog`.
