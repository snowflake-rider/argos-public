import SwiftUI

struct RearRadarView: View {
    @ObservedObject var model: RearRadarModel

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { context in
            let value = model.snapshot
            let fresh = value.flatMap { value in
                model.requestStartedAt.map { value.isFresh(requestStartedAt: $0, now: context.date) }
            } ?? false
            let targets = fresh ? value?.targets ?? [] : []
            let color = fresh ? warningColor(value?.warning ?? "UNKNOWN") : ArgosStyle.secondary
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Label("Rear radar", systemImage: "dot.radiowaves.left.and.right")
                        .font(.headline)
                    Spacer()
                    Text(fresh ? "LIVE" : "UNAVAILABLE")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(fresh ? .green : ArgosStyle.secondary)
                }
                Text(fresh ? summary(value!) : unavailable(at: context.date))
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(color)
                    .accessibilityIdentifier("rearRadarStatus")

                RearRadarLaneView(targets: targets, warning: fresh ? value?.warning ?? "UNKNOWN" : "UNKNOWN")

                if fresh {
                    if targets.isEmpty {
                        Text("No targets detected in the latest reading.")
                            .font(.footnote)
                            .foregroundStyle(ArgosStyle.secondary)
                    } else {
                        ForEach(Array(targets.enumerated()), id: \.offset) { index, target in
                            HStack(alignment: .top, spacing: 12) {
                                Text("\(index + 1)")
                                    .font(.caption.monospacedDigit().bold())
                                    .frame(width: 26, height: 26)
                                    .background(rearRadarTargetColor(target).opacity(0.2), in: Circle())
                                    .foregroundStyle(rearRadarTargetColor(target))
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(String(format: "%.0f m · %.0f km/h", target.distanceM, target.speedKmh))
                                        .font(.subheadline.weight(.semibold)).monospacedDigit()
                                    Text("\(direction(target)) · \(bearing(target.angleDeg))")
                                        .font(.caption)
                                        .foregroundStyle(ArgosStyle.secondary)
                                }
                                Spacer(minLength: 0)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                    Text("Distances and speeds are sensor estimates. Approach warnings use prototype thresholds.")
                        .font(.caption2)
                        .foregroundStyle(ArgosStyle.secondary)
                } else {
                    Label("Waiting for fresh ESP32 readings", systemImage: "antenna.radiowaves.left.and.right.slash")
                        .font(.footnote)
                        .foregroundStyle(ArgosStyle.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(20)
            .background(.white.opacity(0.05), in: RoundedRectangle(cornerRadius: 16))
            .overlay {
                RoundedRectangle(cornerRadius: 16)
                    .strokeBorder(color.opacity(0.3), lineWidth: 1)
            }
            .accessibilityIdentifier("rearRadarView")
        }
    }

    private func summary(_ snapshot: RearRadarSnapshot) -> String {
        if snapshot.targets.isEmpty { return "No targets detected" }
        switch snapshot.warning {
        case "DANGER": return "Approaching target · urgent"
        case "WARNING": return "Approaching target · warning"
        case "CAUTION": return "Approaching target"
        default: return "No approaching targets"
        }
    }

    private func unavailable(at now: Date) -> String {
        guard let snapshot = model.snapshot, let started = model.requestStartedAt else { return model.message }
        return snapshot.unavailableMessage(requestStartedAt: started, now: now)
    }

    private func direction(_ target: RearRadarSnapshot.Target) -> String {
        target.speedKmh == 0 ? "Stationary" : target.approaching ? "Approaching" : "Moving away"
    }

    private func bearing(_ angle: Double) -> String {
        if angle == 0 { return "Directly behind" }
        return String(format: "%.0f° %@", abs(angle), angle < 0 ? "left" : "right")
    }
}

private func warningColor(_ warning: String) -> Color {
    switch warning {
    case "DANGER": return .red
    case "WARNING": return .orange
    case "CAUTION": return .yellow
    default: return .cyan
    }
}

func rearRadarTargetColor(_ target: RearRadarSnapshot.Target) -> Color {
    guard target.approaching else { return .cyan }
    if target.distanceM <= 10 || (target.ttcSeconds ?? .infinity) <= 2 { return .red }
    if target.distanceM <= 30 || (target.ttcSeconds ?? .infinity) <= 4 { return .orange }
    return .yellow
}
