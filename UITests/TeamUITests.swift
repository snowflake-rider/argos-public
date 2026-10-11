import XCTest

final class TeamUITests: XCTestCase {
    @MainActor
    func testAutomaticSharingHasNoToggleAndResumesAfterRelaunch() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical phone and paired Pi.")
        #else
        let app = XCUIApplication()
        app.launch()
        let settings = app.tabBars.buttons["Settings"]
        guard settings.waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing Google session.")
        }
        XCTAssertFalse(app.tabBars.buttons["Team"].exists)
        XCTAssertFalse(app.tabBars.buttons["Optics"].exists)
        XCTAssertEqual(app.tabBars.buttons.count, 4)
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 5))
        settings.tap()
        let toggle = app.switches["shareTeamGPS"]
        XCTAssertFalse(toggle.exists)
        XCTAssertFalse(app.switches["Share my GPS"].exists)
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        let distance = app.staticTexts["teamDistance-rider2"]
        XCTAssertTrue(distance.waitForExistence(timeout: 10))
        XCTAssertTrue(distance.label == "No recent UWB data" || distance.label.hasPrefix("UWB · "))
        app.tabBars.buttons["Navigation"].tap()
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 5))
        XCTAssertFalse(distance.exists)
        XCTAssertFalse(app.buttons["teamDistance-rider2"].exists)
        let riderIndicator = app.descendants(matching: .any).matching(NSPredicate(
            format: "identifier IN %@", ["teamMapMarker-rider2", "teamMapEdge-rider2"])).firstMatch
        if riderIndicator.exists { XCTAssertTrue(riderIndicator.label.contains("Rider 2")) }
        let navigationScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        navigationScreenshot.name = "Navigation orange teammate marker or edge glow"
        navigationScreenshot.lifetime = .keepAlways
        add(navigationScreenshot)
        settings.tap()
        XCTAssertFalse(toggle.exists)
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        app.terminate()
        app.launchArguments = ["--pi-settings"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 15))
        XCTAssertFalse(toggle.exists)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Automatic GPS sharing without a toggle"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        #endif
    }
}
