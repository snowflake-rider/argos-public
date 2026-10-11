import SwiftUI

struct RearRadarPictureInPicture: View {
    let snapshot: RearRadarSnapshot?
    let requestStartedAt: Date?
    let now: Date
    var isCollapsed = false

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
        Group {
            if isCollapsed {
                Image(systemName: live == nil ? "antenna.radiowaves.left.and.right.slash" : "dot.radiowaves.left.and.right")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(color)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                VStack(spacing: 6) {
                    HStack(spacing: 5) {
                        Image(systemName: "dot.radiowaves.left.and.right")
                        Text("Rear radar").lineLimit(1).minimumScaleFactor(0.7)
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
            }
        }
        .background(ArgosStyle.background.opacity(0.97), in: RoundedRectangle(cornerRadius: isCollapsed ? 10 : 16))
        .overlay {
            RoundedRectangle(cornerRadius: isCollapsed ? 10 : 16)
                .strokeBorder(color.opacity(0.65), lineWidth: 1)
        }
        .shadow(color: .black.opacity(0.3), radius: 8, y: 4)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Rear radar")
        .accessibilityValue("\(isCollapsed ? "Minimized" : "Expanded"), \(status)")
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
