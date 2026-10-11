import XCTest

final class TeamUITests: XCTestCase {
    @MainActor
    func testSettingsSharingAndNavigation() throws {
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
        XCTAssertEqual(app.tabBars.buttons.count, 3)
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 5))
        settings.tap()
        let toggle = app.switches["shareTeamGPS"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 5))
        let initiallySharing = toggle.value as? String == "1"
        defer {
            settings.tap()
            if (toggle.value as? String == "1") != initiallySharing {
                toggle.switches.firstMatch.tap()
            }
        }
        if !initiallySharing { toggle.switches.firstMatch.tap() }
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
        settings.tap()
        XCTAssertEqual(toggle.value as? String, "1")
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Sharing off"].firstMatch.waitForExistence(timeout: 5))
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertEqual(toggle.value as? String, "0")
        app.terminate()
        app.launchArguments = ["--pi-settings"]
        app.launch()
        XCTAssertTrue(toggle.waitForExistence(timeout: 15))
        XCTAssertEqual(toggle.value as? String, "0")
        toggle.switches.firstMatch.tap()
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertEqual(toggle.value as? String, "1")
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "GPS sharing in Settings on device"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        #endif
    }
}
