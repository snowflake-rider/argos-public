import { Radio } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import type { Sensor } from "@/hooks/use-sensors"
import type { Teammate } from "@/lib/team"
import { riderDistance } from "@/lib/rider-distance"

export function RiderDistance({
  teammate,
  uwb,
}: {
  teammate: Teammate | null
  uwb: Sensor | null
}) {
  const distance = riderDistance(uwb)
  const name = teammate?.name ?? "Teammate"
  return (
    <Badge variant="map" aria-label="Riding partner">
      <Radio data-icon="inline-start" />
      <span>
        {name}
        {distance ? ` · ${distance.meters.toFixed(2)} m` : ""}
      </span>
    </Badge>
  )
}
