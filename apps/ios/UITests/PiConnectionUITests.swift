import XCTest

/// Hardware check: requires an existing real Google session and connected Pi.
final class PiConnectionUITests: XCTestCase {
    @MainActor
    func testAuthenticatedConnectShowsGreenStatus() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical phone and its Tailscale Pi.")
        #else
        let app = XCUIApplication()
        app.launchArguments = ["--pi-settings"]
        app.launch()
        let connect = app.buttons["connectPi"]
        guard connect.waitForExistence(timeout: 15) else {
            throw XCTSkip("Complete Google sign-in on this phone before the hardware check.")
        }
        XCTAssertTrue(app.textFields["piAddress"].exists)
        XCTAssertTrue(connect.isEnabled, "Provision this Pi's API token before connecting.")
        connect.tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "piTeamVerified").firstMatch
            .waitForExistence(timeout: 15), "The Pi team API did not verify the saved token.")
        XCTAssertTrue(app.staticTexts["Pi connected"].waitForExistence(timeout: 15),
                      "Authenticated Pi connection did not succeed.")
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Pi settings connected"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        app.tabBars.buttons["Navigation"].tap()
        let radarToggle = app.buttons["toggleRearRadar"]
        XCTAssertTrue(radarToggle.waitForExistence(timeout: 5))
        if radarToggle.value as? String == "Off" { radarToggle.tap() }
        XCTAssertEqual(radarToggle.value as? String, "On")
        let radar = app.descendants(matching: .any).matching(identifier: "rearRadarPIP").firstMatch
        XCTAssertTrue(radar.waitForExistence(timeout: 5))
        let navigation = XCTAttachment(screenshot: app.screenshot())
        navigation.name = "Paired Pi with rear radar visible"
        navigation.lifetime = .keepAlways
        add(navigation)
        #endif
    }
}
