import XCTest

final class HistoryUITests: XCTestCase {
    @MainActor
    func testSignedInHistoryOnIPhone() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Verifies the signed-in iPhone against the deployed API.")
        #else
        let app = XCUIApplication()
        app.launchArguments = ["--history"]
        app.launch()
        guard app.tabBars.buttons["History"].waitForExistence(timeout:20) else {
            throw XCTSkip("A real Google session is required.")
        }
        let ride = app.buttons.matching(NSPredicate(format:"identifier BEGINSWITH %@",
            "historyRide-")).firstMatch
        guard ride.waitForExistence(timeout:15) else { throw XCTSkip("Requires a saved ride for this account.") }
        ride.tap()
        let slider = app.sliders["historyTimeline"]
        XCTAssertTrue(slider.waitForExistence(timeout:15))
        XCTAssertTrue(slider.isEnabled)
        let time = app.staticTexts["historySelectedTime"]
        let initial = time.label
        slider.adjust(toNormalizedSliderPosition:0.5)
        XCTAssertNotEqual(time.label,initial)
        let point = app.descendants(matching:.any).matching(identifier:"historyPlaybackPosition").firstMatch
        XCTAssertTrue(point.exists)
        let image = XCTAttachment(screenshot:app.screenshot())
        image.name = "History · saved PostgreSQL ride on iPhone"; image.lifetime = .keepAlways; add(image)
        #endif
    }

    @MainActor
    func testSessionMapScrubberAndTabs() throws {
        #if targetEnvironment(simulator)
        let app = XCUIApplication()
        // Keep the preview offline. An explicit invalid simulator address
        // prevents the other tabs from falling back to a saved hardware Pi.
        app.launchArguments = ["--history-preview", "--history", "--pi-simulator", "offline"]
        app.launch()
        XCTAssertTrue(app.tabBars.buttons["History"].waitForExistence(timeout:15))
        for title in ["Navigation", "Metrics", "Telemetry", "Settings"] {
            XCTAssertTrue(app.tabBars.buttons[title].exists)
        }
        let ride = app.descendants(matching:.any).matching(identifier:"historyRide-00000000-0000-4000-8000-000000000001").firstMatch
        XCTAssertTrue(ride.waitForExistence(timeout:10))
        XCTAssertTrue(ride.label.contains("Includes simulated data"))
        ride.tap()
        let slider = app.sliders["historyTimeline"]
        XCTAssertTrue(slider.waitForExistence(timeout:10))
        XCTAssertTrue(app.descendants(matching:.any).matching(identifier:"historySimulation").firstMatch.exists)
        let time = app.staticTexts["historySelectedTime"]
        let initial = time.label
        let point = app.descendants(matching:.any).matching(identifier:"historyPlaybackPosition").firstMatch
        XCTAssertTrue(point.waitForExistence(timeout:5))
        let initialPosition = point.value as? String
        slider.adjust(toNormalizedSliderPosition:0.5)
        XCTAssertNotEqual(time.label, initial)
        XCTAssertNotEqual(point.value as? String, initialPosition)
        let middle = XCTAttachment(screenshot:app.screenshot())
        middle.name = "History · route and timeline midpoint"; middle.lifetime = .keepAlways; add(middle)
        slider.adjust(toNormalizedSliderPosition:1)
        XCTAssertNotEqual(time.label,initial)
        app.buttons["historyJumpToEnd"].tap()
        XCTAssertEqual(time.label,app.buttons["historyJumpToEnd"].value as? String)
        app.buttons["historyJumpToStart"].tap()
        XCTAssertEqual(time.label,initial)
        XCUIDevice.shared.orientation = .landscapeLeft
        let rotated = expectation(for:NSPredicate { _, _ in app.frame.width > app.frame.height }, evaluatedWith:app)
        wait(for:[rotated],timeout:5)
        slider.adjust(toNormalizedSliderPosition:0.35)
        XCTAssertTrue(slider.isHittable)
        XCTAssertGreaterThan(slider.frame.minX, app.frame.midX)
        XCTAssertLessThanOrEqual(slider.frame.maxX, app.frame.maxX)
        XCTAssertLessThanOrEqual(slider.frame.maxY, app.frame.maxY)
        let landscape = XCTAttachment(screenshot:XCUIScreen.main.screenshot())
        landscape.name = "History · landscape"; landscape.lifetime = .keepAlways; add(landscape)
        XCUIDevice.shared.orientation = .portrait
        app.navigationBars.buttons.element(boundBy:0).tap()
        XCTAssertTrue(ride.waitForExistence(timeout:5))
        app.tabBars.buttons["Settings"].tap()
        let notice = app.staticTexts["phoneLocationSharingNotice"]
        XCTAssertTrue(notice.waitForExistence(timeout: 5))
        XCTAssertTrue(notice.label.contains("Outside a ride"))
        XCTAssertTrue(notice.label.contains("teammate"))
        #else
        throw XCTSkip("Offline history UI fixture is simulator-only.")
        #endif
    }
}
