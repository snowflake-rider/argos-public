type UwbDistance = {
  available: boolean
  value: number | null
  unit: string | null
}

export type RiderDistance = { meters: number; source: "uwb" }

// The sensor hook marks expired readings unavailable before they reach the UI.
export function riderDistance(uwb: UwbDistance | null): RiderDistance | null {
  if (
    uwb?.available &&
    uwb.unit === "m" &&
    uwb.value !== null &&
    Number.isFinite(uwb.value) &&
    uwb.value >= 0
  )
    return { meters: uwb.value, source: "uwb" }

  return null
}
