import express from "express"
import { isSignedIn, readSession } from "./session.mjs"

function upstreamEndpoint(baseUrl) {
  try {
    const url = new URL(baseUrl)
    if (url.protocol !== "https:" || url.username || url.password
      || url.pathname !== "/" || url.search || url.hash) return null
    return new URL("/v1/users?limit=1", url)
  } catch {
    return null
  }
}

const networkErrorCodes = new Set([
  "ENOTFOUND", "EAI_AGAIN", "ECONNREFUSED", "ECONNRESET", "ETIMEDOUT",
  "ENETUNREACH", "EHOSTUNREACH", "UND_ERR_CONNECT_TIMEOUT",
  "ERR_TLS_CERT_ALTNAME_INVALID", "CERT_HAS_EXPIRED",
  "UNABLE_TO_VERIFY_LEAF_SIGNATURE", "DEPTH_ZERO_SELF_SIGNED_CERT",
])

export function createData({ baseUrl, token, secret, secure = false, request = fetch, timeoutMs = 8000 }) {
  const router = express.Router()
  const endpoint = upstreamEndpoint(baseUrl)
  const configured = endpoint && typeof token === "string" && token.length >= 32
    && typeof secret === "string" && secret.length >= 32

  const unavailable = (res, reason = "internal", details = {}) => {
    // Keep diagnostics in server logs. Never log request/response bodies,
    // credentials, session identities, URLs, or raw exception messages.
    console.warn("Argos API connection failed", { reason, ...details })
    return res.status(503).json({
      connected: false,
      error: "Argos data is temporarily unavailable.",
    })
  }

  router.use((_req, res, next) => {
    res.set("Cache-Control", "no-store")
    res.set("X-Content-Type-Options", "nosniff")
    next()
  })

  router.get("/status", async (req, res) => {
    if (typeof secret !== "string" || secret.length < 32) return unavailable(res, "session_configuration")
    const session = await readSession(req, res, { secret, secure })
    if (!isSignedIn(session)) {
      return res.status(401).json({ error: "Please sign in to Argos." })
    }
    if (Object.keys(req.query).length) {
      return res.status(400).json({ error: "This endpoint does not accept query parameters." })
    }
    if (!configured) return unavailable(res, "upstream_configuration")

    try {
      // A small authenticated SELECT proves API and database access. Its rows
      // stay on the server: this shared API token can read every rider.
      const response = await request(endpoint, {
        method: "GET",
        headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.timeout(timeoutMs),
      })
      if (!response.ok) return unavailable(res, "upstream_response", { status: response.status })
      const result = await response.json()
      if (!Array.isArray(result?.users)) return unavailable(res, "response_format")
      return res.json({ connected: true })
    } catch (error) {
      // Do not expose upstream data, URLs, credentials, or database errors.
      const code = error?.cause?.code ?? error?.code
      return unavailable(res, "request_failed", {
        code: networkErrorCodes.has(code) ? code
          : error?.name === "TimeoutError" ? "TIMEOUT" : "UNKNOWN",
      })
    }
  })

  router.all("/status", (_req, res) => {
    res.set("Allow", "GET, HEAD")
    res.status(405).json({ error: "Method not allowed." })
  })
  router.use((_req, res) => res.status(404).json({ error: "Not found" }))
  router.use((_error, _req, res, _next) => unavailable(res))

  return { router }
}
