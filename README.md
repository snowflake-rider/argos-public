# Argos Webapp

A responsive Argos showcase with Google sign-in and a bicycle route planner,
built with React, TypeScript, Vite, Tailwind CSS, shadcn/ui, and React Leaflet.

This prototype keeps the iOS welcome screen before Google sign-in. Google Identity
Services opens the account picker; the server verifies the ID token before
creating an encrypted HttpOnly session cookie. Signed-in users open the route planner.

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

Use the same Google Cloud project as Argos iOS. This integration uses the popup
flow, so it does not require a redirect URI. Without a client ID, sign-in remains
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

This is the connection foundation; the app does not yet show GPS records.
The shared upstream token can read all riders, so future rider/session endpoints
must map the verified Google identity to a database `user_id` and enforce session
ownership before returning points. A client-supplied `user_id` is not authorization.

The Mac, Docker, and the API/Tailscale/PostgreSQL containers must remain running.
Funnel configuration and restart instructions are in the sibling
`mac-server/api/TAILSCALE.md`.

## Bicycle route planner

The initial route follows the supplied OSRM example near Ilsan Lake Park:
`37.650984, 126.770795` → `37.657503, 126.766874`. Riders can drag A/B, pick on
the map, enter latitude/longitude, reverse the route, and select a turn to zoom
to it. Distance, time, geometry, and instructions come from the existing bicycle
graph on **pi0805**. There is no public routing-service fallback.

```text
Browser → /api/route on Vercel → authenticated HTTPS Funnel → Mac Argos API
  → localhost SSH forward over Tailscale → pi0805 OSRM on 127.0.0.1:5000
```

`GET /api/route` requires a valid Google session and exactly four query parameters:
`origin_lat`, `origin_lon`, `destination_lat`, `destination_lon`. Vercel forwards
only validated coordinates to the fixed `/v1/route` endpoint, with the existing
server-only token. Responses are bounded to 4 MB; upstream redirects are rejected.
The Mac API allows two simultaneous calculations, a 12-second engine timeout, and
100 m maximum endpoint snapping. Unroutable points return 422; an offline Pi or
tunnel returns a visible retryable error. Previous/in-flight routes are cleared
or discarded when locations change.

The sibling `mac-server/api/install-routing-tunnel.py` installs the Mac launch
agent that forwards `127.0.0.1:15000` to the Pi. Its container uses
`ARGOS_OSRM_URL=http://host.docker.internal:15000` (OrbStack). SSH credentials stay
on the Mac. Keep the Mac, Tailscale, Docker, and pi0805 online for route calculation.
Changing the profile text in an OSRM URL does not turn a bicycle graph into a
car or walking graph, so this version deliberately offers cycling only.

This is route planning, not live GPS navigation; it works without satellite lock.
The Pi recorder, JetStream publication rate, and GPS history remain unchanged.
Street tiles come from OpenStreetMap with visible attribution, normal browser
caching/referrers, and no offline tile prefetch. No public geocoder is used.

The phone layout targets iPhone 15 Pro Max (430 × 932 CSS pixels) and iPhone 14
Pro (393 × 852), with a shorter map above the form, a visible time/distance
summary, at least 44 px form/button targets, 16 px input text, and safe-area
padding. Directions remain scrollable below the route controls. The layout
also adapts to shorter Safari viewports and landscape orientation.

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
