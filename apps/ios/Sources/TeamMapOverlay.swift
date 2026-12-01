import SwiftUI
import MapKit

struct TeamMapMarker: View {
    let rider: TeamMapRider

    var body: some View {
        Circle().fill(.orange.opacity(0.18)).frame(width: 36, height: 36)
            .overlay {
                Circle().fill(.orange).frame(width: 14, height: 14)
                    .overlay(Circle().stroke(.white, lineWidth: 2))
            }
            .overlay(alignment: .top) {
                Text([rider.name, rider.distanceText].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption2.bold().monospacedDigit()).foregroundStyle(.orange)
                    .padding(.horizontal, 7).padding(.vertical, 3)
                    .background(ArgosStyle.background.opacity(0.9), in: Capsule())
                    .fixedSize().offset(y: -22)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(rider.name)
            .accessibilityValue(rider.accessibilityStatus)
            .accessibilityIdentifier("teamMapMarker-\(rider.id)")
    }
}

struct TeamMapEdgeOverlay: View {
    let riders: [TeamMapRider]
    let proxy: MapProxy
    let camera: MapCamera?

    var body: some View {
        GeometryReader { geometry in
            ForEach(riders) { rider in
                let projected = rider.coordinate.flatMap { proxy.convert($0, to: .named("teamMapViewport")) }
                let bearing = rider.coordinate.flatMap { target in
                    camera.flatMap { TeamMapGeometry.bearing(from: $0.centerCoordinate, to: target) }
                }
                if let cue = TeamMapEdgeCue.resolve(projected: projected, bearing: bearing,
                                                   heading: camera?.heading ?? 0, size: geometry.size) {
                    TeamMapEdgeGlow(cue: cue)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel("\(rider.name), outside the visible map")
                        .accessibilityValue(rider.accessibilityStatus)
                        .accessibilityIdentifier("teamMapEdge-\(rider.id)")
                }
            }
        }
        .allowsHitTesting(false)
    }
}

enum TeamMapEdgeCue: Equatable {
    case edge(CGPoint)

    static func resolve(projected: CGPoint?, bearing: Double?, heading: Double, size: CGSize) -> Self? {
        guard size.width > 0, size.height > 0 else { return nil }
        let center = CGPoint(x: size.width / 2, y: size.height / 2)
        let vector: CGVector
        if let projected, projected.x.isFinite, projected.y.isFinite {
            let bounds = CGRect(origin: .zero, size: size).insetBy(dx: 24, dy: 24)
            if bounds.contains(projected) { return nil }
            vector = CGVector(dx: projected.x - center.x, dy: projected.y - center.y)
        } else if let bearing, bearing.isFinite, heading.isFinite {
            let angle = (bearing - heading) * .pi / 180
            vector = CGVector(dx: sin(angle), dy: -cos(angle))
        } else { return nil }
        guard abs(vector.dx) + abs(vector.dy) > 1e-8 else { return nil }
        let xScale = abs(vector.dx) > 1e-8 ? center.x / abs(vector.dx) : .infinity
        let yScale = abs(vector.dy) > 1e-8 ? center.y / abs(vector.dy) : .infinity
        let scale = min(xScale, yScale)
        return .edge(CGPoint(x: center.x + vector.dx * scale, y: center.y + vector.dy * scale))
    }
}

struct TeamMapEdgeGlow: View {
    let cue: TeamMapEdgeCue

    var body: some View {
        GeometryReader { _ in
            switch cue {
            case .edge(let point):
                RadialGradient(colors: [.orange.opacity(0.85), .orange.opacity(0.3), .clear],
                               center: .center, startRadius: 0, endRadius: 86)
                    .frame(width: 172, height: 172)
                    .position(point)
            }
        }
        .clipped()
        .allowsHitTesting(false)
    }
}
