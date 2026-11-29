import express from "express"
import { createAuth } from "../../server/auth.mjs"

const app = express()
app.disable("x-powered-by")
const origin = process.env.APP_ORIGIN || (
  process.env.VERCEL_PROJECT_PRODUCTION_URL
    ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`
    : ""
)

if (!origin.startsWith("https://") || !process.env.SESSION_SECRET || process.env.SESSION_SECRET.length < 32) {
  app.use((_req, res) => {
    res.set("Cache-Control", "no-store")
    res.status(503).json({ error: "Sign-in is temporarily unavailable." })
  })
} else {
  const { router } = createAuth({
    clientId: process.env.GOOGLE_CLIENT_ID,
    secret: process.env.SESSION_SECRET,
    origins: [new URL(origin).origin],
    secure: true,
  })
  app.use("/api/auth", router)
}

export default app
