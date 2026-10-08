# Argos on pi0805

This is the canonical project directory. The separate ~/gps-sensor tree was
merged here on 2026-10-08.

- gps-sensor-c/: C GPS application, primary GPSD reader and legacy NMEA support, protobuf,
  simulator, optional file recorder, and vendored nanopb/libtailscale.
- gps-logger/: existing Python field logger, its GPSD prototype, replay tools,
  service templates, and preserved data/ recordings.
- dashboard-lvgl-pi-1/ and dashboard-osrm-pi-1/: existing dashboards.

The running gps-sensor.service writes gps-logger/data/. argos-gps-api.service
imports that directory into its existing database under ~/.local/share/argos-gps/.
The Mac's existing sync job pulls from the new directory. Existing service
enable/disable settings were preserved.

See gps-sensor-c/README.md and README-GPSD.md for C operation.
The C streamer remains an explicit protobuf dry run; server transport is not yet
configured. libtailscale is installed and tested, available for transport work.

## Checks

    systemctl --user status gps-sensor.service argos-gps-api.service
    cd ~/argos-pi/gps-sensor-c
    xmake
    xmake run test-gpsd
    xmake run test-gps-protobuf
    xmake run test-libtailscale

## Recovery

Pre-merge source, service units, and recordings are archived under:
~/.local/share/argos-backups/consolidation-20261008/

Do not restore the old folder while the new services are recording. Stop the
logger/API first and deliberately restore the paths if rollback is required.
