import { createHash } from "node:crypto"
import { getIronSession } from "iron-session"

export const sessionLifetime = 60 * 60 * 1000

export function readSession(req, res, { secret, secure }) {
  return getIronSession(req, res, {
    cookieName: "argos.sid",
    password: secret,
    ttl: sessionLifetime / 1000,
    cookieOptions: { httpOnly: true, sameSite: "lax", secure, path: "/" },
  })
}

export const versionHeader = "X-Argos-Session-Version"

// A tab may outlive the cookie it started with. This opaque value only
// detects a change. The sealed cookie still establishes the identity.
export function sessionVersion({ user, expiresAt }) {
  return createHash("sha256")
    .update(JSON.stringify([user.id, user.email, expiresAt]))
    .digest("base64url")
}

export function isSignedIn(session, req, requireVersion = false) {
  const expected = req?.get(versionHeader)
  return typeof session.user?.id === "string" && Boolean(session.user.id)
    && typeof session.user?.email === "string" && Boolean(session.user.email)
    && Number.isFinite(session.expiresAt) && session.expiresAt > Date.now()
    && (expected === undefined ? !requireVersion : expected === sessionVersion(session))
}
