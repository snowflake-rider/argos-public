#!/bin/sh
# Run only after both Beszel agents have delivered fresh samples to the hub.
set -eu
[ "$(id -u)" -eq 0 ]
systemctl is-active --quiet beszel-agent.service
if [ "$(systemctl show alloy.service -p LoadState --value)" = not-found ]; then
  printf 'Alloy is not installed\n'
  exit 0
fi
umask 077
install -d -m 700 /var/backups/argos-alloy
alloy_stamp=$(TZ=Asia/Seoul date +%Y%m%d-%H%M%S)
alloy_backup=$(mktemp -d "/var/backups/argos-alloy/beszel-migration-${alloy_stamp}-XXXXXX")
systemctl show alloy.service -p ActiveState -p SubState -p UnitFileState > "$alloy_backup/service-before.txt"
for config in etc/alloy etc/default/alloy etc/systemd/system/alloy.service.d home/pi/argos-monitoring/alloy; do
  if [ -e "/$config" ]; then printf '%s\n' "$config"; fi
done > "$alloy_backup/files.txt"
tar -czf "$alloy_backup/config.tar.gz" -C / -T "$alloy_backup/files.txt"
tar -dzf "$alloy_backup/config.tar.gz" -C /
sha256sum "$alloy_backup/config.tar.gz" > "$alloy_backup/SHA256SUMS"
systemctl disable --now alloy.service
[ "$(systemctl is-active alloy.service)" = inactive ]
[ "$(systemctl is-enabled alloy.service)" = disabled ]
printf 'Alloy stopped and disabled. Verified recovery archive: %s/config.tar.gz\n' "$alloy_backup"
