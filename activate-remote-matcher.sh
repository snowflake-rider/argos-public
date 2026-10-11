#!/usr/bin/env bash
# Execute on the target Pi through SSH. Host orchestration remains on the Mac.
set -euo pipefail
umask 077
migration=$1
case "$(hostname)" in pi0805|pi2304) ;; *) exit 2;; esac
case "$migration" in shared-mac-[0-9]*T[0-9]*) ;; *) exit 2;; esac
stage="$HOME/.local/state/argos-osrm-validation/$migration"
backup="$HOME/.local/share/argos-backups/osrm-to-mac/$migration"
units="$HOME/.config/systemd/user"
state="$HOME/.local/share/argos-gps-matcher/matches.sqlite3"
manifest="$HOME/.local/share/argos-gps/osrm/shared-mac/manifest.json"
sqlite="$stage/sqlite3"
test ! -e "$backup"
test -x "$sqlite"
test -f "$stage/argos-gps-matcher-remote.service"
curl --fail --silent --max-time 5 'http://127.0.0.1:15000/nearest/v1/bike/126.832,37.6584?number=1' > /dev/null
mkdir -p "$backup" "$(dirname "$manifest")"
if test -f "$units/argos-gps-matcher.service"; then cp -p "$units/argos-gps-matcher.service" "$backup/argos-gps-matcher.service"; fi
if test -f "$units/argos-osrm.service"; then cp -p "$units/argos-osrm.service" "$backup/argos-osrm.service"; fi
if test -f "$manifest"; then cp -p "$manifest" "$backup/manifest.json"; fi
systemctl --user show argos-gps-matcher argos-osrm gps-sensor-gpsd argos-gps-jetstream argos-gps-live -p Id -p ActiveState -p UnitFileState -p MainPID > "$backup/services-before.txt"
stat -Lc '%d:%i' "$HOME/argos-pi/src/gps.db" > "$backup/gps-identity.txt"
stat -Lc '%d:%i' "$HOME/.local/share/argos-jetstream/outbox.sqlite3" > "$backup/outbox-identity.txt"
rollback() {
  status=$?
  trap - ERR
  set +e
  systemctl --user stop argos-gps-matcher.service
  if test -f "$backup/argos-gps-matcher.service"; then
    cp -p "$backup/argos-gps-matcher.service" "$units/argos-gps-matcher.service"
    systemctl --user daemon-reload
    systemctl --user start argos-gps-matcher.service
  else
    systemctl --user disable argos-gps-matcher.service
    mv "$units/argos-gps-matcher.service" "$backup/failed-remote-matcher.service"
    systemctl --user daemon-reload
  fi
  printf 'Remote matcher activation failed; previous service restored. Backup: %s\n' "$backup" >&2
  exit "$status"
}
trap rollback ERR
if systemctl --user is-active --quiet argos-gps-matcher.service; then systemctl --user stop argos-gps-matcher.service; fi
if test -f "$state"; then
  "$sqlite" -readonly "$state" ".backup '$backup/matches.sqlite3'"
  stat -c '%d:%i' "$state" > "$backup/matcher-identity.txt"
  "$sqlite" -readonly -json "$state" 'SELECT * FROM checkpoint;' > "$backup/checkpoint-before.json"
fi
install -m 600 "$stage/manifest.json" "$manifest"
install -m 644 "$stage/argos-gps-matcher-remote.service" "$units/argos-gps-matcher.service"
systemctl --user daemon-reload
systemctl --user enable --now argos-gps-matcher.service
for attempt in {1..15}; do
  if test -f "$state" && "$sqlite" -readonly "$state" 'SELECT cursor FROM checkpoint;' > "$backup/checkpoint-after.txt" 2>/dev/null && test -s "$backup/checkpoint-after.txt"; then break; fi
  sleep 1
done
systemctl --user is-active --quiet argos-gps-matcher.service
test -s "$backup/checkpoint-after.txt"
if test -f "$backup/matcher-identity.txt"; then test "$(stat -c '%d:%i' "$state")" = "$(cat "$backup/matcher-identity.txt")"; fi
test "$(stat -Lc '%d:%i' "$HOME/argos-pi/src/gps.db")" = "$(cat "$backup/gps-identity.txt")"
test "$(stat -Lc '%d:%i' "$HOME/.local/share/argos-jetstream/outbox.sqlite3")" = "$(cat "$backup/outbox-identity.txt")"
systemctl --user show argos-gps-matcher -p ActiveState -p UnitFileState -p ExecStart -p Wants -p PartOf -p NRestarts
trap - ERR
printf 'Remote matcher active; backup: %s\n' "$backup"
