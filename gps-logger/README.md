# Canonical location: ~/argos-pi/gps-logger

Migrated on 2026-10-08; the C application is in the sibling ../gps-sensor-c.

# GPS field recorder

The Raspberry Pi records USB GPS readings once per second. A Mac LaunchAgent pulls
the files over the existing `pi0805` Tailscale SSH connection every 15 seconds.
Both continue independently of this Codex chat.

Verified on 2026-10-06: Pi connected to `kafka-iphone` at `172.20.10.9`,
with Tailscale SSH access working. The hotspot profile has autoconnect enabled
and priority 100. The router profile remains available as a fallback.
Passwordless SSH already works using `ssh pi0805`; administrator commands still
use sudo authentication.

## Files

- `data/latest.json`: latest reading received by the Mac.
- `data/<session>_<UTC-minute>.json`: JSON array of readings for that minute.
- `data/<session>_<UTC-minute>.csv`: the same readings in CSV format.
- `sync-status.json`: last transfer attempt, last successful transfer, and any error.
- `sync-agent.log`: unexpected errors from the Mac background job.

The current minute's files update as readings arrive; completed minutes remain on
the Pi and Mac. JSON includes raw GGA/RMC/GSV sentences, including satellite
visibility diagnostics. CSV contains the scalar fields.
Timestamps use UTC. `recorded_at` is the Pi system clock; GPS time/date are separate
and can be null before the receiver has acquired satellite time.

`fix_valid=false` means the position is unavailable. Latitude/longitude are null
in JSON and blank in CSV when there is no valid fix. Speed is km/h, altitude is
metres above mean sea level as reported by NMEA GGA, and course is degrees true.
`satellites_used` is the number used in the fix, not all satellites in view.
`connected` means the USB device is open; `nmea_fresh` requires a checksum-valid
sentence within the last three seconds. Missing/stale data never retains a valid
position. USB reconnection is retried automatically.

## Going outside

1. Keep the Pi powered and the GPS connected by USB.
2. On iPhone, enable Personal Hotspot → Allow Others to Join. Keep that page open
   while connecting. Enable Maximize Compatibility if the network is not visible.
3. The Pi already has a saved `kafka-iphone` profile. From the Mac terminal:

   ```sh
   ssh -t pi0805 'sudo nmcli --ask --wait 30 connection up id kafka-iphone'
   ```

   The sudo prompt needs the **Pi login password**. A subsequent Wi-Fi password
   prompt needs the **hotspot password**. The session may disconnect while Wi-Fi
   switches. Reconnect with `ssh pi0805` after Tailscale comes back online.

4. Put the ceramic GPS antenna facing the sky with a clear view outdoors. Allow
   several minutes for the initial satellite fix.

The hotspot supplies internet to the Pi. The Pi and Mac run Tailscale; the phone
does not need to run Tailscale merely to provide the hotspot.

The Mac must be awake, logged in, online, and connected to Tailscale for live
transfers. If it sleeps or connectivity drops, the Pi still saves everything in
`/home/pi/argos-pi/gps-logger/data/`. Transfers catch up when connectivity returns. Neither
side automatically deletes recordings, so check free disk space for long runs.
Power loss may lose the reading currently being written; earlier completed atomic
files remain available. The Pi service starts automatically after reboot.

## Check and control

From the Mac:

```sh
ssh pi0805 'systemctl --user status gps-sensor.service --no-pager'
ssh pi0805 'cat /home/pi/argos-pi/gps-logger/data/latest.json'
ssh pi0805 'nmcli -g GENERAL.CONNECTION device show wlan0'
```

Stop/start recording:

```sh
ssh pi0805 'systemctl --user stop gps-sensor.service'
ssh pi0805 'systemctl --user start gps-sensor.service'
```

To disable recording on future boots:

```sh
ssh pi0805 'systemctl --user disable --now gps-sensor.service'
```

The Mac LaunchAgent is installed at
`~/Library/LaunchAgents/com.argos.gps-sensor-sync.plist`. Stop automatic transfers:

```sh
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.argos.gps-sensor-sync.plist
```

Start transfers again:

```sh
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.argos.gps-sensor-sync.plist
```

Run `python3 sync.py` in this directory for a manual transfer. Run
`python3 -m unittest -v test_logger.py` for parser and file-output checks.

## Implementation

`logger.py` runs as the Pi user's `gps-sensor.service`; user lingering was already
enabled, so SSH disconnection does not stop it. It uses the stable USB device ID
and requires no third-party Python packages. `sync.py` uses rsync over SSH through
the pre-existing `pi0805` alias, which resolves to the Pi's Tailscale address.
No receiver configuration commands, UART GPIO changes, or public network listeners
are required. Wi-Fi credentials are not stored in this project.

## Optional GPSD backend — C implementation on pi0805

The active optional implementation is now in the existing C project at
`/home/pi/argos-pi/gps-sensor-c/src/gpsd_reader.c`, using **C libgps**.
See [the C build, operation and validation guide](../gps-sensor-c/README-GPSD.md).

`gps-sensor-gpsd.service` now launches the C executable and writes its existing
`gps.db` / `gps.json` formats in the C project directory. It does not use the
Python prototype or feed this directory's JSON archive importer. The direct Python logger remains the active archive producer. The optional C
GPSD recorder stays disabled until explicitly selected.

The previous Python experiment and its validation artifacts are retained for
reference; they are not the installed GPSD recorder service implementation.
