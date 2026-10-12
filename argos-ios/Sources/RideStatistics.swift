import SwiftUI

/// The row above the map: speed, distance and moving time.
struct RideStatistics: View {
    let metrics: RideMetrics
    let currentSpeed: Double?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        HStack(spacing: 12) {
            metric("SPEED", value: currentSpeed.map { String(format: "%.1f", $0) } ?? "—", unit: "km/h")
            metric("DISTANCE", value: String(format: "%.2f", metrics.distanceMeters / 1000), unit: "km")
            metric("MOVING TIME", value: metrics.movingTime)
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 10)
        .background(ArgosStyle.background)
        .accessibilityIdentifier("rideStatistics")
    }

    private func metric(_ label: String, value: String, unit: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label)
                .font(.custom("JetBrainsMono-Regular", size: 10, relativeTo: .caption2))
                .foregroundStyle(ArgosStyle.secondary)
                .frame(minHeight: 14, alignment: .leading)
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value).font(.system(size: typeSize.isAccessibilitySize ? 34 : 26, weight: .medium))
                    .monospacedDigit()
                    .minimumScaleFactor(0.55)
                    .lineLimit(1)
                if let unit {
                    Text(unit).font(.system(size: 12))
                        .foregroundStyle(ArgosStyle.secondary)
                        .fixedSize()
                }
            }
            .frame(minHeight: 32, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label.localizedCapitalized)
        .accessibilityValue("\(value) \(unit ?? "")")
    }
}
