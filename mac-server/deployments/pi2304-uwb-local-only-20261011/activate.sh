#!/bin/sh
set -eu
stage=/home/pi/.local/state/argos-direct-jetstream-20261011/candidate
backup=/home/pi/.local/state/argos-uwb-local-only-20261011
mkdir -p "$backup"
test ! -e "$backup/argos-sensor-stream.before"
cp /home/pi/argos-pi/jetstream/build/argos-sensor-stream "$backup/argos-sensor-stream.before"
cp /home/pi/.config/systemd/user/argos-gps-jetstream.service "$backup/service.before"
cp /home/pi/argos-pi/jetstream/src/sensor_stream.c "$backup/sensor_stream.c.before"
systemctl --user stop argos-gps-jetstream.service
rollback() {
  cp "$backup/argos-sensor-stream.before" /home/pi/argos-pi/jetstream/build/argos-sensor-stream
  cp "$backup/service.before" /home/pi/.config/systemd/user/argos-gps-jetstream.service
  cp "$backup/sensor_stream.c.before" /home/pi/argos-pi/jetstream/src/sensor_stream.c
  systemctl --user daemon-reload
  systemctl --user start argos-gps-jetstream.service
}
trap 'rollback' EXIT
cp /run/user/1000/argos-stream/status.json "$backup/stopped-status.json" 2>/dev/null || true
install -m 0755 "$stage/jetstream/build/argos-sensor-stream" /home/pi/argos-pi/jetstream/build/argos-sensor-stream.next
mv /home/pi/argos-pi/jetstream/build/argos-sensor-stream.next /home/pi/argos-pi/jetstream/build/argos-sensor-stream
cp "$stage/jetstream/src/sensor_stream.c" /home/pi/argos-pi/jetstream/src/sensor_stream.c
cp "$stage/config/systemd/argos-gps-jetstream.service" /home/pi/.config/systemd/user/argos-gps-jetstream.service
cp "$stage/config/systemd/argos-gps-jetstream.service" /home/pi/argos-pi/config/systemd/argos-gps-jetstream.service
systemctl --user daemon-reload
systemctl --user start argos-gps-jetstream.service
systemctl --user is-active argos-gps-jetstream.service
trap - EXIT
sha256sum /home/pi/argos-pi/jetstream/build/argos-sensor-stream
