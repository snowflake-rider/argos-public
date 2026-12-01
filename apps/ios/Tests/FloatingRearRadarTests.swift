import XCTest
import SwiftUI
@testable import Argos

final class FloatingRearRadarTests: XCTestCase {
    func testMinimizedAreaIsOneSixteenthWithUsableTouchTarget() {
        for size in [CGSize(width: 406, height: 400), CGSize(width: 296, height: 140)] {
            let expanded = RearRadarFloatingLayout(bounds: size, preferredSide: 176, isCollapsed: false)
            let minimized = RearRadarFloatingLayout(bounds: size, preferredSide: 176, isCollapsed: true)
            XCTAssertEqual(minimized.side * minimized.side, expanded.side * expanded.side / 16, accuracy: 0.001)
            XCTAssertGreaterThanOrEqual(minimized.touchSide, 44)
        }
    }

    func testDraggingPastEveryEdgeKeepsPanelWithinBounds() {
        for collapsed in [false, true] {
            let layout = RearRadarFloatingLayout(bounds: CGSize(width: 406, height: 400),
                                                 preferredSide: 176, isCollapsed: collapsed)
            for dx in [-1000.0, 1000.0] {
                for dy in [-1000.0, 1000.0] {
                    let translation = CGSize(width: dx, height: dy)
                    let anchor = layout.anchor(after: translation, from: .center)
                    let origin = layout.origin(at: anchor)
                    XCTAssertEqual(origin, layout.origin(at: .center, translation: translation))
                    XCTAssertGreaterThanOrEqual(origin.x, 0)
                    XCTAssertGreaterThanOrEqual(origin.y, 0)
                    XCTAssertLessThanOrEqual(origin.x + layout.touchSide, layout.bounds.width)
                    XCTAssertLessThanOrEqual(origin.y + layout.touchSide, layout.bounds.height)
                }
            }
        }
    }

    func testExpandingAndResizingKeepsBottomCornerVisible() {
        for size in [CGSize(width: 406, height: 400), CGSize(width: 700, height: 96)] {
            for collapsed in [false, true] {
                let layout = RearRadarFloatingLayout(bounds: size, preferredSide: 176, isCollapsed: collapsed)
                let origin = layout.origin(at: .bottomTrailing)
                XCTAssertEqual(origin.x + layout.touchSide, size.width, accuracy: 0.001)
                XCTAssertEqual(origin.y + layout.touchSide, size.height, accuracy: 0.001)
            }
        }
    }

    func testPanelFillingAvailableHeightPreservesVerticalAnchor() {
        let layout = RearRadarFloatingLayout(bounds: CGSize(width: 300, height: 100),
                                             preferredSide: 176, isCollapsed: false)
        let anchor = layout.anchor(after: CGSize(width: -50, height: 200), from: .bottomTrailing)
        XCTAssertEqual(anchor.y, 1)
        XCTAssertEqual(layout.origin(at: anchor).y, 0)
        XCTAssertTrue(anchor.x.isFinite)
    }
}
