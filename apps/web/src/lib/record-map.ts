import type { FitBoundsOptions } from "leaflet"

// Leaflet subtracts both padding values before choosing a zoom. Keep space
// for the buttons and a positive fit area even while the cards are resizing.
export function recordFitOptions(
  width: number,
  height: number,
  top: number,
  bottom: number,
  showNames: boolean
): FitBoundsOptions {
  const scale = Math.min(1, (height * 0.9) / Math.max(1, top + bottom))
  const edge = Math.min(24, (height - (top + bottom) * scale) * 0.2)
  const left = Math.min(showNames ? 110 : 36, width * 0.32)
  const right = Math.min(showNames ? 184 : 80, width * 0.47)
  return {
    paddingTopLeft: [left, top * scale + edge],
    paddingBottomRight: [right, bottom * scale + edge],
    animate: false,
  }
}
