#!/usr/bin/env bash
# Run on pi2304 through SSH. Retains all recordings and publisher checkpoints.
set -euo pipefail
umask 077
test "$(hostname)" = pi2304
backup=/home/pi/.local/share/argos-backups/pi2304-20261011T172022
project=/home/pi/argos-pi
units=/home/pi/.config/systemd/user
override="$units/gps-sensor-gpsd.service.d/90-pi2304-deployment.conf"
test -f "$backup/argos-gps-jetstream.before"
test -f "$override"
test -x "$project/gps-sensor-c/build/linux/arm64/release/gps-recorder"
systemctl --user disable --now argos-gps-live.service
systemctl --user stop gps-sensor-gpsd.service argos-gps-jetstream.service
mv "$override" "$backup/rolled-back-recorder-override.conf"
cp -p "$backup/argos-gps-jetstream.before" "$project/jetstream/build/argos-gps-jetstream.rollback"
mv -f "$project/jetstream/build/argos-gps-jetstream.rollback" "$project/jetstream/build/argos-gps-jetstream"
systemctl --user daemon-reload
systemctl --user start gps-sensor-gpsd.service argos-gps-jetstream.service
systemctl --user is-active gps-sensor-gpsd.service argos-gps-jetstream.service
