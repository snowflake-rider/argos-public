import XCTest

final class RearRadarUITests: XCTestCase {
    @MainActor
    func testRadarMinimizeDragAndVisibility() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical iPhone.")
        #else
        let app = XCUIApplication()
        app.launch()
        let toggle = app.buttons["toggleRearRadar"]
        guard toggle.waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing Google session.")
        }
        let initiallyVisible = toggle.value as? String == "On"
        defer {
            app.tabBars.buttons["Navigation"].tap()
            if (toggle.value as? String == "On") != initiallyVisible { toggle.tap() }
        }
        XCTAssertFalse(app.tabBars.buttons["Optics"].exists)
        XCTAssertEqual(app.tabBars.buttons.count, 4)
        if !initiallyVisible { toggle.tap() }
        let pip = app.buttons["rearRadarPIP"]
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        XCTAssertTrue((pip.value as? String)?.hasPrefix("Expanded") == true)
        let expandedSide = pip.frame.width
        XCTAssertEqual(pip.frame.width, pip.frame.height, accuracy: 1)
        XCTAssertLessThanOrEqual(pip.frame.width, 176)
        XCTAssertTrue(app.buttons["reorientMap"].isHittable)
        XCTAssertTrue(app.buttons["startRide"].isHittable)
        attachScreenshot(app, name: "Navigation radar expanded")

        let recenter = app.buttons["reorientMap"]
        // The phone's floating AssistiveTouch button overlaps this control's center.
        recenter.coordinate(withNormalizedOffset: CGVector(dx: 0.25, dy: 0.9)).tap()
        expectation(for: NSPredicate(format: "value == %@", "Following iPhone heading"), evaluatedWith: recenter)
        waitForExpectations(timeout: 5)
        let map = app.otherElements["rideMap"].firstMatch
        let originalFrame = pip.frame
        let panelCenter = pip.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        panelCenter.press(forDuration: 0.1, thenDragTo: panelCenter.withOffset(CGVector(dx: -100, dy: 70)))
        XCTAssertLessThan(pip.frame.minX, originalFrame.minX - 50)
        XCTAssertGreaterThan(pip.frame.minY, originalFrame.minY + 30)
        XCTAssertTrue((pip.value as? String)?.hasPrefix("Expanded") == true)
        XCTAssertEqual(recenter.value as? String, "Following iPhone heading", "Dragging radar must not pan the map")
        attachScreenshot(app, name: "Navigation radar floating")

        pip.tap()
        expectMode("Minimized", in: pip)
        XCTAssertEqual(pip.frame.width, expandedSide / 4, accuracy: 1)
        XCTAssertEqual(pip.frame.height, expandedSide / 4, accuracy: 1)
        XCTAssertFalse(app.buttons["closeRadarDetails"].exists)
        attachScreenshot(app, name: "Navigation radar minimized")

        let miniCenter = pip.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        miniCenter.press(forDuration: 0.1, thenDragTo: map.coordinate(withNormalizedOffset: CGVector(dx: 0.98, dy: 0.98)))
        XCTAssertTrue((pip.value as? String)?.hasPrefix("Minimized") == true)
        XCTAssertEqual(recenter.value as? String, "Following iPhone heading")
        XCTAssertLessThanOrEqual(pip.frame.maxX, map.frame.maxX - 10)
        XCTAssertLessThanOrEqual(pip.frame.maxY, recenter.frame.minY - 8)
        let minimizedCorner = CGPoint(x: pip.frame.maxX, y: pip.frame.maxY)
        pip.tap()
        expectMode("Expanded", in: pip)
        XCTAssertEqual(pip.frame.width, expandedSide, accuracy: 1)
        XCTAssertEqual(pip.frame.maxX, minimizedCorner.x, accuracy: 1)
        XCTAssertEqual(pip.frame.maxY, minimizedCorner.y, accuracy: 1)
        XCTAssertFalse(app.buttons["closeRadarDetails"].exists)

        let dragStart = map.coordinate(withNormalizedOffset: CGVector(dx: 0.4, dy: 0.65))
        let dragEnd = map.coordinate(withNormalizedOffset: CGVector(dx: 0.15, dy: 0.65))
        dragStart.press(forDuration: 0.1, thenDragTo: dragEnd)
        expectation(for: NSPredicate(format: "value == %@", "Not following"), evaluatedWith: recenter)
        waitForExpectations(timeout: 5)

        pip.tap()
        expectMode("Minimized", in: pip)
        let savedFrame = pip.frame
        toggle.tap()
        XCTAssertFalse(pip.exists)
        toggle.tap()
        expectMode("Minimized", in: pip)
        XCTAssertEqual(pip.frame.minX, savedFrame.minX, accuracy: 1)
        XCTAssertEqual(pip.frame.minY, savedFrame.minY, accuracy: 1)
        app.tabBars.buttons["Settings"].tap()
        XCTAssertFalse(pip.exists)
        app.tabBars.buttons["Navigation"].tap()
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        expectMode("Minimized", in: pip)
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        expectMode("Minimized", in: pip)
        XCTAssertEqual(toggle.value as? String, "On")
        XCUIDevice.shared.orientation = .landscapeLeft
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        if pip.exists {
            XCTAssertTrue(map.frame.contains(pip.frame))
            pip.tap()
            expectMode("Expanded", in: pip)
            XCTAssertTrue(map.frame.contains(pip.frame))
            attachScreenshot(app, name: "Navigation radar landscape")
        }
        XCUIDevice.shared.orientation = .portrait
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        app.terminate()
        app.launch()
        XCTAssertTrue(pip.waitForExistence(timeout: 15))
        expectMode("Expanded", in: pip)
        toggle.tap()
        app.terminate()
        app.launch()
        XCTAssertTrue(toggle.waitForExistence(timeout: 15))
        XCTAssertEqual(toggle.value as? String, "Off")
        XCTAssertFalse(pip.exists)
        #endif
    }

    @MainActor
    private func expectMode(_ mode: String, in panel: XCUIElement) {
        expectation(for: NSPredicate(format: "value BEGINSWITH %@", mode), evaluatedWith: panel)
        waitForExpectations(timeout: 5)
    }

    @MainActor
    private func attachScreenshot(_ app: XCUIApplication, name: String) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = name
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }
}
