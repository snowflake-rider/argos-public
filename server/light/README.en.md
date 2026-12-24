# Ride light

[한국어](README.md) · **English**

A small Mac background service that switches the Tapo L535E bulb on while
either rider is riding. No container, no Home Assistant and no Tapo account.

```text
central API (127.0.0.1:8767) → argos_light.py → matter.js shell → Matter over Wi-Fi → bulb
```

## Start, stop, and status

```sh
lightctl status   # Is it running, is the bulb reachable, who is riding
lightctl stop     # Stop it and keep it off across login/reboot
lightctl start    # Start it and enable it at login
```

`~/.local/bin/lightctl` links to [lightctl](lightctl). The service is the
LaunchAgent `com.argos.light`; its log is `~/Library/Logs/Argos/light.log` and
its latest state is `~/.local/state/argos/light/status.json`. When stopped,
nothing controls the bulb; use its switch or app as usual.

## Rules

- The light switches **on** when any rider travels at 5 km/h or more for
  10 continuous seconds. Each fix must have been measured and received within
  the last 15 seconds at decision time, after both polls have finished.
- **Off:** nobody has met that for 3 minutes, and only if this service was the
  one that switched the light on. A light switched on by hand is left alone.
- Missing data, no fix, or an unreachable API count as "not riding", never as
  a measured speed of zero. An incomplete reply or a reply for the wrong
  rider is ignored without skipping the other rider.
- Commands are sent only on a change, and retried every 30 seconds until the
  bulb confirms. Stopping the service leaves the bulb as it is.

The thresholds are constants at the top of [argos_light.py](argos_light.py).

## Requirements

- The Mac and the bulb on the same Wi-Fi, and the central API running.
- The bulb's Matter pairing made on 2026-10-10 with the matter.js shell in
  `~/.local/share/argos-matter-test/`; its fabric is in `~/.matter/shell-535`
  (node 1, endpoint 1). Deleting either means pairing the bulb again.
- Node.js and Python 3 from Homebrew.

## Checks

```sh
python3 -m unittest discover -s server/light/tests -v
python3 server/light/argos_light.py --send probe   # read-only reachability
python3 server/light/argos_light.py --send on      # or off
```

Verified on 2026-10-12: eight logic tests, probe/off/on confirmed by the bulb,
and the LaunchAgent reporting the bulb reachable. The riding rule has not been
exercised with a real ride; synthetic GPS is not injected into the live data.
