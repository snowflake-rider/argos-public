# Archived GGA parser

This directory preserves the GGA-only parser and header from the intermediate
GPSD adapter. It is no longer compiled or included by active code. The adapter
now gets quality from TPV status and satellite count/HDOP from SKY reports.
The active shared measurement type lives in `../../src/gps_data.h`.
