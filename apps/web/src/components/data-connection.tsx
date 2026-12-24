import { useEffect, useState } from "react"
import { fetchAsUser } from "../lib/auth.ts"
import { Button } from "@/components/ui/button"

type Connection = "checking" | "connected" | "unavailable" | "expired"

export function DataConnection() {
  const [connection, setConnection] = useState<Connection>("checking")
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    async function check() {
      try {
        const response = await fetchAsUser("/api/data/status", {
          credentials: "same-origin",
          cache: "no-store",
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]),
        })
        const data = await response.json()
        if (!controller.signal.aborted) {
          setConnection(response.status === 401 ? "expired"
            : response.ok && data.connected === true ? "connected" : "unavailable")
        }
      } catch {
        if (!controller.signal.aborted) setConnection("unavailable")
      }
    }
    void check()
    return () => controller.abort()
  }, [attempt])

  const messages: Record<Connection, string> = {
    checking: "Checking your data connection…",
    connected: "Connected to Argos data",
    unavailable: "Argos data is temporarily unavailable.",
    expired: "Sign out and sign in again to reconnect.",
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <p className="text-sm text-muted-foreground" role="status">{messages[connection]}</p>
      {connection === "unavailable" && (
        <Button variant="outline" size="sm" onClick={() => {
          setConnection("checking")
          setAttempt((value) => value + 1)
        }}>Check again</Button>
      )}
    </div>
  )
}
