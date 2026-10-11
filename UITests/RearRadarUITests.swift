import XCTest

final class RearRadarUITests: XCTestCase {
    @MainActor
    func testRadarToggleDetailsAndPersistence() throws {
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
            if app.buttons["closeRadarDetails"].exists { app.buttons["closeRadarDetails"].tap() }
            app.tabBars.buttons["Navigation"].tap()
            if (toggle.value as? String == "On") != initiallyVisible { toggle.tap() }
        }
        XCTAssertFalse(app.tabBars.buttons["Optics"].exists)
        XCTAssertEqual(app.tabBars.buttons.count, 3)
        if !initiallyVisible { toggle.tap() }
        let pip = app.buttons["rearRadarPIP"]
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        XCTAssertEqual(pip.frame.width, pip.frame.height, accuracy: 1)
        XCTAssertLessThanOrEqual(pip.frame.width, 176)
        XCTAssertTrue(app.buttons["reorientMap"].isHittable)
        XCTAssertTrue(app.buttons["startRide"].isHittable)
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Navigation with rear radar picture-in-picture"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let recenter = app.buttons["reorientMap"]
        // The phone's floating AssistiveTouch button overlaps this control's center.
        recenter.coordinate(withNormalizedOffset: CGVector(dx: 0.25, dy: 0.9)).tap()
        expectation(for: NSPredicate(format: "value == %@", "Following iPhone heading"), evaluatedWith: recenter)
        waitForExpectations(timeout: 5)
        let map = app.otherElements["rideMap"].firstMatch
        let dragStart = map.coordinate(withNormalizedOffset: CGVector(dx: 0.4, dy: 0.65))
        let dragEnd = map.coordinate(withNormalizedOffset: CGVector(dx: 0.15, dy: 0.65))
        dragStart.press(forDuration: 0.1, thenDragTo: dragEnd)
        expectation(for: NSPredicate(format: "value == %@", "Not following"), evaluatedWith: recenter)
        waitForExpectations(timeout: 5)

        pip.tap()
        let close = app.buttons["closeRadarDetails"]
        XCTAssertTrue(close.waitForExistence(timeout: 5))
        let availability = app.staticTexts.matching(NSPredicate(format: "label IN %@", ["LIVE", "UNAVAILABLE"])).firstMatch
        XCTAssertTrue(availability.waitForExistence(timeout: 5))
        close.tap()
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        toggle.tap()
        XCTAssertFalse(pip.exists)
        toggle.tap()
        app.tabBars.buttons["Settings"].tap()
        XCTAssertFalse(pip.exists)
        app.tabBars.buttons["Navigation"].tap()
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(pip.waitForExistence(timeout: 5))
        XCTAssertEqual(toggle.value as? String, "On")
        app.terminate()
        app.launch()
        XCTAssertTrue(pip.waitForExistence(timeout: 15))
        toggle.tap()
        app.terminate()
        app.launch()
        XCTAssertTrue(toggle.waitForExistence(timeout: 15))
        XCTAssertEqual(toggle.value as? String, "Off")
        XCTAssertFalse(pip.exists)
        #endif
    }
}
