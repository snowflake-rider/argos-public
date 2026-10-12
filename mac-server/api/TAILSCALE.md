# iOS API HTTPS endpoint

The existing Tailscale service identity is `argos-web-api.example-tailnet.ts.net`.
The native iOS app connects directly to `https://argos-web-api.example-tailnet.ts.net`.
The service name is retained so existing device readers keep their endpoint.

The sidecar shares Caddy's network namespace and proxies HTTPS to port 8767.
Caddy forwards to two API replicas on the existing Docker network. Database
ports remain bound to Mac loopback. Userspace Tailscale state is persistent in
`tailscale-state`; preserve this volume and its private identity.

Funnel permits the HTTPS endpoint to be reached outside the tailnet. Session
requests require a verified native Google ID token. Internal GPS reads require
the existing private reader token. `/health` exposes only database health.
Keep TLS certificate validation enabled.

```sh
docker compose -f compose.yaml -f compose.tailscale.yaml --profile tailscale config --quiet
docker compose -f compose.yaml -f compose.tailscale.yaml exec tailscale tailscale status
docker compose -f compose.yaml -f compose.tailscale.yaml exec tailscale tailscale funnel status
curl --fail https://argos-web-api.example-tailnet.ts.net/health
```

When Caddy's network namespace changes, recreate only its sidecar using both
Compose files and `up -d --no-deps --force-recreate tailscale`. Keep the existing
node identity, accept-DNS setting and service tag. No re-enrollment is needed
for ordinary API updates.

To stop public access, set `AllowFunnel` to false in `tailscale/serve.json`.
To stop HTTPS entirely, stop only the sidecar; internal API/DB readers remain.
