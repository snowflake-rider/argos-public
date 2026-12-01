# Tailscale ingest tunnels

[한국어](README.md) · **English**

One SSH tunnel per Pi carries its data to the Mac broker. This folder holds the
Mac launchd templates for pi0805 and pi2305 (Rider 2). Tailscale
must be connected on both machines. SSH uses the existing `pi0805` alias for
its user/key, but pins the destination to the Pi's verified Tailscale MagicDNS
name and disables SSH proxies. A Tailscale outage must not fall back to another
network. Review the hostname and alias before using this on another tailnet.

The Pi publisher still connects to `nats://127.0.0.1:14222`. SSH forwards it to
Mac loopback 4222.
Keep the broker bound to loopback. Keep NATS credentials private.

From this directory on the Mac, first verify the SSH key and host key:

```sh
ssh -o HostName=pi0805.example-tailnet.ts.net -o StrictHostKeyChecking=yes \
  -o ProxyCommand=none -o ProxyJump=none -o BatchMode=yes pi0805 true
```

Before installing, identify and stop any existing launchd tunnel owning these
same Pi ports. Preserve its plist outside `~/Library/LaunchAgents` for rollback;
do not run duplicate port owners. After stopping the previous tunnel:

```sh
agent="$HOME/Library/LaunchAgents/com.argos.tailscale-ingest-tunnel.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.config/argos/jetstream"
install -m 644 com.argos.tailscale-ingest-tunnel.plist "$agent"
plutil -insert StandardErrorPath -string "$HOME/.config/argos/jetstream/rider1-tunnel.log" "$agent"
plutil -insert StandardOutPath -string "$HOME/.config/argos/jetstream/rider1-tunnel.log" "$agent"
plutil -lint "$agent"
launchctl enable "gui/$(id -u)/com.argos.tailscale-ingest-tunnel"
launchctl bootstrap "gui/$(id -u)" "$agent"
```

When replacing this same agent, run `launchctl bootout
"gui/$(id -u)/com.argos.tailscale-ingest-tunnel"` before installing. Check the
new agent with `launchctl print` and inspect its SSH socket with `lsof -nP -a
-p PID -iTCP`. It must connect to the Pi's Tailscale address. Then confirm that
data arrives: `mac-server/argosctl/argosctl --host pi0805 status --json` shows
the Pi's publishing state, and new `app.gps_points` rows for the rider have a
fresh `received_at`. See `../../argos-pi/docs/TAILSCALE.md`.

## pi2305 (Rider 2)

Use `com.argos.pi2305-ingest-tunnel.plist` for Rider 2; it pins the existing
`pi2305` SSH alias to `pi2305.example-tailnet.ts.net` with strict host checking and
no proxies. Install using the same steps above with its own label and
`rider2-tunnel.log`.

The old `com.argos.pi2304-ingest-tunnel` was unloaded and its plist backed up
outside LaunchAgents on 2026-10-12. Rider 2's broker password was rotated and
the old credential was verified rejected before changing the database mapping.
Do not run both Rider 2 tunnels or restore the old publisher without a planned
rollback. The existing Rider 2 stream and consumer were drained and preserved.

| | pi0805 | pi2305 |
| --- | --- | --- |
| Label | `com.argos.tailscale-ingest-tunnel` | `com.argos.pi2305-ingest-tunnel` |
| SSH alias | `pi0805` | `pi2305` |
| Pinned host | `pi0805.example-tailnet.ts.net` | `pi2305.example-tailnet.ts.net` |
| Forwards | `14222` → Mac `4222` | the same |
| Log | `~/.config/argos/jetstream/rider1-tunnel.log` | `~/.config/argos/jetstream/rider2-tunnel.log` |

Each Pi's `argos-sensor-stream` connects to its own `127.0.0.1:14222`.

These files only manage the network tunnel. The broker and ingest are in
[../nats/](../nats/README.en.md); the start order for everything on the Mac is in
[../README.md](../README.en.md).
