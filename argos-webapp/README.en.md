# Argos Webapp

[한국어](README.md) · **English**

A responsive Argos showcase with Google sign-in and a bicycle route planner,
built with React, TypeScript, Vite, Tailwind CSS, shadcn/ui, and React Leaflet.

This prototype keeps the iOS welcome screen before Google sign-in. Google Identity
Services opens the account picker; the server verifies the ID token before
creating an encrypted HttpOnly session cookie. Signed-in users open Routes.

The floating navigation has five views: Home, Routes, Record, Profile, and
Settings. Routes keeps its map, coordinates, and planning state when switching
tabs. URL hashes preserve the selected tab on reload and support browser Back.
Home and Record share the same live GPS subscription as the map. Profile shows
the signed-in account and its assigned device; Settings includes the data
connection, fresh sensor indicators, UWB range, and sign-out. Record is a map
with Start recording and Stop & save; it has no route planning controls.

## Team profiles and live GPS

Profile displays `rider1@example.com` as **KHS** and `rider2@example.com` as
**LJH**. Both belong to Argos Team. Each sees the other rider's profile, assigned
Pi, GPS status, and current coordinates. Routes and Record show the teammate's
named marker; the people button locates it. Teammate points do not enter the
signed-in rider's recording.

`GET /api/team` polls once per second while visible and proxies `/v1/team` on the
Mac. The server accepts only these two verified Google accounts, checks both
active database/device assignments on every request, and returns only the fixed
partner's current GPS. There are no caller-selected rider parameters. Missing or
inactive partners have no GPS; stale/no-fix/offline readings and failed requests
hide the marker. A fix expires after five seconds, including request travel time.
The existing live NATS feeds supply both Pis; no additional Pi publisher is needed.

Record labels both riders' GPS markers by name. Its teammate card shows the
partner's name, adding live distance only when a fresh UWB range is available,
including when GPS has no satellite fix. When UWB is unavailable, only the
partner's name is shown; GPS positions are not used to estimate distance and
expired ranges are never retained. The people button fits both riders on the map
when both have positions.

## Ride recording and combined map

Routes and Record combine blue measured GPS points and the green OSRM estimated
road path. Planned directions in Routes are a separate dashed purple line.
The estimates retain their inferred position/time labels and never replace the
raw readings. No-fix samples and rejected matches do not manufacture a path.

`GET /api/ride` restores the registered rider's latest ride and incrementally
loads its raw and matched points. Before the first ride, it previews the last
five minutes. `POST /api/ride` accepts `{action: "start"|"stop", id: UUID}` with
same-origin and Google-session checks. Repeated Start/Stop requests are
idempotent, and simultaneous starts share one active ride. The Mac stores ride
boundaries in `web_recording.rides` and reads existing `app.gps_points` and
`app.matched_gps_points`; it does not alter the Pi recorder or publish fake GPS.
The existing Pi matcher uses the Mac OSRM engine and publishes its timestamped
estimates through JetStream into PostgreSQL. Raw/estimate arrival times may differ.

The phone polls while visible. Switching tabs, refreshing, locking the phone,
or an expired Google session does not stop the Pi's ingestion or lose the saved
ride boundary. Reopen Record (sign in again if needed) to stop the ride. The Mac,
Pi, and their network connection must be available; rides are limited to 12 hours.
Latest ride restoration is implemented; a browseable past-rides library is not.

## Sensor readings

`GET /api/sensors` shows only the verified user's assigned Pi. A Mac launch agent
runs the native read-only `argosctl status` command via SSH over Tailscale and
exposes sanitized results through the same authenticated API. The browser never
runs shell commands or opens SPI/UART ports. Green means a recent reading; red
means stale/unavailable. GPS can report fresh no-fix readings while indoors.
UWB is the physical range to the paired rider, independent of GPS. Its 8-second
expiry matches the iPhone feature and allows the recorder's 5-second commit cycle.
Rear radar expires after 2 seconds. LoRa stays red while it is not reporting.
The bridge and deployment steps are documented in `../mac-server/api/README.md`.

## Run locally

