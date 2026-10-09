# GPSD replay fixtures

`gpsd-replay-input.json` and `gpsd-replay-reference.json` preserve the input
and original C parser output from `validation/replay-20261008-1/`.
`tests/replay_gpsd.py` sends the NMEA fixture to an isolated real gpsd daemon
and compares the C recorder's fixes with the saved reference; no legacy reader
is compiled. The archive has no GSA, so GPSD SKY satellite counts need not match
GGA counts. Quality is mapped from TPV status and HDOP comes from SKY.

`ride-stop-outage.json` is the existing offline C simulator fixture.
