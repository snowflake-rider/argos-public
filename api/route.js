import express from "express"
import { createRouting } from "../server/routing.mjs"

const app = express()
app.disable("x-powered-by")
app.use(
  "/api/route",
  createRouting({
    baseUrl: process.env.ARGOS_API_BASE_URL,
    token: process.env.ARGOS_API_TOKEN,
    secret: process.env.SESSION_SECRET,
    secure: true,
  }).router
)

export default app
