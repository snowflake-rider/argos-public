# Argos Seoul LVGL demo

Native LVGL 9.3 desktop map for `pi0805`, using the actual
[0015/map_tiles](https://github.com/0015/map_tiles) component to load RGB565
map tiles and project GPS coordinates. The default view shows 48 synthetic
random points around Hongdae, City Hall, Jongno, Yongsan, Gangnam, and Seongsu.
These are demonstration points, not live GPS readings or measured device states.

## Run on the Pi

```bash
ssh pi0805
cd /home/pi/argos-pi/dashboard-lvgl-pi-1
./run.sh
```

The 1360 × 900 window opens on the existing Pi desktop (`DISPLAY=:0`), using
LVGL's X11 backend through XWayland. It is visible in the Pi remote desktop
session even when its compositor uses a headless output. No browser is involved.
Close the window or press Ctrl+C in the launching terminal to exit.

The initial desktop launch is running as a transient user service named
`argos-seoul-map.service`. It is not enabled at boot. To stop that instance:

```bash
XDG_RUNTIME_DIR=/run/user/1000 systemctl --user stop argos-seoul-map
```

Click a marker to inspect its area, simulated status, and precise coordinates.
Click **Resample points** to create a fresh random distribution. Each launch also
starts with a new distribution. `results/sample-points.csv` always records the
current batch. Use `./run.sh --seed 805` for a reproducible distribution.
The map is a fixed central-Seoul viewport at zoom 13; pan and zoom are not part
of this demo.

## Live Raspberry Pi resources

Click **Resources: OFF** in the header to switch to live device measurements;
click **Resources: ON** to return to the same map and selected point. You can
also launch directly into the panel with `./run.sh --resources`.

The panel includes CPU usage, clock speed and load averages; RAM and swap;
CPU temperature and fan RPM; estimated board power and supply voltage; Wi-Fi
receive/send throughput, observed peaks, negotiated link rates and signal;
disk space; dashboard process RAM/CPU; Ethernet traffic; uptime; and current
and historical throttling/undervoltage flags.

Readings update around once per second. Wi-Fi link and firmware probes run
every two seconds, with a 600 ms timeout each, in a separate Python process so
they do not block LVGL. Missing sensors show **Unavailable**, the first counter
interval shows **Sampling**, and a stalled collector shows **Stale** after four
seconds. No speed test or generated network traffic is used.

- System CPU is averaged across all CPU cores; dashboard CPU uses the same
  device-capacity denominator. Dashboard RAM is its resident memory, excluding
  the sampling helper. RAM used is `MemTotal - MemAvailable`, which accounts for
  reclaimable filesystem cache.
- Wi-Fi traffic comes from interface byte-counter differences divided by the
  actual elapsed time, converted to bits/s. Peaks are observed since app launch.
  The link card shows the greater of the current receive/transmit PHY rates,
  with both rates underneath. This is not a guaranteed maximum internet speed.
- Board watts sum twelve matched PMIC voltage/current rails on Pi 5. This is an
  **estimate for monitored rails**, not wall/USB-C input wattage. USB and other
  direct 5V loads bypass that measurement, as described in the
  [Raspberry Pi power documentation](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#power-supplies-and-raspberry-pi-os).
  Actual total input power needs an external power meter.

Sampler sources are `/proc`, `/sys`, `/usr/sbin/iw` and `/usr/bin/vcgencmd`.
It needs no root permissions on this Pi. Its atomic snapshot is stored in a
private temporary directory and cleaned up on exit; the helper terminates with
the dashboard. To inspect the same metrics as JSON:

```bash
python3 scripts/resources.py --once --pid "$(pgrep -x seoul-map | head -1)"
./run.sh --headless --resources --snapshot results/resources.ppm
```

## Build and verify

Required packages: a C/C++ toolchain, CMake, Git, X11 development libraries,
Python 3 and Pillow. All are already available on `pi0805`; setup needs no root
access. On another Debian machine the corresponding packages are
`build-essential cmake git libx11-dev python3 python3-pil`.

```bash
./scripts/bootstrap.sh       # Get pinned upstream sources, build, prepare viewport
./scripts/build.sh           # Rebuild only
python3 scripts/prepare_tiles.py --check
ctest --test-dir build --output-on-failure
./run.sh --headless --seed 805 --snapshot results/seoul.ppm
python3 -c 'from PIL import Image; Image.open("results/seoul.ppm").save("results/seoul.png")'
```

The CTest smoke test loads the real tiles, checks the center's GPS/pixel round
trip, generates ten batches with all markers in bounds, dispatches marker and
resample click events, and produces `build/smoke.ppm`. Headless rendering uses
the same LVGL objects and software renderer as the visible application.

CLI options: `--headless`, `--self-test`, `--resources`, `--seed N`, `--data DIR`,
`--snapshot FILE.ppm`, `--csv FILE.csv`. Parent directories for custom output
paths must exist. A missing or truncated tile causes a clear startup failure,
rather than displaying a stale tile. See `results/build.log` and `results/app.log`
for this installation's build and desktop launch logs.

## Implementation

- `src/main.c`: LVGL screen, geographic marker projection, selection, random
  distributions, CSV export, offscreen snapshots and interaction smoke checks.
- `src/resources.c` and `scripts/resources.py`: resource toggle, metric cards,
  background collection and stale-data handling. Tests cover counter resets,
  CPU accounting, reclaimable RAM, Wi-Fi parsing, PMIC rail matching and probe
  timeouts. The LVGL smoke check also verifies toggle/restore and live updates.
- `map.json`: center, zoom, viewport dimensions, sample count and tile source.
  Rebuild after changing numeric settings. The fixed layout is designed for the
  supplied dimensions and central-Seoul clusters.
- `scripts/prepare_tiles.py`: requests just the tiles intersecting this one
  viewport and converts them to the upstream 12-byte header + little-endian
  RGB565 format. It uses an identifying User-Agent, keeps source tiles for at
  least seven days, and uses conditional HTTP requests on revalidation. This is
  a display cache, not a city/region bulk downloader. Previously viewed tiles
  render from cache without network calls in the UI. Follow the
  [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/).
- `compat/`: small Linux replacements for ESP logging and heap allocation.
  Upstream `map_tiles.cpp` is compiled unchanged; the ESP/FreeRTOS navigation
  layer is not needed for this sample-points view.

Pinned dependencies (both MIT licensed; full licenses retained in `vendor/`):

| Dependency | Revision |
| --- | --- |
| LVGL 9.3.0 | `c033a98afddd65aaafeebea625382a94020fe4a7` |
| 0015/map_tiles | `e4cc58c6869d4c8ad32efbaf01905425c56b402b` |

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
Attribution is also permanently visible on the map. Generated map tiles, build
files, downloaded vendor sources and results are excluded by `.gitignore`;
`scripts/bootstrap.sh` recreates the dependencies.
