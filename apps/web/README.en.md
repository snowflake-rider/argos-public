# Argos Webapp

[한국어](README.md) · **English**

A responsive Argos prototype with Google sign-in, live bicycle GPS and shared ride controls,
built with React, TypeScript, Vite, Tailwind CSS, shadcn/ui, and React Leaflet.

This prototype keeps the iOS welcome screen before Google sign-in. Google Identity
Services opens the account picker; the server verifies the ID token before
creating an encrypted HttpOnly session cookie. Signed-in users open Routes.

Routes and Record load their maps on first visit and keep their zoom and
position when you switch views. Only the visible map draws the ride trail.
Routes also keeps unfinished coordinate edits.
URL hashes preserve the selected view on reload and support browser Back.
Profile shows the signed-in account and its assigned device. Settings includes
sensor readings, a data connection check and sign-out.

The browser checks the current ride in every visible view so that a change
made on the iPhone or a pending web command can be confirmed. Other live
requests run only where the view uses them.

| View | Additional feeds |
| --- | --- |
| Home | Rider GPS |
| Routes and Record | Rider GPS, team GPS, sensors |
| Profile | Rider GPS, team GPS |
| Settings | Sensors |

When you switch views, the browser cancels unneeded feed requests and clears
their readings. A paused feed resumes with a fresh read when needed. Hiding
the browser tab pauses all four feeds.

## Team profiles and live GPS

| Profile | Verified Google account | Rider | Active Pi |
| --- | --- | --- | --- |
| KHS | `rider1@example.com` | 1 | `pi0805` |
| LJH | `rider2@example.com` | 2 | `pi2305` |

The web server selects the signed-in rider's display name during sign-in and
session restoration. The browser bundle contains no roster email addresses.

The browser polls `GET /api/gps/live` for the signed-in rider and `GET /api/team`
for their partner once per second while each feed is active. The server selects
the rider IDs and emails from this fixed pair. Neither endpoint accepts query
parameters.

The web proxy uses the [Mac API](../../server/api/README.en.md) reader token with
`/v1/gps/latest?user_id=N&source=pi`. Each request sends the **target** rider's
email in `X-Argos-User-Email` so the Mac can verify the active account and Pi
assignment. For a team request, the proxy checks the viewer with `HEAD` before
fetching the partner's position with `GET`. An inactive viewer gets `403`.
A missing or inactive partner has `gps: null`. The Mac's separate `/v1/team`
endpoint requires an iOS Google ID token.

The Mac selects the latest raw, non-synthetic measurement from the assigned Pi.
The browser shows a marker only while both the measurement and its receipt are
under five seconds old, including request travel time. Missing or future
timestamps, stale readings and failed requests hide the marker. A recent
no-fix report can still show the receipt time without a measurement timestamp.

**Follow my Pi** centers the map. The people button locates the teammate in
Routes and fits both riders in Record when both have positions. The distance
card requires a fresh UWB reading and never estimates range from GPS coordinates.

## Routes, recording and sensors

| Web endpoint | Mac endpoint | Server credential |
| --- | --- | --- |
| `GET /api/route` | `GET /v1/route` | `ARGOS_API_TOKEN` |
| `GET /api/sensors` | `GET /v1/sensors` | `ARGOS_API_TOKEN` |
| `GET` and `POST /api/ride` | `GET` and `POST /v1/ride` | `ARGOS_WEB_RIDE_TOKEN` |

All three endpoints require a valid Google session. For rides and sensors, the
web server sets `X-Argos-User-Email` and `X-Argos-Rider-Id` from the signed-in
rider's roster entry. The Mac checks the active account and Pi assignment.
The browser cannot select another rider, supply those headers to the Mac or
change the assigned device. Ride commands also require the allowed web origin.

### Keeping a tab on the right rider

After sign-in, `POST /api/auth/google` and `GET /api/auth/session` return two
headers. The web app requires both to open a rider's account.

- `X-Argos-Session-Version` is an opaque value. The same signed-in cookie
  produces the same value across tabs, polls and server instances. The app
  sends it on signed-in requests to its own server.
- `X-Argos-Session-Remaining-Ms` tells the browser when to check the session
  again, even if all rider endpoints have stopped polling. The app also
  checks on return to a tab or window and hides the map during verification.

**POST /api/ride requires `X-Argos-Session-Version`** in addition to the session cookie.
Older GET clients may omit it. The version cannot authenticate a request and
the web server never forwards it to the Mac.

A mismatched version returns `401` before contacting the Mac. The browser
clears the old rider's view, checks the current session once and discards
responses that belonged to the old account. An expired session returns to
sign-in. If a request failed despite an unchanged session, use **Try again**.
Commands are never replayed automatically after a session change.

### Using the controls

**Routes** uses the Mac's local OSRM bicycle graph. The server forwards only the
two coordinate pairs and accepts directions from `mac-osrm` or a compatible
older `pi0805` engine. If the graph cannot connect those points, choose two
locations closer to roads in South Korea. **Reverse** swaps the coordinates
currently in the form and preserves incomplete entries for correction.

Directions mark where to dismount and walk your bike and when to resume cycling.
The summary says **Includes walking** on mixed routes. **Travel mode unavailable**
means an older routing service omitted the mode. Check for walking sections
before relying on those directions.

**Record** shows the latest ride shared with iOS. Start sends a unique request
ID that can be retried safely. Stop and Finish send the displayed ride ID and
revision. If the ride changed elsewhere, the browser refreshes before allowing
another command. Use the iPhone to pause or resume. You can finish a paused ride
on the web. Elapsed time comes from the Mac and excludes pauses.
If a command reply is lost, a warning stays visible until the ride changes or
you try again. Retrying the same action uses the original request ID or revision.

