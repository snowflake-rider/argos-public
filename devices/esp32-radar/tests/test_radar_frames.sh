#!/bin/sh
# Compile the UART parser and BLE formatter on the host, without the Arduino SDK.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
extract() {
    sed -n '
        /^#define RADAR_MAX_HZ /,/^#define RADAR_SIM /p
        /^struct RadarTarget$/,/^uint32_t radarBytes /p
        /^void parseRadarByte(/,/^}$/p
        /^void sendRadar(/,/^}$/p
    ' "$1"
}
extract src/main.cpp > "$tmp/radar_from_firmware.h"
extract esp32_dht.ino > "$tmp/radar_from_sketch.h"
cmp "$tmp/radar_from_firmware.h" "$tmp/radar_from_sketch.h"
"${CXX:-c++}" -std=c++11 -Wall -Wextra -Werror -I"$tmp" tests/test_radar_frames.cpp -o "$tmp/test"
"$tmp/test"
