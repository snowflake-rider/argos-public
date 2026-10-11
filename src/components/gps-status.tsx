import { Radio, Satellite } from "lucide-react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import type { useLiveGps } from "@/hooks/use-live-gps"
import { liveStatusText } from "@/lib/live-gps"

export function GpsStatus({ live }: { live: ReturnType<typeof useLiveGps> }) {
  return (
    <Alert role="group">
      {live.status === "live" ? <Radio /> : <Satellite />}
      <AlertTitle>
        <span role="status">{liveStatusText[live.status]}</span>
      </AlertTitle>
      <AlertDescription>
        {live.status === "no_fix"
          ? "Pi connected. Waiting for an outdoor GPS fix."
          : live.status === "live"
            ? "Your Pi’s measured position · Refreshes every second."
            : live.status === "forbidden"
              ? "Sign in with an active rider account registered in Argos."
              : live.status === "expired"
                ? "Sign out and sign in again to resume live GPS."
                : "Waiting for fresh readings from your Pi. Reconnects automatically."}
        {live.receivedAt && (
          <span className="block">
            {live.device} · Last report{" "}
            {new Date(live.receivedAt).toLocaleTimeString()}
          </span>
        )}
      </AlertDescription>
    </Alert>
  )
}
