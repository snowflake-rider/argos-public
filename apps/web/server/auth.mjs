import { randomBytes } from "node:crypto"
import express from "express"
import { OAuth2Client } from "google-auth-library"
import { registeredRider } from "./live-gps.mjs"
import { isSignedIn, readSession, sessionLifetime, sessionVersion, versionHeader } from "./session.mjs"

const google = new OAuth2Client()

// Keep the roster on the server, including when restoring an existing cookie.
function sessionUser(user) {
  if (!user) return null
  const rider = registeredRider(user.email)
  return { id: user.id, email: user.email, name: rider?.profile.name ?? user.name }
}

function setSessionHeaders(res, session) {
  res.set(versionHeader, sessionVersion(session))
  res.set("X-Argos-Session-Remaining-Ms", String(Math.max(0, session.expiresAt - Date.now())))
}

export function createAuth({
  clientId,
  origins,
  secret = randomBytes(32).toString("hex"),
  secure = false,
  verifyToken = (credential, audience) =>
    google.verifyIdToken({ idToken: credential, audience }),
}) {
  const router = express.Router()
  const configured = /^[\w-]+\.apps\.googleusercontent\.com$/.test(clientId || "")

  router.use((_req, res, next) => {
    res.set("Cache-Control", "no-store")
    next()
  })
  router.use((req, res, next) => {
    if (req.method !== "GET" && !origins.includes(req.get("origin"))) {
      return res.status(403).json({ error: "Please sign in from the Argos page." })
    }
    next()
  })
  router.use(express.json({ limit: "16kb" }))
  router.use(async (req, res, next) => {
    req.session = await readSession(req, res, { secret, secure })
    next()
  })

  router.get("/session", async (req, res) => {
    if (req.session.user && !isSignedIn(req.session)) {
      delete req.session.user
      delete req.session.expiresAt
    }
    if (configured && !req.session.user) {
      req.session.nonce ??= randomBytes(32).toString("hex")
      await req.session.save()
    }
    if (req.session.user) setSessionHeaders(res, req.session)
    res.json({
      clientId: configured ? clientId : null,
      nonce: req.session.user ? null : req.session.nonce ?? null,
      user: sessionUser(req.session.user),
    })
  })

  router.post("/google", async (req, res) => {
    if (!configured) {
      return res.status(503).json({ error: "Google sign-in is not configured yet." })
    }
    const credential = req.body?.credential
    if (typeof credential !== "string" || !credential || !req.session.nonce) {
      return res.status(400).json({ error: "Please refresh the page and try signing in again." })
    }

    let payload
    try {
      const ticket = await verifyToken(credential, clientId)
      payload = ticket.getPayload()
      if (
        !payload?.sub ||
        typeof payload.email !== "string" || !payload.email.trim() ||
        payload.email_verified !== true ||
        payload.nonce !== req.session.nonce ||
        !payload.exp ||
        payload.exp * 1000 <= Date.now()
      ) {
        throw new Error("Invalid Google identity")
      }
    } catch {
      return res.status(401).json({ error: "Google sign-in could not be verified. Please try again." })
    }

    const user = {
      id: payload.sub,
      name: payload.name || payload.given_name || "Rider",
      email: payload.email,
    }
    delete req.session.nonce
    req.session.user = user
    req.session.expiresAt = Math.min(payload.exp * 1000, Date.now() + sessionLifetime)
    await req.session.save()
    setSessionHeaders(res, req.session)
    res.json({ user: sessionUser(user) })
  })

  router.post("/logout", (req, res) => {
    if (req.get(versionHeader) !== undefined && !isSignedIn(req.session, req))
      return res.status(401).json({ error: "Your sign-in changed. Reloading…" })
    req.session.destroy()
    res.status(204).end()
  })

  router.use((error, _req, res, _next) => {
    const status = error.status === 413 ? 413 : error.status === 400 ? 400 : 500
    res.status(status).json({ error: "Sign-in is temporarily unavailable. Please try again." })
  })

  return { router }
}
