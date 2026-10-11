# Retired GPS readers

Nothing in this directory is compiled by the active build.

- `gps_reader.c` and `gps_reader.h`: original direct serial reader, preserved
  unchanged. It opened the USB receiver, configured termios, and parsed NMEA.
- `gga-parser/`: the later GGA-only parser and header, moved here unchanged
  when the GPSD reader stopped requesting raw NMEA diagnostics.
- `gps_reader-placeholder.c`: the empty `src/gps_reader.c` IDE placeholder
  present at the time of the migration.

The active reader is `../src/gpsd_reader.c`, using libgps JSON streaming only.
The shared measurement contract is `../src/gps_data.h`. Simulation remains
available without restoring any of these archived readers.
