import XCTest

final class MetricsUITests: XCTestCase {
    @MainActor
    func testCurrentAndAllRideMetricsSurviveTabChangesAndRelaunch() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical iPhone.")
        #else
        let app = XCUIApplication()
        app.launchArguments = ["--metrics"]
        app.launch()
        let tab = app.tabBars.buttons["Metrics"]
        guard tab.waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing Google session.")
        }
        XCTAssertTrue(tab.isSelected)
        XCTAssertTrue(app.staticTexts["Current ride"].exists)
        XCTAssertTrue(app.staticTexts["All rides"].exists)
        var savedValues: [String: String] = [:]
        for section in ["currentRide", "allRides"] {
            for metric in ["distance", "maxSpeed", "averageSpeed"] {
                let id = section + "-" + metric
                let element = app.descendants(matching: .any).matching(identifier: id).firstMatch
                XCTAssertTrue(element.waitForExistence(timeout: 5))
                let value = try XCTUnwrap(element.value as? String)
                if metric == "distance" { XCTAssertTrue(value.hasSuffix(" km")) }
                else { XCTAssertTrue(value == "No data" || value.hasSuffix(" km/h")) }
                savedValues[id] = value
            }
        }
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Current ride and all rides on iPhone"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        for name in ["Navigation", "Telemetry", "Settings"] {
            app.tabBars.buttons[name].tap()
            tab.tap()
            XCTAssertTrue(tab.isSelected)
        }
        app.terminate()
        app.launch()
        XCTAssertTrue(tab.waitForExistence(timeout: 15))
        for (id, value) in savedValues where id.hasPrefix("allRides") {
            let element = app.descendants(matching: .any).matching(identifier: id).firstMatch
            XCTAssertTrue(element.waitForExistence(timeout: 5))
            XCTAssertEqual(element.value as? String, value)
        }
        #endif
    }
}
