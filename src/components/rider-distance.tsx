import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { Sensor } from "@/hooks/use-sensors"
import type { LivePoint } from "@/lib/live-gps"
import type { Teammate } from "@/lib/team"
import { riderDistance } from "@/lib/rider-distance"

export function RiderDistance({
  name,
  teammate,
  point,
  uwb,
}: {
  name: string
  teammate: Teammate | null
  point: LivePoint | null
  uwb: Sensor | null
}) {
  const distance = riderDistance(uwb, point, teammate?.point ?? null)
  const text = !distance
    ? "—"
    : distance.meters >= 1000
      ? `${(distance.meters / 1000).toFixed(2)} km`
      : `${distance.source === "uwb" ? distance.meters.toFixed(2) : Math.round(distance.meters)} m`
  return (
    <Card
      size="sm"
      className="record-distance"
      aria-label="Live distance between riders"
    >
      <CardHeader>
        <CardTitle>
          {name} <span aria-hidden="true">↔</span>{" "}
          {teammate?.name ?? "Teammate"}
        </CardTitle>
        <CardDescription>Distance between riders</CardDescription>
      </CardHeader>
      <CardContent className="flex items-baseline justify-between gap-3">
        <strong
          className="rider-distance-value"
          aria-label={distance ? undefined : "Distance unavailable"}
        >
          {distance?.source === "gps" ? `≈ ${text}` : text}
        </strong>
        <span className="text-xs text-muted-foreground">
          {distance?.source === "uwb"
            ? "UWB · live"
            : distance?.source === "gps"
              ? "GPS · straight line"
              : "Waiting for UWB or GPS"}
        </span>
      </CardContent>
    </Card>
  )
}
