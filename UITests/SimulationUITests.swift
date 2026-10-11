import XCTest

final class SimulationUITests: XCTestCase {
    private var url: String { ProcessInfo.processInfo.environment["ARGOS_SIMULATOR_URL"] ?? "" }
    private var token: String { ProcessInfo.processInfo.environment["ARGOS_SIM_TOKEN"] ?? "argos-simulation-only" }

    override func setUp() { continueAfterFailure = false }

    override func tearDown() async throws {
        if !url.isEmpty { try? await phase("healthy") }
    }

    private func phase(_ name: String) async throws {
        var request = URLRequest(url: URL(string: url + "/sim/control")!)
        request.httpMethod = "POST"
        request.timeoutInterval = 5
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["phase": name])
        let (_, response) = try await URLSession.shared.data(for: request)
        XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 200)
    }

    @MainActor
    func testSimulationBannerRemainsVisibleAcrossTabs() throws {
        guard !url.isEmpty else { throw XCTSkip("Requires the local simulator and an existing real Google session.") }
        let app = XCUIApplication()
        app.launchArguments = ["--pi-simulator", url]
        app.launchEnvironment["ARGOS_SIM_TOKEN"] = token
        app.launch()
        XCTAssertTrue(app.staticTexts["simulationBanner"].waitForExistence(timeout: 15))
        let firstFrame = app.staticTexts["simulationBanner"].frame
        for tab in ["Navigation", "Telemetry", "Metrics", "Settings"] {
            app.tabBars.buttons[tab].tap()
            let banner = app.staticTexts["simulationBanner"]
            XCTAssertTrue(banner.isHittable)
            XCTAssertEqual(banner.frame.minY, firstFrame.minY, accuracy: 1)
            capture("Simulation banner on " + tab)
        }
    }

    @MainActor
    func testSimulatedRideTelemetryDropoutsRadarAndRealDataIsolation() async throws {
        guard !url.isEmpty else { throw XCTSkip("Set ARGOS_SIMULATOR_URL and start tools/argos-sim serve.") }
        let app = XCUIApplication()
        app.launchArguments = ["--metrics"]
        app.launch()
        guard app.tabBars.buttons["Metrics"].waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing real Google session. Simulation never bypasses sign-in.")
        }
        XCTAssertFalse(app.staticTexts["simulationBanner"].exists)
        let ids = ["allRides-distance", "allRides-maxSpeed", "allRides-averageSpeed"]
        let actualTotals = ids.map { element($0, in: app).value as? String }
        XCTAssertTrue(actualTotals.allSatisfy { $0 != nil })
        app.terminate()

        try await phase("radar-danger")
        app.launchArguments = ["--pi-simulator", url, "--reset-simulated-ride"]
        app.launchEnvironment["ARGOS_SIM_TOKEN"] = token
        app.launch()
        XCTAssertTrue(app.staticTexts["simulationBanner"].waitForExistence(timeout: 15))
        let radar = element("rearRadarPIP", in: app)
        XCTAssertTrue(radar.waitForExistence(timeout: 10))
        waitValue(radar, contains: "Urgent approach")
        XCTAssertTrue(element("teamMapMarker-rider2", in: app).waitForExistence(timeout: 10))
        app.buttons["startRide"].tap()
        XCTAssertTrue(app.buttons["pauseRide"].waitForExistence(timeout: 5))
        try await Task.sleep(for: .seconds(4))
        let banner = app.staticTexts["simulationBanner"]
        XCTAssertTrue(banner.isHittable)
        XCTAssertLessThanOrEqual(banner.frame.maxY, element("rideStatistics", in: app).frame.minY + 1)
        capture("Simulated Ilsan ride with rider and rear radar")

        try await phase("radar-stale")
        waitValue(radar, contains: "Stale, last reading: Urgent approach")
        XCTAssertFalse(app.staticTexts["Unavailable"].exists)
        radar.tap()
        waitValue(radar, contains: "Minimized")
        radar.tap()
        waitValue(radar, contains: "Expanded")
        try await phase("radar-empty")
        waitValue(radar, contains: "No targets")
        XCTAssertFalse(app.staticTexts["No targets"].exists)

        try await phase("offscreen")
        XCTAssertTrue(element("teamMapEdge-rider2", in: app).waitForExistence(timeout: 10))
        capture("Simulated off-screen rider direction")
        try await phase("healthy")
        app.tabBars.buttons["Telemetry"].tap()
        for name in ["gps", "uwb", "radar"] {
            waitValue(element("telemetry-" + name, in: app), contains: "Receiving data")
        }
        XCTAssertTrue(banner.isHittable)
        capture("Simulated telemetry all sensors receiving")
        for (name, sensor) in [("gps-loss", "gps"), ("uwb-loss", "uwb"), ("radar-stale", "radar")] {
            XCTAssertTrue(app.tabBars.buttons["Telemetry"].isSelected, "Keep the test device on the tab selected by the test.")
            try await phase(name)
            waitValue(element("telemetry-" + sensor, in: app), contains: "No current data")
            try await phase("healthy")
            waitValue(element("telemetry-" + sensor, in: app), contains: "Receiving data")
        }
        try await phase("offline")
        for name in ["gps", "uwb", "radar"] {
            waitValue(element("telemetry-" + name, in: app), contains: "No current data")
        }
        capture("Simulated telemetry during Pi outage")
        try await phase("healthy")
        for name in ["gps", "uwb", "radar"] {
            waitValue(element("telemetry-" + name, in: app), contains: "Receiving data")
        }
        app.tabBars.buttons["Metrics"].tap()
        let current = element("currentRide-distance", in: app)
        XCTAssertNotEqual(current.value as? String, "0.00 km")
        XCTAssertEqual(element("allRides-distance", in: app).value as? String, current.value as? String)
        XCTAssertEqual(element("currentRide-maxSpeed", in: app).value as? String, "18.0 km/h")
        capture("Simulated ride metrics")
        app.tabBars.buttons["Navigation"].tap()
        app.buttons["pauseRide"].tap()
        let route = app.buttons["showRecordedRoute"]
        XCTAssertTrue(route.waitForExistence(timeout: 5))
        let savedDistance = route.value as? String
        XCTAssertNotEqual(savedDistance, "0.00 km recorded")
        route.tap()
        XCTAssertTrue(element("recordedRouteStart", in: app).waitForExistence(timeout: 5))
        XCTAssertTrue(element("recordedRouteEnd", in: app).waitForExistence(timeout: 5))
        capture("Recorded trail framed on Navigation")
        app.terminate()

        app.launchArguments = ["--pi-simulator", url]
        app.launch()
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 15))
        XCTAssertEqual(app.buttons["startRide"].label, "Resume")
        XCTAssertEqual(app.buttons["showRecordedRoute"].value as? String, savedDistance)
        XCTAssertTrue(element("recordedRouteStart", in: app).waitForExistence(timeout: 5))
        capture("Saved route restored after relaunch")
        app.buttons["startRide"].tap()
        XCTAssertTrue(app.buttons["pauseRide"].waitForExistence(timeout: 5))
        try await Task.sleep(for: .seconds(4))
        app.buttons["pauseRide"].tap()
        app.buttons["Finish"].tap()
        app.buttons["Finish ride"].tap()
        let finishedDistance = app.buttons["showRecordedRoute"].value as? String
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 15))
        XCTAssertEqual(app.buttons["startRide"].label, "Start")
        XCTAssertEqual(app.buttons["showRecordedRoute"].value as? String, finishedDistance)
        XCTAssertTrue(element("recordedRouteEnd", in: app).waitForExistence(timeout: 5))
        capture("Finished route remains after relaunch")
        app.terminate()

        app.launchArguments = ["--metrics"]
        app.launchEnvironment = [:]
        app.launch()
        XCTAssertTrue(app.tabBars.buttons["Metrics"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.staticTexts["simulationBanner"].exists)
        XCTAssertEqual(ids.map { element($0, in: app).value as? String }, actualTotals)
    }

    @MainActor
    private func element(_ id: String, in app: XCUIApplication) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    @MainActor
    private func waitValue(_ element: XCUIElement, contains value: String) {
        let predicate = NSPredicate { _, _ in (element.value as? String)?.contains(value) == true }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: element)], timeout: 10), .completed,
                       "Expected \(value); actual: \(String(describing: element.value))")
    }

    @MainActor
    private func capture(_ name: String) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = name
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }
}
