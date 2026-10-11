#!/bin/sh
# Run on Debian 13 ARM64 from ~/argos-pi/gps-logger after copying this directory's code.
# Installs user-local binaries and disabled units; does not start recording.
set -eu
[ "$(dpkg --print-architecture)" = arm64 ] || { echo 'Requires ARM64 Debian packages' >&2; exit 1; }
base="$HOME/.local/share/argos-gps/gpsd"
mkdir -p "$base/packages" "$base/runtime" "$HOME/.config/systemd/user"
cd "$base/packages"
apt-get download gpsd python3-gps gpsd-clients libgps30t64 libgps-dev
for package in ./*.deb; do dpkg-deb -x "$package" "$base/runtime"; done
sha256sum ./*.deb > "$base/package-sha256.txt"
"$base/runtime/usr/sbin/gpsd" -V
cd "$HOME/argos-pi/gps-logger"
chmod +x run-gpsd run-gpsd-logger
cp ../config/systemd/argos-gpsd.service ../config/systemd/gps-sensor-gpsd.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
printf '%s\n' 'Installed GPSD runtime and disabled units. Build the C executable as documented in ../src/README-GPSD.md.'
