#!/bin/sh
set -eu
stage=/home/pi/.local/state/argos-direct-jetstream-20261011
candidate="$stage/candidate"
sqlite=/home/pi/.local/state/argos-osrm-validation/shared-mac-20261011T173126/sqlite3
source=/home/pi/.local/state/argos-gps/gps.db
outbox=/home/pi/.local/share/argos-jetstream/outbox.sqlite3
matches=/home/pi/.local/share/argos-gps-matcher/matches.sqlite3
test ! -e "$HOME/argos-pi/config/direct-jetstream"
test -x "$candidate/jetstream/build/argos-sensor-stream"
test -x "$candidate/cli/build/argosctl"
mkdir -p "$stage/backup"
cp "$HOME/.config/systemd/user/argos-gps-jetstream.service" "$stage/backup/argos-gps-jetstream.service"
cp "$HOME/argos-pi/cli/build/argosctl" "$stage/backup/argosctl"
tar -czf "$stage/backup/source-before.tar.gz" -C "$HOME/argos-pi" jetstream/src jetstream/Makefile cli/src cli/schema.json config/systemd/argos-gps-jetstream.service
systemctl --user show gps-sensor-gpsd.service argos-gps-live.service argos-gps-matcher.service argos-gps-jetstream.service --property=Id,LoadState,ActiveState,UnitFileState > "$stage/backup/services-before.txt"
trap 'rc=$?; if [ "$rc" -ne 0 ]; then sh "$stage/rollback.sh"; fi' EXIT
systemctl --user stop gps-sensor-gpsd.service
last=$("$sqlite" -readonly "$source" 'SELECT max(rowid) FROM fix')
tries=0
while :; do
    state=$("$sqlite" -readonly "$outbox" 'SELECT last_row||":"||coalesce(pending_row,0) FROM checkpoint')
    pending=$("$sqlite" -readonly "$matches" 'SELECT count(*) FROM matches WHERE published=0')
    if [ "$state" = "$last:0" ] && [ "$pending" = 0 ]; then break; fi
    tries=$((tries + 1))
    if [ "$tries" -ge 40 ]; then echo 'Previous pipeline did not drain; restoring original services' >&2; exit 1; fi
    sleep 1
done
systemctl --user disable --now gps-sensor-gpsd.service argos-gps-live.service argos-gps-matcher.service
systemctl --user stop argos-gps-jetstream.service
"$sqlite" -readonly "$source" ".backup $stage/backup/gps.db"
"$sqlite" -readonly "$outbox" ".backup $stage/backup/outbox.sqlite3"
"$sqlite" -readonly "$matches" ".backup $stage/backup/matches.sqlite3"
"$sqlite" -readonly -json "$source" 'SELECT (SELECT count(*) FROM fix) AS gps_records,(SELECT count(*) FROM uwb_range) AS uwb_records,(SELECT max(rowid) FROM fix) AS last_gps_row' > "$stage/backup/recorder-final.json"
sha256sum "$source" "$outbox" "$matches" > "$stage/backup/sqlite-sha256-before.txt"
cp "$candidate/jetstream/build/argos-sensor-stream" "$HOME/argos-pi/jetstream/build/argos-sensor-stream.new"
mv "$HOME/argos-pi/jetstream/build/argos-sensor-stream.new" "$HOME/argos-pi/jetstream/build/argos-sensor-stream"
cp "$candidate/cli/build/argosctl" "$HOME/argos-pi/cli/build/argosctl.new"
mv "$HOME/argos-pi/cli/build/argosctl.new" "$HOME/argos-pi/cli/build/argosctl"
tar -xzf "$stage/deployed-source.tar.gz" -C "$HOME/argos-pi"
cp "$HOME/argos-pi/config/systemd/argos-gps-jetstream.service" "$HOME/.config/systemd/user/argos-gps-jetstream.service"
cp "$HOME/argos-pi/config/direct-stream.env.example" "$HOME/.config/argos/direct-stream.env"
printf 'direct-jetstream
' > "$HOME/argos-pi/config/direct-jetstream"
systemctl --user daemon-reload
systemctl --user enable --now argos-gps-jetstream.service
sleep 3
systemctl --user is-active argos-gps-jetstream.service
cat /run/user/1000/argos-stream/status.json
trap - EXIT
