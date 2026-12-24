import { createServer } from "node:http"
import { randomBytes } from "node:crypto"
import { resolve } from "node:path"
import { parseArgs } from "node:util"
import express from "express"
import { createAuth } from "./auth.mjs"
import { createData } from "./data.mjs"
import { createRouting } from "./routing.mjs"
import { createLiveGps } from "./live-gps.mjs"
import { createRider } from "./rider.mjs"

const { values } = parseArgs({
  options: {
    dev: { type: "boolean", default: false },
    port: { type: "string" },
    host: { type: "string" },
    strictPort: { type: "boolean" },
  },
})
const root = resolve(import.meta.dirname, "..")
const port = Number(values.port || process.env.PORT || 5173)
const host = values.host || process.env.HOST || "127.0.0.1"
const appOrigin = process.env.APP_ORIGIN
const origins = appOrigin
  ? [new URL(appOrigin).origin]
  : [`http://localhost:${port}`, `http://127.0.0.1:${port}`]
const secure = Boolean(appOrigin?.startsWith("https://"))
const secret = process.env.SESSION_SECRET || randomBytes(32).toString("hex")

if (process.env.NODE_ENV === "production" && (!secure || !process.env.SESSION_SECRET)) {
  throw new Error("Production requires an HTTPS APP_ORIGIN and a SESSION_SECRET.")
}
if (process.env.SESSION_SECRET && process.env.SESSION_SECRET.length < 32) {
  throw new Error("SESSION_SECRET must contain at least 32 characters.")
}

const app = express()
app.disable("x-powered-by")
if (process.env.TRUST_PROXY === "1") app.set("trust proxy", 1)
app.use((_req, res, next) => {
  res.set("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
  res.set("Referrer-Policy", values.dev ? "no-referrer-when-downgrade" : "strict-origin-when-cross-origin")
  next()
})
const auth = createAuth({
  clientId: process.env.GOOGLE_CLIENT_ID,
  origins,
  secret,
  secure,
})
app.use("/api/auth", auth.router)
app.use("/api/data", createData({
  baseUrl: process.env.ARGOS_API_BASE_URL,
  token: process.env.ARGOS_API_TOKEN,
  secret,
  secure,
}).router)
app.use("/api/route", createRouting({
  baseUrl: process.env.ARGOS_API_BASE_URL,
  token: process.env.ARGOS_API_TOKEN,
  secret,
  secure,
}).router)
app.use("/api/gps/live", createLiveGps({
  baseUrl: process.env.ARGOS_API_BASE_URL,
  token: process.env.ARGOS_API_TOKEN,
  secret,
  secure,
}).router)
for (const resource of ["ride", "sensors", "team"]) app.use(`/api/${resource}`, createRider({
  resource, baseUrl: process.env.ARGOS_API_BASE_URL, token: process.env.ARGOS_API_TOKEN,
  rideToken: resource === "ride" ? process.env.ARGOS_WEB_RIDE_TOKEN : undefined,
  secret, secure, origins,
}).router)
app.use("/api", (_req, res) => res.status(404).json({ error: "Not found" }))

const server = createServer(app)
let vite
if (values.dev) {
  const { createServer: createViteServer } = await import("vite")
  vite = await createViteServer({
    root,
    server: { middlewareMode: true, hmr: { server }, allowedHosts: ["localhost", "127.0.0.1"] },
    appType: "spa",
  })
  app.use(vite.middlewares)
} else {
  app.use(express.static(resolve(root, "dist")))
}

server.on("error", (error) => {
  console.error(error.message)
  process.exit(1)
})
server.listen(port, host, () => {
  console.log(`Argos: http://${host}:${port}`)
  if (!process.env.GOOGLE_CLIENT_ID) console.log("Google sign-in: add GOOGLE_CLIENT_ID to .env.local and restart.")
})

async function shutdown() {
  await vite?.close()
  server.close(() => process.exit(0))
  server.closeAllConnections()
}
process.once("SIGINT", shutdown)
process.once("SIGTERM", shutdown)
