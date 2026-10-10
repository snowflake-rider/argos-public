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
        XCTAssertTrue(app.staticTexts["Pi connected"].waitForExistence(timeout: 15),
                      "Authenticated Pi connection did not succeed.")
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Pi settings connected"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        #endif
    }
}
