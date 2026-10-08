# Original direct GPS reader

`gps_reader.c` and `gps_reader.h` are unchanged copies saved before making
GPSD the streaming default. They are not compiled from this directory.

Active copies remain in `src/` for the explicit `--backend nmea` fallback,
the simulator, and GGA diagnostics used by the GPSD adapter.