```sh
npm install
cp .env.example .env.local
npm run dev
```

Set `GOOGLE_CLIENT_ID` in `.env.local` to a Google OAuth **Web application** client
ID, then restart the server. The existing Argos iOS client cannot be used here.
No Google client secret is required.

In [Google Auth Platform → Clients](https://console.cloud.google.com/auth/clients),
add these Authorized JavaScript origins:

- `http://localhost`
- `http://localhost:5173`
- `http://127.0.0.1:5173`
- Your exact deployed HTTPS origin when available (no trailing slash or path).

Use the same Google Cloud project as Argos iOS. Supported Chrome versions use
Google's browser-managed FedCM button flow; other browsers use the popup flow.
Neither requires a redirect URI. Without a client ID, sign-in remains
unavailable and no local/demo identity is created.

## Vercel

The Vite frontend builds to `dist/`; `api/auth/[action].js` serves the authentication
endpoints as a Vercel Function. Set these Vercel environment variables:

- `GOOGLE_CLIENT_ID`: the Web application client ID.
- `SESSION_SECRET`: a random secret of at least 32 characters, stored as a Secret.
- `APP_ORIGIN`: the stable HTTPS URL registered with Google. If omitted, the
  Vercel production domain is used via `VERCEL_PROJECT_PRODUCTION_URL`.

Use different session secrets for Preview and Production. Sign-in works only on
origins registered with Google; a new preview URL is not automatically allowed.
Never put the session secret in a `VITE_` variable or commit `.env.local`.

Sessions work across Vercel instances, survive refreshes, and expire within one
hour or when the verified Google token expires, whichever comes first. Sign-out
clears this browser's cookie. This stateless prototype does not provide remote
session revocation; add a shared session store before requiring that behavior.
Google ID tokens are never kept in browser storage or saved in the session.

## Database connection

The web backend connects to the existing read-only Argos API through Tailscale
Funnel. PostgreSQL stays on the private Docker network.

```text
Browser → Vercel Function → HTTPS Funnel → Argos API → PostgreSQL
```

Set these **server-only** Vercel production environment variables, then redeploy:

- `ARGOS_API_BASE_URL`: `https://argos-web-api.example-tailnet.ts.net`
- `ARGOS_API_TOKEN`: the existing reader API token, stored as a Sensitive variable.

Never put the token in a `VITE_` variable, frontend source, Git, or a URL. Local
API secrets belong outside Dropbox, under `~/.config/argos/webapp/api.env`
(mode `0600`). To develop with that connection:

```sh
node --env-file-if-exists=.env.local --env-file="$HOME/.config/argos/webapp/api.env" server/index.mjs --dev
```

`GET /api/data/status` requires a valid Google session. It performs a bounded,
authenticated database read and returns only `{ "connected": true }`. Signed-out
requests receive `401`; an unavailable API or database returns `503`. API errors,
credentials, and rider records never appear in this response. Requests time out
after eight seconds and do not follow redirects.

Vercel serves this through the fixed `api/data/status.js` route. Keep it static:
dynamic route parameters are included in Vercel's query object and would be
rejected by the endpoint's query validation.

Live GPS now uses the verified Google email to look up an active registered rider
and the assigned Pi in `public.users`. The browser cannot supply a rider ID.
Historical GPS endpoints remain server-only.

The Mac, Docker, and the API/Tailscale/PostgreSQL containers must remain running.
Funnel configuration and restart instructions are in the sibling
`mac-server/api/TAILSCALE.md`.

## Bicycle route planner

The initial route follows the supplied OSRM example near Ilsan Lake Park:
`37.650984, 126.770795` → `37.657503, 126.766874`. Riders can drag A/B, pick on
the map, enter latitude/longitude, reverse the route, and select a turn to zoom
to it. Distance, time, geometry, and instructions come from the existing bicycle
graph in the **Mac OSRM Docker container**. There is no public routing-service fallback.

```text
Browser → /api/route on Vercel → authenticated HTTPS Funnel → Mac Argos API
  → Mac OSRM on 127.0.0.1:15000 (Docker port 5000)
```

`GET /api/route` requires a valid Google session and exactly four query parameters:
`origin_lat`, `origin_lon`, `destination_lat`, `destination_lon`. Vercel forwards
only validated coordinates to the fixed `/v1/route` endpoint, with the existing
server-only token. Responses are bounded to 4 MB; upstream redirects are rejected.
The Mac API allows two simultaneous calculations, a 12-second engine timeout, and
100 m maximum endpoint snapping. Unroutable points return 422; an unavailable
Mac engine returns a visible retryable error. Previous/in-flight routes are cleared
or discarded when locations change.

The API container uses `ARGOS_OSRM_URL=http://host.docker.internal:15000`
(OrbStack). Keep the Mac and Docker online for route calculation.
Changing the profile text in an OSRM URL does not turn a bicycle graph into a
car or walking graph, so this version deliberately offers cycling only.

Route planning works without satellite lock. Live position uses measured Pi GPS
independently of OSRM, so moving the dot does not recalculate the route.
Street tiles come from OpenStreetMap with visible attribution, normal browser
caching/referrers, and no offline tile prefetch. No public geocoder is used.

The phone layout targets iPhone 15 Pro Max (430 × 932 CSS pixels) and iPhone 14
Pro (393 × 852), with a full-height map, floating controls, a route summary, and
a persistent five-tab dock. This is a mobile-only app, capped at 480 CSS pixels;
Plan always opens a scrollable bottom panel. Coordinate entry, directions, and GPS status
remain available there. Touch targets, 16 px inputs, and safe-area padding keep
the controls usable around Safari's browser chrome and the iPhone home indicator.

## Live Pi position

The Routes map refreshes `GET /api/gps/live` once per second while the browser
is visible. Requests never overlap, time out after five seconds, and stop on
expired or unauthorized sessions. Freshness expires locally even during a
pending request. A valid fix shows a separate live marker; **Follow my Pi**
centers the map. Dragging the map or planning/fitting a route stops following.
No-fix, waiting, offline and stale states contain no position marker.

```text
Pi GPSD → gps.live over hotspot/Tailscale → Mac NATS → Mac API latest cache
  → authenticated HTTPS Funnel → Vercel session proxy → map (1-second polling)
```

The Mac API checks `public.users.userid` against the verified Google email and
requires `user_active = true`. Rider 1 / `pi0805` and rider 2 / `pi2304` receive
only their assigned feed. It subscribes to the two existing `.gps.live` subjects
with a dedicated subscribe-only broker role, without consuming or modifying
historical messages. Run `python3 setup-live-gps.py` from `mac-server/api` once
and rebuild its Compose stack (including the existing Tailscale overlay).
Credentials are written only to `~/.config/argos/api/gps.env`.

Reports and fix timestamps must be fresh (under five seconds); synthetic,
inferred, invalid, mismatched-rider and out-of-order reports are rejected.
The Pi must have satellite lock to show a dot. Indoors, fresh no-fix reports
still update the last-report time. The phone hotspot provides network access;
this feature does not use the phone's GPS or promise iOS background tracking.

## Check and build

```sh
npm run lint
npm test
npm run build
npm start
```

`npm start` previews the built frontend with the same authentication endpoints.
Tests cover session verification, nonce and origin checks, expiration, tampered
cookies, cross-instance restoration, sign-out, route authorization, coordinate
validation, response limits, and unavailable engines. A real Google account flow
still needs the configured Web client and an interactive account selection.

The globe artwork is copied from the Argos iOS app's `WelcomeBackground` asset.

### Design-system lint configuration

`@shadcn/lint` is registered in the TypeScript/TSX block of `eslint.config.js`.
Run it through the existing `npm run lint` command. No shadcn rules are enabled
yet; the existing ESLint rules and parser are preserved. Add chosen `shadcn/*`
rules to that block's `rules` object when defining the design-system policy.
Components and the Tailwind v4 theme are discovered through `components.json`.

See the [available rules](https://github.com/shadcn-ui/lint/blob/main/README.md#rules)
and [configuration examples](https://github.com/shadcn-ui/lint/blob/main/README.md#settings).
