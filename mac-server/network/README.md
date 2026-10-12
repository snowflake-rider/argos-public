# Tailscale ingress tunnel

This is the Mac launchd template for the existing pi0805 deployment. Tailscale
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
-p PID -iTCP`. It must connect to the Pi's Tailscale address. Compare source
`fix` row IDs, the publisher's outbox checkpoint, and fresh consumer database
commits as described in `../../argos-pi/docs/TAILSCALE.md`.

These files only manage the network tunnel. The master broker/consumer source
directory was absent from this workspace during the 2026-10-11 cleanup; the
existing Docker services were preserved, not recreated.
