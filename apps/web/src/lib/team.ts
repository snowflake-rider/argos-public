import type { LivePoint, LiveSnapshot, LiveStatus } from "@/lib/live-gps"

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
