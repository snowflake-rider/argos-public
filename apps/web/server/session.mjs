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

export function isSignedIn(session) {
  return typeof session.user?.id === "string" && Boolean(session.user.id)
    && typeof session.user?.email === "string" && Boolean(session.user.email)
    && Number.isFinite(session.expiresAt) && session.expiresAt > Date.now()
}
