# Tailscale-only networking

Tailscale is the only supported private network for Argos devices. SSH adds
authentication and loopback port forwarding on that network; it is not a
second VPN. Do not open the NATS broker or recording adapter to the LAN or
public internet, or configure an alternate VPN fallback.

## GPS publishing path

```text
Pi recorder -> src/gps.db -> native C publisher + durable SQLite outbox
  -> Pi 127.0.0.1:14222 -> SSH over Tailscale -> Mac 127.0.0.1:4222
  -> NATS JetStream -> master consumer -> PostgreSQL commit
```

The Pi's private `~/.config/argos/jetstream.env` keeps
`NATS_URL=nats://127.0.0.1:14222` and the provisioned credentials. The C
publisher does not manage the VPN or SSH connection. The Mac user LaunchAgent
`com.argos.tailscale-ingest-tunnel` owns the reverse tunnel and reconnects
after a failure. Its source template and installation instructions are under
`mac-server/network/` in the parent workspace, outside the Pi package.

The existing pi0805 profile pins SSH to `pi0805.example-tailnet.ts.net` and retains
the existing `pi0805` SSH alias for user/key selection. It requires the known
host key and disables SSH proxy commands/jumps. Resolve device addresses from
`tailscale status` or `tailscale ip`; do not substitute a LAN address on failure.
Update the template for another Pi or tailnet before installing it.

Both endpoints need a running, authenticated Tailscale client. Tailnet policy
must allow the Mac to reach Pi TCP 22; existing SSH authorization must also
allow loopback remote forwarding. This setup leaves the broker and adapter
on Mac loopback. The tunnel also preserves Pi loopback 18091 to Mac loopback
8091 for the separately managed camera adapter.

## Verify delivery

On the Mac, inspect `launchctl print
"gui/$(id -u)/com.argos.tailscale-ingest-tunnel"`. Use `lsof -nP -a -p PID
-iTCP` with that agent's PID to verify its established SSH socket connects
the two Tailscale addresses, not a LAN endpoint. On the Pi:

```sh
tailscale status
ss -ltn | grep '127.0.0.1:14222'
systemctl --user is-active argos-gps-jetstream.service
sqlite3 ~/argos-pi/src/gps.db 'SELECT max(rowid), max(recorded_at_ms) FROM fix;'
sqlite3 ~/.local/share/argos-jetstream/outbox.sqlite3 \
  'SELECT last_row, pending_row FROM checkpoint;'
```

Repeat after the recorder's next commit, normally about one minute. The
checkpoint should advance toward the source maximum, with `pending_row`
empty after successful publishing. Finally verify fresh commits in the
master consumer and database. A broker ACK alone is not a database commit.
Do not print credentials or delete the outbox when troubleshooting.

On tunnel loss, the recorder continues locally and the publisher retains
pending data. Restore Tailscale/SSH/broker availability and let it resume;
do not reset source row IDs or replace either SQLite database.

## GPS API reads

The existing authenticated GPS API remains on TCP 8766. Tailnet clients use
`http://pi0805.example-tailnet.ts.net:8766` and the existing bearer token. The iPhone
must have Tailscale connected and its Pi endpoint configured to that name
or the Pi's current Tailscale IP. Grant only intended readers access to this
port; retain API authentication. The current legacy API binds all interfaces,
so its host firewall still matters. Changing its listener is separate from
the publisher tunnel and must preserve local callers.

## 2026-10-11 cleanup

The existing live GPS tunnel already used Tailscale; its old documentation and
agent name were stale. The renamed agent now pins the tailnet hostname rather
than relying on an SSH alias's destination. No publisher code, database,
credentials, or sensor settings were changed. Retired VPN firewall units on
pi0805 were already inactive/disabled, and no alternate VPN interface was
present. Removing their root-owned installed files requires administrator
access; they are not part of this source package.
