import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "@/components/ui/card"
import type { useSensors } from "@/hooks/use-sensors"

export function SensorReadings({
  readings,
}: {
  readings: ReturnType<typeof useSensors>
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Sensor readings</CardTitle>
        <CardDescription>
          {readings.device} · Green means fresh readings. For UWB, radar and
          LoRa, turn on “Share live sensors” in Argos Settings on your iPhone.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {readings.error && (
          <p role="status" className="sensor-message">
            {readings.error}
          </p>
        )}
        {!readings.error && !readings.sensors.length && (
          <p role="status">Waiting for sensor readings…</p>
        )}
        <ul className="sensor-list">
          {readings.sensors.map((sensor) => (
            <li key={sensor.id}>
              <span
                className="sensor-light"
                data-available={sensor.available}
                aria-label={sensor.available ? "Available" : "Unavailable"}
              />
              <div className="sensor-copy">
                <strong>{sensor.name}</strong>
                <span>{sensor.status}</span>
              </div>
              <span className="sensor-value">
                {sensor.available && sensor.value !== null
                  ? `${sensor.id === "uwb" ? sensor.value.toFixed(2) : sensor.value} ${sensor.unit ?? ""}`
                  : "—"}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}
