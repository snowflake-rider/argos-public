import SwiftUI

struct RearRadarPictureInPicture: View {
    let snapshot: RearRadarSnapshot?
    let requestStartedAt: Date?
    let now: Date
    var isCollapsed = false
    var isReceiving = true

    private var live: RearRadarSnapshot? {
        guard isReceiving, let snapshot, let requestStartedAt,
              snapshot.isFresh(requestStartedAt: requestStartedAt, now: now) else { return nil }
        return snapshot
    }

    private var targetDescription: String {
        guard let snapshot else { return "Waiting for radar readings" }
        if snapshot.targets.isEmpty { return "No targets" }
        switch snapshot.warning {
        case "DANGER": return "Urgent approach"
        case "WARNING": return "Approach warning"
        case "CAUTION": return "Approaching"
        default: return "\(snapshot.targets.count) rear \(snapshot.targets.count == 1 ? "target" : "targets")"
        }
    }

    private var accessibilityStatus: String {
        live == nil && snapshot != nil ? "Stale, last reading: \(targetDescription)" : targetDescription
    }

    private var connectionDot: some View {
        Circle().fill(live == nil ? Color.gray : .green).frame(width: 5, height: 5)
    }

    var body: some View {
        let color = snapshot.map { warningColor($0.warning) } ?? ArgosStyle.secondary
        Group {
            if isCollapsed {
                Image(systemName: "dot.radiowaves.left.and.right")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(color)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .overlay(alignment: .topTrailing) { connectionDot.padding(5) }
            } else {
                VStack(spacing: 6) {
                    HStack(spacing: 5) {
                        Image(systemName: "dot.radiowaves.left.and.right")
                        Text("Rear radar").lineLimit(1).minimumScaleFactor(0.7)
                        Spacer(minLength: 0)
                        connectionDot
                    }
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.white)
                    RearRadarLaneView(targets: snapshot?.targets ?? [], warning: snapshot?.warning ?? "UNKNOWN", compact: true)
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
        .accessibilityValue("\(isCollapsed ? "Minimized" : "Expanded"), \(accessibilityStatus)")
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
