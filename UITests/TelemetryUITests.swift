import XCTest

final class TelemetryUITests: XCTestCase {
    @MainActor
    func testSensorStatusTabAndSharingPreference() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical iPhone.")
        #else
        let app = XCUIApplication()
        app.launchArguments = ["--telemetry"]
        app.launch()
        let telemetry = app.tabBars.buttons["Telemetry"]
        guard telemetry.waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing Google session.")
        }
        XCTAssertEqual(app.tabBars.buttons.allElementsBoundByIndex.map(\.label),
                       ["Navigation", "Metrics", "Telemetry", "Settings"])
        XCTAssertTrue(telemetry.isSelected)
        let indicators = ["telemetry-gps", "telemetry-uwb", "telemetry-radar"].map {
            app.descendants(matching: .any).matching(identifier: $0).firstMatch
        }
        for indicator in indicators {
            XCTAssertTrue(indicator.waitForExistence(timeout: 5))
            XCTAssertTrue(["Receiving data", "No current data"].contains(indicator.value as? String ?? ""))
        }
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Telemetry sensor status on iPhone"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let settings = app.tabBars.buttons["Settings"]
        settings.tap()
        let sharing = app.switches["shareTeamGPS"]
        XCTAssertTrue(sharing.waitForExistence(timeout: 5))
        let initiallySharing = sharing.value as? String == "1"
        defer {
            settings.tap()
            if (sharing.value as? String == "1") != initiallySharing { sharing.switches.firstMatch.tap() }
        }
        if initiallySharing { sharing.switches.firstMatch.tap() }
        telemetry.tap()
        expectation(for: NSPredicate(format: "value == %@", "No current data"), evaluatedWith: indicators[1])
        waitForExpectations(timeout: 5)
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(indicators[0].waitForExistence(timeout: 5))
        XCTAssertTrue(telemetry.isSelected)
        settings.tap()
        XCTAssertEqual(sharing.value as? String, "0", "Telemetry must not enable GPS sharing")
        app.tabBars.buttons["Metrics"].tap()
        telemetry.tap()
        XCTAssertTrue(indicators[2].waitForExistence(timeout: 5))
        #endif
    }
}
