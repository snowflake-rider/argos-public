import SwiftUI

struct MetricsView: View {
    let currentRide: RideTotals
    let allRides: RideTotals
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    summary("Current ride", totals: currentRide, id: "currentRide")
                    summary("All rides", totals: allRides, id: "allRides")
                }
                .padding(20)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(ArgosStyle.background)
            .navigationTitle("Metrics")
            .accessibilityIdentifier("metricsScreen")
        }
    }

    private func summary(_ title: String, totals: RideTotals, id: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title).font(.headline)
            VStack(alignment: .leading, spacing: 20) {
                metric("Total distance", value: String(format: "%.2f", totals.distanceMeters / 1000),
                       unit: "km", id: id + "-distance", large: true)
                Divider().overlay(ArgosStyle.divider)
                let layout = typeSize.isAccessibilitySize
                    ? AnyLayout(VStackLayout(alignment: .leading, spacing: 20))
                    : AnyLayout(HStackLayout(alignment: .top, spacing: 16))
                layout {
                    metric("Max speed", value: totals.maximumKilometersPerHour.map { String(format: "%.1f", $0) },
                           unit: "km/h", id: id + "-maxSpeed")
                    metric("Average speed", value: totals.averageKilometersPerHour.map { String(format: "%.1f", $0) },
                           unit: "km/h", id: id + "-averageSpeed")
                }
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white.opacity(0.05), in: RoundedRectangle(cornerRadius: 16))
        }
    }

    private func metric(_ label: String, value: String?, unit: String, id: String, large: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(label.uppercased())
                .font(.custom("JetBrainsMono-Regular", size: 11, relativeTo: .caption))
                .foregroundStyle(ArgosStyle.secondary)
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(value ?? "—").font(large ? .largeTitle.weight(.light) : .title.weight(.light))
                    Text(unit).font(.subheadline).foregroundStyle(ArgosStyle.secondary)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text(value ?? "—").font(large ? .largeTitle.weight(.light) : .title.weight(.light))
                    Text(unit).font(.subheadline).foregroundStyle(ArgosStyle.secondary)
                }
            }
            .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
        .accessibilityValue(value.map { "\($0) \(unit)" } ?? "No data")
        .accessibilityIdentifier(id)
    }
}

#Preview("Metrics") {
    MetricsView(currentRide: RideTotals(), allRides: RideTotals()).preferredColorScheme(.dark)
}
