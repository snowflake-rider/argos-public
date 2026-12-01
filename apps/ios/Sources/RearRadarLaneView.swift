import SwiftUI

/// A schematic rear-facing strip: distance increases away from the rider at
/// the top. Horizontal placement represents bearing, not measured road lanes.
struct RearRadarLaneView: View {
    let targets: [RearRadarSnapshot.Target]
    let warning: String
    var compact = false

    private var range: Double {
        max(50, ceil((targets.map(\.distanceM).max() ?? 0) / 50) * 50)
    }
    private var edgeColor: Color {
        guard targets.contains(where: \.approaching) else { return .white.opacity(0.12) }
        switch warning {
        case "DANGER": return .red
        case "WARNING": return .orange
        default: return .yellow
        }
    }

    var body: some View {
        VStack(spacing: compact ? 0 : 10) {
            GeometryReader { geometry in
                let size = geometry.size
                let top = CGFloat(compact ? 24 : 52)
                let travel = max(0, size.height - (compact ? 44 : 94))
                ZStack(alignment: .topLeading) {
                    RoundedRectangle(cornerRadius: 18)
                        .fill(Color(red: 0.035, green: 0.04, blue: 0.045))

                    // Edge illumination reflects the current approach warning.
                    LinearGradient(colors: [edgeColor.opacity(0.65), .clear], startPoint: .leading, endPoint: .trailing)
                        .frame(width: size.width * 0.22)
                    LinearGradient(colors: [.clear, edgeColor.opacity(0.65)], startPoint: .leading, endPoint: .trailing)
                        .frame(width: size.width * 0.22)
                        .offset(x: size.width * 0.78)

                    Canvas { context, canvas in
                        let mid = canvas.width / 2
                        var road = Path()
                        road.move(to: CGPoint(x: canvas.width * 0.14, y: 0))
                        road.addLine(to: CGPoint(x: canvas.width * 0.86, y: 0))
                        road.addLine(to: CGPoint(x: canvas.width * 0.66, y: canvas.height))
                        road.addLine(to: CGPoint(x: canvas.width * 0.34, y: canvas.height))
                        road.closeSubpath()
                        context.fill(road, with: .linearGradient(
                            Gradient(colors: [Color(white: 0.19), Color(white: 0.075)]),
                            startPoint: .zero, endPoint: CGPoint(x: 0, y: canvas.height)))
                        context.stroke(road, with: .color(.white.opacity(0.08)), lineWidth: 1)
                        var centerLine = Path()
                        centerLine.move(to: CGPoint(x: mid, y: top))
                        centerLine.addLine(to: CGPoint(x: mid, y: canvas.height))
                        context.stroke(centerLine, with: .color(.black.opacity(0.75)), lineWidth: 2)

                        for fraction in [0.5, 1.0] {
                            let y = top + travel * fraction
                            var band = Path()
                            band.move(to: CGPoint(x: 14, y: y - 9))
                            band.addQuadCurve(to: CGPoint(x: canvas.width - 14, y: y - 9),
                                              control: CGPoint(x: mid, y: y + 12))
                            context.stroke(band, with: .color(.white.opacity(0.16)), lineWidth: 1)
                            context.draw(Text("\(Int(range * fraction)) m")
                                .font(.system(size: compact ? 8 : 10, weight: .medium, design: .monospaced))
                                .foregroundColor(.white.opacity(0.55)),
                                at: CGPoint(x: 13, y: y + 9), anchor: .topLeading)
                        }
                    }

                    // Blue rider marker stays separate from all sensor targets.
                    VStack(spacing: 4) {
                        if !compact {
                            Text("YOU · 0 m")
                                .font(.system(size: 9, weight: .semibold, design: .monospaced))
                                .foregroundStyle(.white.opacity(0.65))
                        }
                        Circle().fill(.cyan).frame(width: compact ? 9 : 14, height: compact ? 9 : 14)
                            .overlay(Circle().stroke(.white.opacity(0.9), lineWidth: 1.5))
                            .shadow(color: .cyan.opacity(0.45), radius: 8)
                    }
                    .position(x: size.width / 2, y: compact ? 10 : 23)

                    ForEach(Array(targets.enumerated()), id: \.offset) { index, target in
                        let fraction = target.distanceM / range
                        let halfWidth = size.width * (0.36 - 0.20 * fraction)
                        // Angles beyond the rear half-plane stay at the edge;
                        // the exact sensor bearing remains in the target row.
                        let bearing = min(1, max(-1, target.angleDeg / 90))
                        RearRadarVehicleMarker(target: target, number: index + 1)
                            .scaleEffect(compact ? 0.5 : 1)
                            .position(x: size.width / 2 + bearing * halfWidth * 0.78,
                                      y: top + fraction * travel)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 18))
            }
            .frame(height: compact ? nil : 330)
            .accessibilityHidden(true)

            if !compact {
                HStack {
                    Text("Left")
                    Spacer()
                    Text("REAR ↓")
                    Spacer()
                    Text("Right")
                }
                .font(.caption2.weight(.medium))
                .foregroundStyle(ArgosStyle.secondary)
            }
        }
        .accessibilityIdentifier("rearRadarLane")
    }
}

private struct RearRadarVehicleMarker: View {
    let target: RearRadarSnapshot.Target
    let number: Int

    var body: some View {
        ZStack {
            if target.approaching {
                Circle()
                    .fill(RadialGradient(colors: [rearRadarTargetColor(target).opacity(0.9),
                                                 rearRadarTargetColor(target).opacity(0.35), .clear],
                                         center: .center, startRadius: 5, endRadius: 26))
                    .frame(width: 54, height: 54)
            }
            RoundedRectangle(cornerRadius: 5)
                .fill(.white)
                .frame(width: 17, height: 34)
                .overlay {
                    VStack(spacing: 14) {
                        RoundedRectangle(cornerRadius: 1.5).fill(.black.opacity(0.75)).frame(width: 11, height: 5)
                        RoundedRectangle(cornerRadius: 1).fill(.black.opacity(0.45)).frame(width: 10, height: 3)
                    }
                }
                .shadow(color: .black.opacity(0.7), radius: 2, y: 2)
            if target.approaching {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 16, weight: .bold))
                    .symbolRenderingMode(.palette)
                    .foregroundStyle(.black, rearRadarTargetColor(target))
                    .padding(2)
                    .background(.white, in: Circle())
            }
            Text("\(number)")
                .font(.system(size: 9, weight: .bold, design: .monospaced))
                .foregroundStyle(.white)
                .frame(width: 15, height: 15)
                .background(.black.opacity(0.8), in: Circle())
                .offset(x: 17, y: -15)
        }
        .frame(width: 54, height: 54)
    }
}
