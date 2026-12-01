import XCTest

final class SimulationUITests: XCTestCase {
    private var url: String { ProcessInfo.processInfo.environment["ARGOS_SIMULATOR_URL"] ?? "" }
    private var token: String { ProcessInfo.processInfo.environment["ARGOS_SIM_TOKEN"] ?? "argos-simulation-only" }

    override func setUp() { continueAfterFailure = false }

    override func tearDown() async throws {
        if !url.isEmpty { try? await scenario("healthy") }
    }

    private func scenario(_ name: String) async throws {
        _ = try await request("sim/control", body: ["scenario": name])
    }

    private func request(_ path: String, body: [String: Any]? = nil) async throws -> Data {
        var request = URLRequest(url: URL(string: url + "/" + path)!)
        request.timeoutInterval = 5
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let body {
            request.httpMethod = "POST"
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 200)
        return data
    }

    @MainActor
    func testFullReferenceBikeRouteRemainsVisibleAfterRelaunch() async throws {
        guard !url.isEmpty, ProcessInfo.processInfo.environment["ARGOS_FULL_ROUTE_TEST"] == "1" else {
            throw XCTSkip("Opt-in four-minute route check: set ARGOS_FULL_ROUTE_TEST=1 and start argos-sensor-sim serve --once.")
        }
        struct Status: Decodable { let loop: Bool; let speedKmh: Double; let distanceM: Double }
        struct Phone: Decodable { let lat: Double; let lon: Double; let speedMps: Double }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let status = try decoder.decode(Status.self, from: await request("sim/status"))
        XCTAssertFalse(status.loop)
        XCTAssertEqual(status.speedKmh, 18)
        XCTAssertEqual(status.distanceM, 1189.4, accuracy: 2)
        let app = XCUIApplication()
        app.launchArguments = ["--pi-simulator", url, "--reset-simulated-ride"]
        app.launchEnvironment["ARGOS_SIM_TOKEN"] = token
        app.launch()
        XCTAssertTrue(app.staticTexts["simulationBanner"].waitForExistence(timeout: 15))
        try await scenario("healthy")
        _ = try await request("sim/restart", body: [:])
        try await Task.sleep(for: .seconds(2))
        app.buttons["startRide"].tap()
        XCTAssertTrue(app.buttons["pauseRide"].waitForExistence(timeout: 5))
        // The app already polls GPS. Wait for travel time instead of opening a
        // second polling stream over the device's network for the whole ride.
        try await Task.sleep(for: .seconds(status.distanceM / (status.speedKmh / 3.6) + 2))
        let phone = try decoder.decode(Phone.self, from: await request("sim/phone"))
        XCTAssertEqual(phone.speedMps, 0)
        XCTAssertEqual(phone.lat, 37.657506, accuracy: 0.000001)
        XCTAssertEqual(phone.lon, 126.766872, accuracy: 0.000001)
        app.buttons["pauseRide"].tap()
        app.buttons["Finish"].tap()
        app.buttons["Finish ride"].tap()
        let route = app.buttons["showRecordedRoute"]
        XCTAssertTrue(route.waitForExistence(timeout: 5))
        route.tap()
        let saved = try XCTUnwrap(route.value as? String)
        let kilometers = try XCTUnwrap(saved.split(separator: " ").first.flatMap { Double(String($0)) })
        XCTAssertTrue((1.14...1.20).contains(kilometers), "Expected the complete path; recorded \(saved)")
        XCTAssertTrue(element("recordedRouteStart", in: app).waitForExistence(timeout: 5))
        XCTAssertTrue(element("recordedRouteEnd", in: app).waitForExistence(timeout: 5))
        let radar = element("rearRadarPIP", in: app)
        if (radar.value as? String)?.contains("Expanded") == true { radar.tap() }
        capture("Full OSRM bike route recorded from live HTTP GPS")
        app.terminate()
        app.launchArguments = ["--pi-simulator", url]
        app.launch()
        XCTAssertTrue(app.buttons["startRide"].waitForExistence(timeout: 15))
        XCTAssertEqual(app.buttons["showRecordedRoute"].value as? String, saved)
        XCTAssertTrue(element("recordedRouteEnd", in: app).waitForExistence(timeout: 5))
        capture("Full bike route restored after relaunch")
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
        guard !url.isEmpty else {
            throw XCTSkip("Set ARGOS_SIMULATOR_URL and start argos-sensor-sim serve --phone-udp; see docs/SIMULATION.md.")
        }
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

        try await scenario("radar-danger")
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

        try await scenario("radar-stale")
        waitValue(radar, contains: "Stale, last reading: Urgent approach")
        XCTAssertFalse(app.staticTexts["Unavailable"].exists)
        radar.tap()
        waitValue(radar, contains: "Minimized")
        radar.tap()
        waitValue(radar, contains: "Expanded")
        try await scenario("radar-empty")
        waitValue(radar, contains: "No targets")
        XCTAssertFalse(app.staticTexts["No targets"].exists)

        try await scenario("offscreen")
        XCTAssertTrue(element("teamMapEdge-rider2", in: app).waitForExistence(timeout: 10))
        capture("Simulated off-screen rider direction")
        try await scenario("healthy")
        app.tabBars.buttons["Telemetry"].tap()
        func telemetryData(_ sensor: String) -> XCUIElement {
            let item = element("telemetry-" + sensor + "-data", in: app)
            for _ in 0..<3 where !item.isHittable { app.swipeDown() }
            for _ in 0..<5 where !item.isHittable { app.swipeUp() }
            return item
        }
        for name in ["gps", "uwb", "lora", "radar"] {
            waitValue(telemetryData(name), contains: "Live")
        }
        XCTAssertTrue(banner.isHittable)
        capture("Simulated telemetry all sensors receiving")
        for (name, sensor) in [("gps-loss", "gps"), ("uwb-loss", "uwb"), ("lora-loss", "lora"), ("radar-stale", "radar")] {
            XCTAssertTrue(app.tabBars.buttons["Telemetry"].isSelected, "Keep the test device on the tab selected by the test.")
            try await scenario(name)
            waitValue(telemetryData(sensor), contains: sensor == "gps" ? "Waiting" : "Stale")
            try await scenario("healthy")
            waitValue(telemetryData(sensor), contains: "Live")
        }
        try await scenario("offline")
        for name in ["gps", "uwb", "lora", "radar"] {
            waitValue(telemetryData(name), contains: "Unavailable")
        }
        capture("Simulated telemetry during Pi outage")
        try await scenario("healthy")
        for name in ["gps", "uwb", "lora", "radar"] {
            waitValue(telemetryData(name), contains: "Live")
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
        // A lost UWB range turns stale eight seconds after the simulated Pi's last datagram.
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: element)], timeout: 15), .completed,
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
