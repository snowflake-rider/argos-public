import { useGpsFeed } from "@/hooks/use-live-gps"
import { currentLiveStatus } from "@/lib/live-gps"
import type { TeamSnapshot, Teammate } from "@/lib/team"

function teamFixes(team: TeamSnapshot) {
  if (
    typeof team?.team?.name !== "string" ||
    !Array.isArray(team.members) ||
    team.members.some(
      (member) =>
        typeof member?.name !== "string" || typeof member.device !== "string"
    )
  )
    throw new Error("Invalid team response")
  return team.members.map((member) => member.gps)
}

export function useTeam(enabled: boolean) {
  const { data, failure, elapsed } = useGpsFeed("/api/team", teamFixes, enabled)
  const members: Teammate[] = (data?.members ?? []).map(
    ({ gps, ...member }) => {
      const status =
        failure ?? (gps ? currentLiveStatus(gps, elapsed) : "unavailable")
      return {
        ...member,
        status,
        point: status === "live" ? (gps?.point ?? null) : null,
        receivedAt: gps?.received_at_ms ?? null,
      }
    }
  )
  return { team: data?.team ?? null, members, failure }
}
