# Sensor auto-recovery

`argos-watchdog` is a temporary project aid. `argos-watchdog.timer` runs one
pass a minute: it reads `argosctl status --json` and acts on what it finds.
`argosctl` itself stays read-only.

| Finding | Action |
| --- | --- |
| Required or enabled service is `failed` or `inactive` | Restart that service |
| GPS samples stale (no-fix is not a fault) | Restart the sensor stream, then GPSD |
| UWB ranges stale while the LoRa peer is fresh | USB power cycle, then restart the sensor stream (only where USB power control is configured) |

LoRa and the radar run inside the sensor stream. A LoRa module reset, or a UWB
port that stays gone for 30 seconds, exits the stream (fail-fast), and
`Restart=always` brings it back,
so the watchdog does not act on them. The optional radar reconnects by itself,
and a stale LoRa peer alone is not a fault of this Pi.

A finding must appear on two consecutive passes before the first action.
Further attempts for the same finding wait 5, 15 and then 60 minutes; the
history clears when the finding goes away. Every action is logged:

```sh
journalctl _SYSTEMD_USER_UNIT=argos-watchdog.service --since today
```

## UWB and USB power

A frozen EBYTE UWB module ignores AT commands and USB re-enumeration; only
removing USB power recovers it. Raspberry Pi 4 and 5 switch all on-board USB
ports together, so the power cycle also drops USB Wi-Fi or a webcam for a few
seconds. Per-port recovery needs an external hub with per-port power switching.

UWB recovery is skipped unless LoRa shows the peer Pi is alive, because a peer
that is off or far away also produces stale ranges. `watchdog/argos-usb-power-cycle`
is the Pi 5 helper. It is not configured on pi2304 (Pi 4), which therefore
only gets service restarts.

## Install

```sh
make -C watchdog all test
cp config/systemd/argos-watchdog.service config/systemd/argos-watchdog.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now argos-watchdog.timer
```

Pi 5 USB power recovery additionally needs root once:

```sh
sudo install -o root -g root -m 755 watchdog/argos-usb-power-cycle /usr/local/sbin/
echo 'pi ALL=(root) NOPASSWD: /usr/local/sbin/argos-usb-power-cycle' | sudo tee /etc/sudoers.d/argos-usb-power-cycle
sudo chmod 440 /etc/sudoers.d/argos-usb-power-cycle
cp config/watchdog.env.example ~/.config/argos/watchdog.env
```

## Maintenance and removal

Stop the timer before working on a sensor by hand, otherwise the watchdog
restarts what you stopped: `systemctl --user stop argos-watchdog.timer`.

To remove it, disable the timer and delete the two unit files, the helper,
the sudoers file, `~/.config/argos/watchdog.env` and `~/.local/state/argos-watchdog`.
