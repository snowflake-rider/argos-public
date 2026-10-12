# Tailscale ingest tunnels

One SSH tunnel per Pi carries its data to the Mac broker. This folder holds the
Mac launchd template for pi0805; pi2304 is described at the end. Tailscale
must be connected on both machines. SSH uses the existing `pi0805` alias for
its user/key, but pins the destination to the Pi's verified Tailscale MagicDNS
name and disables SSH proxies. A Tailscale outage must not fall back to another
network. Review the hostname and alias before using this on another tailnet.

The Pi publisher still connects to `nats://127.0.0.1:14222`. SSH forwards it to
Mac loopback 4222. Port 18091 also forwards to the existing Mac video adapter
on loopback 8091; this does not start a camera or change sensor behavior.
Keep the broker and adapter bound to loopback. Keep NATS credentials private.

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

## pi2304 (rider 2)

pi2304 has its own agent, `com.argos.pi2304-ingest-tunnel`, installed at
`~/Library/LaunchAgents/com.argos.pi2304-ingest-tunnel.plist`. There is no
separate template: it is this one with three differences.

| | pi0805 | pi2304 |
| --- | --- | --- |
| Label | `com.argos.tailscale-ingest-tunnel` | `com.argos.pi2304-ingest-tunnel` |
| SSH destination | alias `pi0805`, pinned with `HostName=pi0805.example-tailnet.ts.net`, `StrictHostKeyChecking=yes`, no proxy | alias `pi2304` as configured in `~/.ssh/config` (no pinning options) |
| Forwards | `14222` → Mac `4222` (broker) and `18091` → Mac `8091` (video recorder) | `14222` → Mac `4222` only |
| Log | `~/.config/argos/jetstream/rider1-tunnel.log` | `~/.config/argos/jetstream/rider2-tunnel.log` |

Each Pi's `argos-sensor-stream` connects to its own `127.0.0.1:14222`.

These files only manage the network tunnel. The broker and ingest are in
[../nats/](../nats/README.md); the start order for everything on the Mac is in
[../README.md](../README.md).
