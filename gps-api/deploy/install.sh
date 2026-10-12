#!/bin/sh
# Run on the Pi as the user that runs the Argos sensor services. No sudo needed.
set -eu
argos_root=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
argos_install="$HOME/.local/share/argos-gps/app"
argos_config="$HOME/.config/argos-gps"
mkdir -p "$argos_install/gps-api" "$argos_config" "$HOME/.config/systemd/user"
cp -R "$argos_root/gps-api/argos_gps" "$argos_install/gps-api/"
if [ ! -f "$argos_config/api-token" ]; then
    (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$argos_config/api-token")
fi
chmod 600 "$argos_config/api-token"
if [ ! -f "$argos_config/service.env" ]; then
    cat > "$argos_config/service.env" <<'ENV'
ARGOS_BIND=0.0.0.0
ENV
fi
cat > "$HOME/.config/systemd/user/argos-gps-api.service" <<'UNIT'
[Unit]
Description=Argos Pi API for the rider phone (team sharing and sensor status)
After=network.target

[Service]
Type=simple
WorkingDirectory=%h/.local/share/argos-gps/app/gps-api
EnvironmentFile=%h/.config/argos-gps/service.env
ExecStart=/usr/bin/python3 -m argos_gps --host ${ARGOS_BIND} --port 8766 --token-file %h/.config/argos-gps/api-token
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable argos-gps-api.service
systemctl --user restart argos-gps-api.service
printf '%s\n' 'Argos GPS API installed on port 8766.' 'Token is in ~/.config/argos-gps/api-token; enter it in the iPhone app.'
