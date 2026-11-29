import type { LivePoint, LiveSnapshot, LiveStatus } from "@/lib/live-gps"

export function riderName(email: string, fallback: string) {
  switch (email.trim().toLowerCase()) {
    case "rider1@example.com":
      return "KHS"
    case "rider2@example.com":
      return "LJH"
    default:
      return fallback
  }
}

export type TeamProfile = {
  rider_id: number
  name: string
  device: string
}
export type TeamSnapshot = {
  team: { id: string; name: string }
  self: TeamProfile
  members: (TeamProfile & { gps: LiveSnapshot | null })[]
}
export type Teammate = TeamProfile & {
  status: LiveStatus
  point: LivePoint | null
  receivedAt: number | null
}
