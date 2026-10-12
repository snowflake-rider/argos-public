#!/bin/sh
# Invoked over SSH by the Mac setup helper; no credentials in command arguments.
set -eu
[ "$(id -u)" -eq 0 ]
stage=${1:?Staging directory required}
[ "$stage" = /home/pi/.cache/argos-beszel-install ]
cd "$stage"
printf '%s  %s\n' \
  82804205a370a790679e836c3c3d658bc804205517e1c3f676dba9fad064ade5 \
  beszel-agent_linux_arm64.tar.gz | sha256sum -c -
if ! id beszel >/dev/null 2>&1; then
  useradd --system --user-group --home-dir /var/lib/beszel-agent --shell /usr/sbin/nologin beszel
fi
install -d -m 755 /opt/beszel-agent/0.21.0
tar -xzf beszel-agent_linux_arm64.tar.gz beszel-agent LICENSE
install -o root -g root -m 755 beszel-agent /opt/beszel-agent/0.21.0/beszel-agent.new
mv -f /opt/beszel-agent/0.21.0/beszel-agent.new /opt/beszel-agent/0.21.0/beszel-agent
install -o root -g root -m 644 LICENSE /opt/beszel-agent/0.21.0/LICENSE
ln -sfn /opt/beszel-agent/0.21.0/beszel-agent /usr/local/bin/beszel-agent
install -d -m 700 /etc/beszel-agent
install -m 600 agent.env /etc/beszel-agent/agent.env
install -m 644 beszel-agent.service /etc/systemd/system/beszel-agent.service
systemd-analyze verify /etc/systemd/system/beszel-agent.service
systemctl daemon-reload
systemctl enable beszel-agent.service
systemctl restart beszel-agent.service
systemctl is-active beszel-agent.service
/usr/local/bin/beszel-agent --version
