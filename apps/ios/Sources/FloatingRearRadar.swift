import SwiftUI

struct FloatingRearRadar: View {
    @ObservedObject var radar: RearRadarModel
    let isVisible: Bool
    let preferredSide: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isCollapsed = false
    @State private var anchor = UnitPoint.topTrailing
    @GestureState private var translation = CGSize.zero

    var body: some View {
        GeometryReader { geometry in
            let layout = RearRadarFloatingLayout(bounds: geometry.size, preferredSide: preferredSide,
                                                 isCollapsed: isCollapsed)
            let origin = layout.origin(at: anchor, translation: translation)
            if isVisible && min(geometry.size.width, geometry.size.height) >= 44 {
                TimelineView(.periodic(from: .now, by: 0.25)) { context in
                    RearRadarPictureInPicture(snapshot: radar.snapshot,
                                              requestStartedAt: radar.requestStartedAt,
                                              now: context.date, isCollapsed: isCollapsed,
                                              isReceiving: radar.isReceiving)
                }
                .frame(width: layout.side, height: layout.side)
                .frame(width: layout.touchSide, height: layout.touchSide)
                .contentShape(Rectangle())
                .gesture(
                    DragGesture(minimumDistance: 8, coordinateSpace: .named("rearRadarFloating"))
                        .updating($translation) { value, state, _ in state = value.translation }
                        .onEnded { value in anchor = layout.anchor(after: value.translation, from: anchor) }
                        .exclusively(before: TapGesture().onEnded { toggleSize() })
                )
                .accessibilityAddTraits(.isButton)
                .accessibilityHint(isCollapsed ? "Tap to expand. Drag to move." : "Tap to minimize. Drag to move.")
                .accessibilityAction { toggleSize() }
                .accessibilityAction(named: "Move left") { move(dx: -0.25, dy: 0) }
                .accessibilityAction(named: "Move right") { move(dx: 0.25, dy: 0) }
                .accessibilityAction(named: "Move up") { move(dx: 0, dy: -0.25) }
                .accessibilityAction(named: "Move down") { move(dx: 0, dy: 0.25) }
                .accessibilityIdentifier("rearRadarPIP")
                .position(x: origin.x + layout.touchSide / 2, y: origin.y + layout.touchSide / 2)
            }
        }
        .coordinateSpace(name: "rearRadarFloating")
    }

    private func toggleSize() {
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) { isCollapsed.toggle() }
    }

    private func move(dx: CGFloat, dy: CGFloat) {
        anchor = UnitPoint(x: min(1, max(0, anchor.x + dx)), y: min(1, max(0, anchor.y + dy)))
    }
}

/// A proportional position keeps both panel sizes inside the map when its bounds change.
struct RearRadarFloatingLayout {
    let bounds: CGSize
    let preferredSide: CGFloat
    let isCollapsed: Bool

    var side: CGFloat {
        let expanded = max(0, min(preferredSide, bounds.width, bounds.height))
        return isCollapsed ? expanded / 4 : expanded
    }

    var touchSide: CGFloat { max(44, side) }

    private var travel: CGSize {
        CGSize(width: max(0, bounds.width - touchSide), height: max(0, bounds.height - touchSide))
    }

    func origin(at anchor: UnitPoint, translation: CGSize = .zero) -> CGPoint {
        CGPoint(x: min(travel.width, max(0, travel.width * anchor.x + translation.width)),
                y: min(travel.height, max(0, travel.height * anchor.y + translation.height)))
    }

    func anchor(after translation: CGSize, from anchor: UnitPoint) -> UnitPoint {
        let origin = origin(at: anchor, translation: translation)
        return UnitPoint(x: travel.width > 0 ? origin.x / travel.width : anchor.x,
                         y: travel.height > 0 ? origin.y / travel.height : anchor.y)
    }
}
