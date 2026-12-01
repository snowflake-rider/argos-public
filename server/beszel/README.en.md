# Beszel for the Argos Pis

[한국어](README.md) · **English**

Beszel **0.21.0** monitors `pi0805`, `pi2304` and `pi2305` from the Mac. Installed
on 2026-10-11 (KST), with pi2305 added on 2026-10-12, using the official Darwin
ARM64 hub and Linux ARM64 agents.
Release SHA-256 checksums are pinned in `setup.py` and checked before installation.

Open **http://127.0.0.1:8090/** on this Mac and sign in as `admin@argos.local`.
The dashboard password is stored outside Dropbox in
`~/.config/argos/beszel/admin-password` (0600). Copy it without printing it:

```sh
pbcopy < ~/.config/argos/beszel/admin-password
```

The separate PocketBase maintenance credential remains in `superuser-password`
in the same private directory. Agent pairing tokens also stay there and in
root-owned `/etc/beszel-agent/agent.env` files on the Pis. Do not publish them.

## Deployment

| Component | Location / connection |
| --- | --- |
| Mac dashboard | `127.0.0.1:8090`, current user's `com.argos.beszel` LaunchAgent |
| Mac binary | `~/.local/share/argos/beszel/bin/beszel` |
| Mac database and SSH identity | `~/.local/share/argos/beszel/data/` |
| Mac logs | `~/.local/share/argos/beszel/logs/` |
| pi0805 agent | `100.64.10.1:45876`, Tailscale only |
| pi2304 agent | `100.64.10.2:45876`, Tailscale only |
| pi2305 agent | `100.64.10.3:45876`, Tailscale only; no attached sensors |
| Pi service | `beszel-agent.service`, enabled at boot, user `beszel` |
| Pi binary | `/opt/beszel-agent/0.21.0/beszel-agent` via `/usr/local/bin/beszel-agent` |
| Pi local state | `/var/lib/beszel-agent/` |

The Mac connects to each agent over Beszel's authenticated SSH transport through
the existing Tailscale network. Agents bind only to their Tailscale addresses.
The dashboard is available on the Mac's loopback interface. No new Tailscale
Serve endpoint, public endpoint, or VPN client is installed.

The hub starts when this Mac user logs in and is kept alive by launchd. Keep the
Mac awake and connected to Tailscale for continuous collection. All three agents
start at boot and restart on failure. No reboot was needed or tested.

## What is monitored

CPU, RAM, disk space and I/O, network traffic, temperatures, uptime, Wi-Fi signal,
and system services. The overview temperature explicitly uses `cpu_thermal` so
pi0805's RP1 sensor is not mistaken for CPU temperature. History is recorded at
one-minute intervals; detail views also support live updates.

The native agents can read recent system-service journal entries. Beszel 0.21.0
uses the system service manager; Argos's **user** services and sensor freshness
still need `argosctl`. An online Beszel node does not prove a GPS fix, fresh UWB
or radar measurements, or a PostgreSQL commit. Beszel does not replace the
existing PostgreSQL receipt dashboards or retain a central archive of all logs.
External notification delivery has not been configured.

## Operations

From the Argos workspace:

```sh
python3 server/beszel/setup.py status
launchctl print gui/$(id -u)/com.argos.beszel
ssh pi0805 systemctl status beszel-agent.service --no-pager
ssh pi2304 systemctl status beszel-agent.service --no-pager
ssh pi2305 systemctl status beszel-agent.service --no-pager
```

To register or reprovision one Pi, select it explicitly. Registration uses the
running hub; agent installation restarts only the selected Pi's Beszel service:

```sh
python3 server/beszel/setup.py register --host pi2305
python3 server/beszel/setup.py agents --host pi2305
```

Without `--host`, `register` and `agents` select all configured Pis. A full hub
installation restarts the Mac hub, and the following agent command restarts
monitoring on every Pi:

```sh
python3 server/beszel/setup.py hub
python3 server/beszel/setup.py agents
```

The Mac helper uses the existing SSH aliases and retained sudo credentials from
the workspace instructions. The owner confirmed pi2305 uses pi0805's retained
login. It passes credentials on stdin, never in command
arguments. Deployment orchestration runs on the Mac; no Python runtime is
installed or run on the Pis by this setup.

For a hub recovery backup, stop its LaunchAgent and copy the complete private
`data/` directory together with the private credential directory, then bootstrap
the LaunchAgent again. The database and its SSH identity must be preserved
together so existing agent registrations remain valid.

## Grafana Alloy (retired)

Beszel replaced Grafana Alloy on pi0805 on 2026-10-11 (pi2304 never had it).
The Alloy package was removed afterwards, and its remaining settings
(`/etc/alloy`, `/var/lib/alloy`, the `alloy.service.d` drop-in and the Grafana
apt source) were deleted on 2026-10-12. A root-only copy of the configuration is
still on pi0805 at
`/var/backups/argos-alloy/beszel-migration-20261011-224430-v9Xm8B/config.tar.gz`;
bringing the old collection back means reinstalling Alloy and restoring that copy.
The one-time script that did this is kept in
[../../docs/records/beszel/](../../docs/records/beszel/retire-alloy-20261011.sh); do not rerun it.
The Mac's Grafana Cloud PDC service is separate and still in use.

## Verification

The original two nodes reported `up`, agent version `0.21.0`, and consecutive stored samples
with CPU, memory, disk, network and temperature measurements. The dashboard login
and both node cards were checked in the browser. Agents were enabled and active,
with no automatic service restarts reported. Recent system-service journal
entries were successfully read through Beszel for both Pis. Existing GPS
recording/publishing and LoRa activity continued. See
[validation-20261011.json](../../docs/records/beszel/validation-20261011.json) for the
final checks and existing sensor-state limitations.

On 2026-10-12 pi2305 was added with the same pinned agent and systemd unit.
Its registration uses a separate pairing token and its own Tailscale address.
All three nodes reported `up` with consecutive one-minute samples. pi2305's
agent was enabled and active with zero automatic restarts; its sample included
CPU, memory, disk, network and CPU temperature (46.3 °C).
The Mac hub and existing agents were left running. The new Pi's Argos GPSD and
stream user services remain disabled because no sensors or rider identity are
configured. See
[validation-pi2305-20261012.json](../../docs/records/beszel/validation-pi2305-20261012.json)
for the enrollment and metric checks.

Sources: [Beszel guide](https://beszel.dev/guide/what-is-beszel),
[system services](https://beszel.dev/guide/systemd),
[pinned release](https://github.com/henrygd/beszel/releases/tag/v0.21.0).
