import XCTest

final class TeamUITests: XCTestCase {
    @MainActor
    func testTeamToggleAndNavigation() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical phone and paired Pi.")
        #else
        let app = XCUIApplication()
        app.launch()
        let toggle = app.switches["shareTeamGPS"]
        guard toggle.waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing Google session.")
        }
        let enabled = NSPredicate(format: "enabled == true")
        expectation(for: enabled, evaluatedWith: toggle)
        waitForExpectations(timeout: 15)
        XCTAssertEqual(toggle.value as? String, "0")
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        app.tabBars.buttons["Navigation"].tap()
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 5))
        let distance = app.staticTexts["teamDistance-rider2"]
        XCTAssertTrue(distance.waitForExistence(timeout: 10))
        XCTAssertTrue(distance.label == "No recent UWB data" || distance.label.hasPrefix("UWB · "))
        let navigationScreenshot = XCTAttachment(screenshot: app.screenshot())
        navigationScreenshot.name = "Navigation teammate and UWB distance card"
        navigationScreenshot.lifetime = .keepAlways
        add(navigationScreenshot)
        app.tabBars.buttons["Team"].tap()
        XCTAssertEqual(toggle.value as? String, "1")
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Sharing off"].waitForExistence(timeout: 5))
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Team tab on device"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        #endif
    }
}
