# STM32 latest GPS reads

For the active board and its start/stop CLI, read the workspace
[STM32 operations guide](../../STM32.md). The connected ESP-01/NUCLEO polls the
Mac reverse-geocoding service on port 8768 every ten seconds; that service
reads the latest-GPS endpoints below over Mac loopback. The old TCP bridge on
8769 has been removed. The HTTPS interface below is available to clients with
compatible TLS support; it is not the active board's direct connection.

Use HTTPS GET on port **443**:

| User | URL |
|---|---|
| 1 | `https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=1` |
| 2 | `https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=2` |

The STM32's network interface needs internet access and TLS with certificate
validation. Use the hostname for DNS and TLS SNI. This public Funnel address
does not require a Tailscale client on the STM32.

Send these headers, replacing the token placeholder with the existing API token:

```http
GET /v1/gps/latest?user_id=1 HTTP/1.1
Host: argos-web-api.example-tailnet.ts.net
Authorization: Bearer <ARGOS_API_TOKEN>
Accept: application/json
Connection: close

```

For user 2, change only `user_id=1` to `user_id=2`. Provision the value of
`ARGOS_API_TOKEN` from `~/.config/argos/api/api.env` on the Mac into the device's
private configuration. This is the same shared read token used by the existing
API, with access to both users. Keep it out of URLs, source control, and logs.

To test from a terminal where `ARGOS_API_TOKEN` is already set:

```sh
curl --fail-with-body \
  -H "Authorization: Bearer $ARGOS_API_TOKEN" \
  -H 'Accept: application/json' \
  'https://argos-web-api.example-tailnet.ts.net/v1/gps/latest?user_id=1'
```

Poll each required user about once per second. Coordinates are in
`point.latitude_deg` and `point.longitude_deg`; speed is `point.speed_kmh`.
`point.recorded_at` is receiver time in UTC, and `point.received_at` is server
receipt time. `age_seconds` is based only on receiver time.

Use the coordinates as current only when `has_fix` is true and `stale` is false.
Samples at least 10 seconds old, with unknown receiver time, or with future
receiver time are marked stale. Missing coordinates and missing timestamps stay
null; a genuine zero stays zero. The endpoint selects the newest sample across
sessions by measurement time, or receipt time when measurement time is missing.

A registered user with no GPS points still returns HTTP 200:

```json
{
  "user_id": 2,
  "point": null,
  "has_fix": false,
  "age_seconds": null,
  "stale": true
}
```

Handle `point: null` as no GPS data. HTTP 401 means a missing/wrong token; 400
means invalid parameters; 404 means an unknown user; 503 means retry after the
response's `Retry-After` delay (currently 5 seconds). A failed request must not
refresh the age of a cached position.

The Mac, Docker, PostgreSQL, API, and Tailscale container must remain running.
The full contract is in [README.md](README.md) and [openapi.json](openapi.json).

## Official Korean addresses

The latest endpoint also returns `address`. When its `status` is `nearby`,
`road_address` contains the full official address and `display_address` contains
the compact road name/building number. `distance_m` is distance to the nearest
entrance, limited to 100 meters; show `근처` to identify this approximate match.
Source month and SHA-256 identify the official imported data. Preserve the
GPS stale/fix state. `not_loaded`, `no_match`, `no_fix`, and `no_data` return
no address text. The LAN bridge handles this and emits bounded UTF-8 messages.
