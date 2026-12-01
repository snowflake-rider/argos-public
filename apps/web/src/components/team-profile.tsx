import { MapPin, UsersRound } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { useTeam } from "@/hooks/use-team"
import { liveStatusText } from "@/lib/live-gps"

export function TeamProfile({ team }: { team: ReturnType<typeof useTeam> }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Team</CardTitle>
        <CardDescription>
          {team.team?.name ?? "Your riding partner"}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {team.members.map((member) => (
          <section
            key={member.rider_id}
            aria-label={`${member.name}’s profile`}
            className="team-profile"
          >
            <div className="team-member-heading">
              <div className="team-monogram" aria-hidden="true">
                {member.name}
              </div>
              <div>
                <h2>{member.name}</h2>
                <p>Your teammate · Cycling</p>
              </div>
              <UsersRound aria-hidden="true" />
            </div>
            <Badge variant={member.status === "live" ? "secondary" : "outline"}>
              <MapPin data-icon="inline-start" />
              <span role="status">{liveStatusText[member.status]}</span>
            </Badge>
            <dl className="settings-details team-details">
              <div>
                <dt>GPS device</dt>
                <dd>{member.device}</dd>
              </div>
              {member.receivedAt && (
                <div>
                  <dt>Last report</dt>
                  <dd>{new Date(member.receivedAt).toLocaleTimeString()}</dd>
                </div>
              )}
              {member.point && (
                <div>
                  <dt>Live position</dt>
                  <dd>
                    {member.point.lat.toFixed(5)}, {member.point.lng.toFixed(5)}
                  </dd>
                </div>
              )}
            </dl>
          </section>
        ))}
        {!team.members.length && (
          <p className="text-sm text-muted-foreground" role="status">
            {team.failure === "expired"
              ? "Sign out and sign in again to see your team."
              : team.failure === "forbidden"
                ? "This account is not an active member of the Argos team."
                : team.failure === "unavailable"
                  ? "Team connection unavailable. Reconnecting…"
                  : "Loading your team…"}
          </p>
        )}
      </CardContent>
      <CardFooter>
        <p className="text-sm text-muted-foreground">
          You share live Pi GPS with your teammate. Find their named marker in
          Routes and Record.
        </p>
      </CardFooter>
    </Card>
  )
}
