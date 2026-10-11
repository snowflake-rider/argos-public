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
                } else {
                    Label("Waiting for radar", systemImage: "antenna.radiowaves.left.and.right.slash")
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

struct RearRadarPictureInPicture: View {
    let snapshot: RearRadarSnapshot?
    let requestStartedAt: Date?
    let now: Date

    private var live: RearRadarSnapshot? {
        guard let snapshot, let requestStartedAt,
              snapshot.isFresh(requestStartedAt: requestStartedAt, now: now) else { return nil }
        return snapshot
    }

    private var status: String {
        guard let live else { return "Unavailable" }
        if live.targets.isEmpty { return "No targets" }
        switch live.warning {
        case "DANGER": return "Urgent approach"
        case "WARNING": return "Approach warning"
        case "CAUTION": return "Approaching"
        default: return "\(live.targets.count) rear \(live.targets.count == 1 ? "target" : "targets")"
        }
    }

    var body: some View {
        let color = live.map { warningColor($0.warning) } ?? ArgosStyle.secondary
        VStack(spacing: 6) {
            HStack(spacing: 5) {
                Image(systemName: "dot.radiowaves.left.and.right")
                Text("Rear radar")
                Spacer(minLength: 0)
                Circle().fill(live == nil ? Color.gray : .green).frame(width: 5, height: 5)
            }
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(.white)
            RearRadarLaneView(targets: live?.targets ?? [], warning: live?.warning ?? "UNKNOWN", compact: true)
            Text(status)
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(color)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .padding(10)
        .background(ArgosStyle.background.opacity(0.97), in: RoundedRectangle(cornerRadius: 16))
        .overlay {
            RoundedRectangle(cornerRadius: 16).strokeBorder(color.opacity(0.65), lineWidth: 1)
        }
        .shadow(color: .black.opacity(0.3), radius: 8, y: 4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Rear radar")
        .accessibilityValue(status)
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
