import XCTest

final class TelemetryUITests: XCTestCase {
    @MainActor
    func testSensorStatusTabWithAutomaticSharing() throws {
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
        let indicators = ["telemetry-gps", "telemetry-uwb", "telemetry-lora", "telemetry-radar"].map {
            app.descendants(matching: .any).matching(identifier: $0).firstMatch
        }
        for (index, name) in ["gps", "uwb", "lora", "radar"].enumerated() {
            if !indicators[index].isHittable { app.swipeUp() }
            XCTAssertTrue(indicators[index].waitForExistence(timeout: 5))
            for field in ["device", "data"] {
                let item = app.descendants(matching: .any).matching(identifier: "telemetry-\(name)-\(field)").firstMatch
                XCTAssertTrue(item.exists)
                XCTAssertFalse((item.value as? String ?? "").isEmpty)
            }
        }
        app.swipeDown()
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Telemetry sensor status on iPhone"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let settings = app.tabBars.buttons["Settings"]
        settings.tap()
        XCTAssertFalse(app.switches["shareTeamGPS"].exists)
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        telemetry.tap()
        XCTAssertTrue(indicators[1].waitForExistence(timeout: 5))
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(indicators[0].waitForExistence(timeout: 5))
        XCTAssertTrue(telemetry.isSelected)
        settings.tap()
        XCTAssertFalse(app.switches["shareTeamGPS"].exists)
        XCTAssertTrue(app.staticTexts["Sharing on"].waitForExistence(timeout: 10))
        app.tabBars.buttons["Metrics"].tap()
        telemetry.tap()
        XCTAssertTrue(indicators[2].waitForExistence(timeout: 5))
        #endif
    }
}
