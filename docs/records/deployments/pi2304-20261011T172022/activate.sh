#!/usr/bin/env bash
# Run on pi2304 through SSH, after validate-candidate.sh has passed.
set -euo pipefail
umask 077
stage=/home/pi/.local/state/argos-deployments/pi2304-20261011T172022/candidate
backup=/home/pi/.local/share/argos-backups/pi2304-20261011T172022
project=/home/pi/argos-pi
units=/home/pi/.config/systemd/user
source_db=/home/pi/.local/state/argos-gps/gps.db
outbox=/home/pi/.local/share/argos-jetstream/outbox.sqlite3
sqlite="$stage/validation/sqlite3"
override="$units/gps-sensor-gpsd.service.d/90-pi2304-deployment.conf"

test "$(hostname)" = pi2304
test ! -e "$backup"
test ! -e "$override"
test ! -e "$units/argos-gps-live.service"
test ! -e "$units/argos-gps-live.service.d"
test ! -e "$project/src/gps.db"
test ! -L "$project/src/gps.db"
test -f "$source_db"
test -f "$outbox"
test "$(awk -F= '$1=="ARGOS_RIDER_ID" {print $2}' /home/pi/.config/argos/jetstream.env)" = 2
cd "$stage"
sha256sum -c validation/SHA256SUMS > validation/pre-activation-checksums.log

mkdir -p "$backup"
tar -czf "$backup/argos-pi-before.tar.gz" -C /home/pi argos-pi
tar -czf "$backup/user-units-before.tar.gz" -C "$units" .
cp -p /home/pi/.config/argos/jetstream.env "$backup/jetstream.env"
cp -p "$project/jetstream/build/argos-gps-jetstream" "$backup/argos-gps-jetstream.before"
systemctl --user show gps-sensor-gpsd argos-gps-jetstream argos-gpsd argos-rear-radar \
  -p Id -p ActiveState -p UnitFileState -p MainPID > "$backup/services-before.txt"
stat -c '%d:%i' "$source_db" > "$backup/source-identity-before.txt"
stat -c '%d:%i' "$outbox" > "$backup/outbox-identity-before.txt"

rollback() {
  result=$?
  trap - ERR
  set +e
  systemctl --user disable --now argos-gps-live.service
  systemctl --user stop gps-sensor-gpsd.service argos-gps-jetstream.service
  test ! -f "$override" || mv "$override" "$backup/failed-recorder-override.conf"
  test ! -f "$units/argos-gps-live.service" || mv "$units/argos-gps-live.service" "$backup/failed-live.service"
  test ! -d "$units/argos-gps-live.service.d" || mv "$units/argos-gps-live.service.d" "$backup/failed-live.service.d"
  cp -p "$backup/argos-gps-jetstream.before" "$project/jetstream/build/argos-gps-jetstream.rollback"
  mv -f "$project/jetstream/build/argos-gps-jetstream.rollback" "$project/jetstream/build/argos-gps-jetstream"
  systemctl --user daemon-reload
  systemctl --user start gps-sensor-gpsd.service argos-gps-jetstream.service
  printf 'Activation failed; original service paths and publisher restored. Backup: %s\n' "$backup" >&2
  exit "$result"
}
trap rollback ERR

systemctl --user stop argos-gps-jetstream.service gps-sensor-gpsd.service
"$sqlite" -readonly "$source_db" ".backup '$backup/gps.db'"
"$sqlite" -readonly "$outbox" ".backup '$backup/outbox.sqlite3'"
test "$("$sqlite" -readonly "$backup/gps.db" 'PRAGMA quick_check;')" = ok
test "$("$sqlite" -readonly "$backup/outbox.sqlite3" 'PRAGMA quick_check;')" = ok
"$sqlite" -readonly -json "$source_db" 'SELECT count(*) AS rows,min(rowid) AS first_row,max(rowid) AS last_row FROM fix;' > "$backup/gps-before.json"
"$sqlite" -readonly -json "$outbox" 'SELECT last_row,pending_row FROM checkpoint;' > "$backup/outbox-before.json"
before_count=$("$sqlite" -readonly "$source_db" 'SELECT count(*) FROM fix;')
before_last=$("$sqlite" -readonly "$source_db" 'SELECT max(rowid) FROM fix;')

# Keep the existing database and its inode at the original pi2304 path.
# The symlink gives the inspection CLI its canonical read-only discovery path.
rsync -a --exclude /validation/ --exclude /src/gps.db "$stage/" "$project/"
ln -s "$source_db" "$project/src/gps.db"
mkdir -p "$(dirname "$override")" "$units/argos-gps-live.service.d"
cat > "$override" <<'UNIT'
[Service]
WorkingDirectory=%h/.local/state/argos-gps
ExecStart=
ExecStart=%h/argos-pi/src/build/linux/arm64/release/gps-recorder
UNIT
cp "$project/config/systemd/argos-gps-live.service" "$units/argos-gps-live.service"
cat > "$units/argos-gps-live.service.d/90-pi2304.conf" <<'UNIT'
[Service]
Environment=GPSD_DEVICE=/dev/ttyAMA3
UNIT

systemctl --user daemon-reload
systemctl --user start gps-sensor-gpsd.service argos-gps-jetstream.service
systemctl --user enable --now argos-gps-live.service
for attempt in {1..20}; do
  after_last=$("$sqlite" -readonly "$source_db" 'SELECT max(rowid) FROM fix;')
  if test "$after_last" -gt "$before_last"; then break; fi
  sleep 1
done
test "$after_last" -gt "$before_last"
test "$("$sqlite" -readonly "$source_db" 'SELECT count(*) FROM fix;')" -ge "$before_count"
systemctl --user is-active gps-sensor-gpsd.service argos-gps-jetstream.service argos-gps-live.service
test "$(stat -c '%d:%i' "$source_db")" = "$(cat "$backup/source-identity-before.txt")"
test "$(stat -c '%d:%i' "$outbox")" = "$(cat "$backup/outbox-identity-before.txt")"
cmp /home/pi/.config/argos/jetstream.env "$backup/jetstream.env"
cd "$project"
sha256sum -c "$stage/validation/SHA256SUMS" > "$backup/installed-checksums.log"
"$sqlite" -readonly -json "$source_db" 'SELECT count(*) AS rows,min(rowid) AS first_row,max(rowid) AS last_row FROM fix;' > "$backup/gps-after.json"
"$sqlite" -readonly -json "$outbox" 'SELECT last_row,pending_row FROM checkpoint;' > "$backup/outbox-after.json"
systemctl --user show gps-sensor-gpsd argos-gps-jetstream argos-gps-live argos-gpsd argos-rear-radar \
  -p Id -p ActiveState -p UnitFileState -p MainPID -p NRestarts > "$backup/services-after.txt"
trap - ERR
printf 'Activated pi0805 sensor snapshot on pi2304. GPS row %s -> %s; source/outbox identities preserved.\nBackup: %s\n' "$before_last" "$after_last" "$backup"
cat "$backup/services-after.txt"