The tab saves an unconfirmed command's session version, ride reference and
Start request ID (if applicable) in `sessionStorage`. It stores no credentials,
profile details or GPS points. After a reload the tab reads the current ride
and offers a manual retry only if the session, ride, status and revision still
match. If recording becomes unavailable before the Mac confirms a command,
the tab keeps the same retry reference through a reload. If browser storage
is blocked, retries work until the page reloads.

The map loads the assigned Pi's measured points and separate OSRM estimates in
pages. **Fit recorded ride** becomes available once all pages have loaded.
Both fit buttons use the map area between the status bar and the ride controls.
On short screens, scroll to see the rest of the controls if a warning expands the card.
You can still finish a ride during loading. A pause, a missing section or a
ride change cannot join two unrelated paths. Phone and synthetic points stay
off the web trail. Saved rides for rider 2 can still show data from the retired
`pi2304`. The iOS app retains full history.

**Settings → Sensor readings** shows GPS satellite counts directly from the Mac.
For the other readings, turn on **Share live sensors** in Argos Settings on the
iPhone, connect to the assigned Pi and keep the app active. The web panel
expires each reading independently, including time in transit. The server tracks
elapsed time for cached phone readings with a monotonic clock so that a system
clock correction cannot bring an expired reading back.

| Reading | Fresh for less than |
| --- | --- |
| GPS satellites | 5 seconds |
| UWB distance in metres | 8 seconds |
| Rear radar target count | 2 seconds |
| LoRa status | 15 seconds |

Missing endpoints on older Mac installations return `501` and stop requests
for the affected control until reload, even when switching views. A missing
or rejected ride credential also disables web recording.
A missing individual ride returns `404`. Older saved rides can require cursors
up to 4,608 characters. An expired cursor triggers a fresh read.
Temporary interruptions allow retries. The data check only confirms database access.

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

The web backend connects to the Argos API through Tailscale Funnel.
PostgreSQL stays on the private Docker network. Only the separate web ride
credential can control recording through this proxy.

```text
Browser → Vercel Function → HTTPS Funnel → Argos API → PostgreSQL
```

Set the **server-only** Vercel production environment variables before redeploying.

- Set `ARGOS_API_BASE_URL` to `https://argos-web-api.example-tailnet.ts.net`.
- Store the existing Mac reader token in `ARGOS_API_TOKEN` as a Sensitive variable.
- To enable Record, store the separate Mac `ARGOS_WEB_RIDE_TOKEN` as a Sensitive
  variable of the same name. Use at least 32 printable ASCII characters without
  spaces. Keep it distinct from both the reader token and the session secret.
  The web server never falls back to the reader token for rides.

Never put either token in a `VITE_` variable, frontend source, Git, or a URL. Local
API secrets belong outside Dropbox, under `~/.config/argos/webapp/api.env`
(mode `0600`). To develop with that connection:

```sh
node --env-file-if-exists=.env.local --env-file="$HOME/.config/argos/webapp/api.env" server/index.mjs --dev
```

`GET /api/data/status` requires a valid Google session. The server sends an
authenticated `HEAD /v1/gps/latest?user_id=1` and returns only
`{ "connected": true }` on success. No GPS body is requested. Signed-out requests
receive `401`. An unavailable API or database returns `503`. Requests time out
after eight seconds and do not follow redirects.

Vercel serves this through the fixed `api/data/status.js` route. Keep it static:
dynamic route parameters are included in Vercel's query object and would be
rejected by the endpoint's query validation.

The Mac, Docker, and the API/Tailscale/PostgreSQL containers must remain running.
See [Mac API deployment](../../server/api/README.en.md#deployment) for configuration.

## Map and controls

The map starts near Ilsan Lake Park. Riders can drag A/B, pick on the map,
enter latitude/longitude, and reverse the endpoints. GPS updates are independent
of route calculations. There is no public routing-service fallback.
Street tiles come from OpenStreetMap with visible attribution, normal browser
caching/referrers, and no offline tile prefetch. No public geocoder is used.

The phone layout targets iPhone 15 Pro Max (430 × 932 CSS pixels) and iPhone 14
Pro (393 × 852), with a full-height map, floating controls, a route summary, and
a persistent five-tab dock. This is a mobile-only app, capped at 480 CSS pixels;
Plan always opens a scrollable bottom panel. Coordinate entry, directions, and GPS status
remain available there. Touch targets, 16 px inputs, and safe-area padding keep
the controls usable around Safari's browser chrome and the iPhone home indicator.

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
validation, roundabout exits, GPS freshness, sensor expiry, rider assignment,
credential separation, stale tabs, ride retries, revisions, split trail pages
and unavailable engines.
The proxy tests use local responses. A real Google account flow
still needs the configured Web client and an interactive account selection.

To check the maps with a test ride, open `#home` in a fresh signed-in tab.
The Network panel should show ride and rider GPS polls. Open Record, use Fit,
then open Routes and leave an unfinished plan. After switching to Settings,
only ride and sensor polling should continue. Return to each map and check
that the new points, zoom and unfinished plan are still there.

The globe artwork is copied from the Argos iOS app's `WelcomeBackground` asset.

### Design-system lint configuration

`@shadcn/lint` is registered in the TypeScript/TSX block of `eslint.config.js`.
Run it through the existing `npm run lint` command. No shadcn rules are enabled
yet; the existing ESLint rules and parser are preserved. Add chosen `shadcn/*`
rules to that block's `rules` object when defining the design-system policy.
Components and the Tailwind v4 theme are discovered through `components.json`.

See the [available rules](https://github.com/shadcn-ui/lint/blob/main/README.md#rules)
and [configuration examples](https://github.com/shadcn-ui/lint/blob/main/README.md#settings).
