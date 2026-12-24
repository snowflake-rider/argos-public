import express from "express"
import { createRider } from "../server/rider.mjs"

const app = express()
app.disable("x-powered-by")
const origin = process.env.APP_ORIGIN || (process.env.VERCEL_PROJECT_PRODUCTION_URL ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}` : "")
app.use("/api/ride", createRider({
  resource: "ride", baseUrl: process.env.ARGOS_API_BASE_URL, token: process.env.ARGOS_API_TOKEN,
  rideToken: process.env.ARGOS_WEB_RIDE_TOKEN,
  secret: process.env.SESSION_SECRET, secure: true,
  origins: origin.startsWith("https://") ? [new URL(origin).origin] : [],
}).router)
export default app
