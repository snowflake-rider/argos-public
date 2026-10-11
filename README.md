# Argos Webapp

A responsive showcase of the Argos iOS welcome screen, built with React,
TypeScript, Vite, Tailwind CSS, and shadcn/ui.

This prototype contains the welcome screen and Google sign-in. Google Identity
Services opens the account picker; the server verifies the ID token before
creating an encrypted HttpOnly session cookie. Signed-in users can sign out.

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

After Google sign-in, the welcome page shows the result of this connection check.
If the data service is unavailable, **Check again** retries without signing out.

This is the connection foundation; the landing page does not show GPS records.
The shared upstream token can read all riders, so future rider/session endpoints
must map the verified Google identity to a database `user_id` and enforce session
ownership before returning points. A client-supplied `user_id` is not authorization.

The Mac, Docker, and the API/Tailscale/PostgreSQL containers must remain running.
Funnel configuration and restart instructions are in the sibling
`mac-server/api/TAILSCALE.md`.

## Check and build

```sh
npm run lint
npm test
npm run build
npm start
```

`npm start` previews the built frontend with the same authentication endpoints.
Tests cover session verification, nonce and origin checks, expiration, tampered
cookies, cross-instance restoration, and sign-out. A real Google account flow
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
