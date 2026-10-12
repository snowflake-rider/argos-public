#!/bin/sh
set -eu
stage=/home/pi/.local/state/argos-direct-jetstream-20261011
systemctl --user stop argos-gps-jetstream.service
cp "$stage/backup/argos-gps-jetstream.service" "$HOME/.config/systemd/user/argos-gps-jetstream.service"
cp "$stage/backup/argosctl" "$HOME/argos-pi/cli/build/argosctl.restore"
mv "$HOME/argos-pi/cli/build/argosctl.restore" "$HOME/argos-pi/cli/build/argosctl"
rm -f "$HOME/argos-pi/config/direct-jetstream"
systemctl --user daemon-reload
systemctl --user enable --now gps-sensor-gpsd.service argos-gps-live.service argos-gps-matcher.service argos-gps-jetstream.service
