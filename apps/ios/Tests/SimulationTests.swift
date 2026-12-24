#if DEBUG
import XCTest
import CoreLocation
@testable import Argos

@MainActor
final class SimulationTests: XCTestCase {
    func testSimulationIsExplicitAndMalformedArgumentsNeverSelectRealPi() throws {
        XCTAssertNil(PiSimulation.configuration(arguments: ["Argos"], environment: [:]))
        let configured = try XCTUnwrap(PiSimulation.configuration(arguments: ["Argos", "--pi-simulator", "http://127.0.0.1:28766"], environment: [:]))
        XCTAssertEqual(configured.address, "http://127.0.0.1:28766")
        XCTAssertEqual(configured.token, "argos-simulation-only")
        let invalid = try XCTUnwrap(PiSimulation.configuration(arguments: ["Argos", "--pi-simulator"], environment: [:]))
        XCTAssertThrowsError(try PiConfiguration.baseURL(invalid.address))
    }

    func testPhoneSourceRequiresMarkedFreshValidSimulationData() {
        let now = Date().timeIntervalSince1970
        let valid = SimulatedPhoneLocation.Sample(synthetic: true, timestamp: now, fixValid: true,
            lat: 37.6558, lon: 126.7691, speedMps: 5, horizontalAccuracy: 3, courseDeg: 90)
        XCTAssertEqual(valid.location?.speed, 5)
        for (synthetic, timestamp, fixValid) in [(false, now, true), (true, now - 30, true), (true, now, false)] {
            let invalid = SimulatedPhoneLocation.Sample(synthetic: synthetic, timestamp: timestamp, fixValid: fixValid,
                lat: 37.6558, lon: 126.7691, speedMps: 5, horizontalAccuracy: 3, courseDeg: 90)
            XCTAssertNil(invalid.location)
        }
    }
}

@MainActor
final class SimulationIntegrationTests: XCTestCase {
    private struct Control: Decodable { let scenario: String }
    private struct Lease: Decodable { let enabled: Bool }

    private func client() throws -> PiClient {
        guard let configuration = PiSimulation.configuration else {
            throw XCTSkip("Set ARGOS_SIMULATOR_URL to run against argos-sensor-sim serve; see docs/SIMULATION.md.")
        }
        return PiClient(configuration: configuration)
    }

    private func scenario(_ name: String, client: PiClient) async throws {
        let result: Control = try await client.post("sim/control", body: JSONSerialization.data(withJSONObject: ["scenario": name]))
        XCTAssertEqual(result.scenario, name)
    }

    override func tearDown() async throws {
        if let client = try? client() { try await scenario("healthy", client: client) }
    }

    func testRealHTTPContractsAndIndependentSensorFailures() async throws {
        let client = try client()
        try await scenario("radar-danger", client: client)
        let state: PiState = try await client.get("v1/state")
        XCTAssertNotNil(state.livePoint(receivedAt: .now, now: .now))
        let lease: Lease = try await client.post("v1/team", body: JSONSerialization.data(withJSONObject: [
            "session": UUID().uuidString, "sequence": 1, "enabled": true]))
        XCTAssertTrue(lease.enabled)
        let team: TeamSnapshot = try await client.get("v1/team")
        let member = try XCTUnwrap(team.members.first)
        XCTAssertNotNil(member.coordinate(receivedAt: .now, now: .now))
        XCTAssertNotNil(member.uwb?.distance(receivedAt: .now, now: .now))
        let radar = RearRadarModel()
        var requested = Date()
        let danger: RearRadarSnapshot = try await client.get("v1/rear-radar")
        radar.receive(danger, requestStartedAt: requested)
        XCTAssertTrue(radar.hasFreshReading(at: .now))
        XCTAssertEqual(radar.snapshot?.warning, "DANGER")

        try await scenario("radar-stale", client: client)
        requested = Date()
        let stale: RearRadarSnapshot = try await client.get("v1/rear-radar")
        radar.receive(stale, requestStartedAt: requested)
        XCTAssertFalse(radar.hasFreshReading(at: .now))
        XCTAssertEqual(radar.snapshot?.sequence, danger.sequence)
        XCTAssertEqual(radar.snapshot?.warning, "DANGER")
        try await scenario("radar-empty", client: client)
        requested = Date()
        let empty: RearRadarSnapshot = try await client.get("v1/rear-radar")
        radar.receive(empty, requestStartedAt: requested)
        XCTAssertTrue(radar.hasFreshReading(at: .now))
        XCTAssertEqual(radar.snapshot?.targets.count, 0)

        try await scenario("gps-loss", client: client)
        let gpsLoss: PiState = try await client.get("v1/state")
        XCTAssertNil(gpsLoss.livePoint(receivedAt: .now, now: .now))
        try await scenario("lora-loss", client: client)
        let gpsWithNoLoRa: PiState = try await client.get("v1/state")
        XCTAssertNotNil(gpsWithNoLoRa.livePoint(receivedAt: .now, now: .now))
        try await scenario("uwb-loss", client: client)
        let uwbLoss: TeamSnapshot = try await client.get("v1/team")
        let lostRange = try XCTUnwrap(uwbLoss.members.first)
        XCTAssertNil(lostRange.uwb?.distance(receivedAt: .now, now: .now))
        XCTAssertNotNil(lostRange.coordinate(receivedAt: .now, now: .now))
        // The teammate the map shows at its edge: 1.4 km north, too far for a UWB range.
        try await scenario("offscreen", client: client)
        let away: TeamSnapshot = try await client.get("v1/team")
        let near: PiState = try await client.get("v1/state")
        let far = try XCTUnwrap(away.members.first?.coordinate(receivedAt: .now, now: .now))
        let here = try XCTUnwrap(near.livePoint(receivedAt: .now, now: .now)?.coordinate)
        XCTAssertEqual(CLLocation(latitude: far.latitude, longitude: far.longitude)
            .distance(from: CLLocation(latitude: here.latitude, longitude: here.longitude)), 1400, accuracy: 15)
        XCTAssertNil(away.members.first?.uwb?.distance(receivedAt: .now, now: .now))
        try await scenario("offline", client: client)
        do {
            let _: PiState = try await client.get("v1/state")
            XCTFail("Expected simulated outage")
        } catch PiConnectionError.response(let code) { XCTAssertEqual(code, 503) }
    }

    func testTelemetryFollowsTheUDPFeedAndRetainsDatedReadingsWhileStopped() async throws {
        let client = try client()
        let model = TelemetryModel()
        defer { model.stop() }
        try await scenario("healthy", client: client)
        model.start(configuration: client.configuration)
        try await waitUntil { model.rows(at: .now).allSatisfy { $0.dataState == "Live" } }
        XCTAssertTrue(WebSensorSnapshot(device: Rider.simulated.pi, feed: model.feed, at: .now).isEmpty)
        try await scenario("gps-loss", client: client)
        try await waitUntil { model.row(for: .gps, at: .now).dataState == "Waiting" }
        XCTAssertEqual(model.row(for: .gps, at: .now).device, "Receiver detected")
        XCTAssertEqual(model.row(for: .lora, at: .now).dataState, "Live")
        try await scenario("lora-loss", client: client)
        try await waitUntil { model.row(for: .lora, at: .now).dataState == "Stale" }
        XCTAssertEqual(model.row(for: .gps, at: .now).dataState, "Live")
        try await scenario("radar-stale", client: client)
        try await waitUntil { model.row(for: .radar, at: .now).dataState == "Stale" }
        XCTAssertEqual(model.row(for: .radar, at: .now).device, "BLE connected · awaiting radar")
        // The simulated Pi sends nothing while offline, like a Pi that is switched off.
        try await scenario("offline", client: client)
        try await waitUntil { model.row(for: .lora, at: .now).dataState == "Unavailable" }
        try await scenario("healthy", client: client)
        try await waitUntil { model.row(for: .lora, at: .now).dataState == "Live" }
        model.stop()
        try await Task.sleep(for: .milliseconds(1200))
        XCTAssertNil(model.feed)
        XCTAssertEqual(model.row(for: .lora, at: .now).dataState, "Unavailable")
        XCTAssertNotNil(model.row(for: .lora, at: .now).receivedAt)
    }

    func testLivePhoneFeedRecordsMetricsAndRecoversWithoutBridgingDropouts() async throws {
        let client = try client()
        try await scenario("healthy", client: client)
        let tracker = PiRideTracker(phone: SimulatedPhoneLocation(configuration: client.configuration))
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        try await waitUntil { tracker.phoneLocation != nil }
        tracker.start()
        try await waitUntil { tracker.metrics.distanceMeters >= 10 }
        XCTAssertEqual(tracker.metrics.maximumKilometersPerHour!, 18, accuracy: 0.1)
        XCTAssertEqual(tracker.metrics.averageKilometersPerHour!, 18, accuracy: 0.2)
        try await scenario("phone-gps-loss", client: client)
        try await waitUntil { tracker.phoneLocation == nil }
        let before = tracker.metrics.distanceMeters
        try await Task.sleep(for: .seconds(2))
        XCTAssertEqual(tracker.metrics.distanceMeters, before)
        try await scenario("healthy", client: client)
        try await waitUntil { tracker.metrics.distanceMeters > before }
        XCTAssertLessThan(tracker.metrics.distanceMeters - before, 7)
        tracker.pause()
        tracker.finish()
        XCTAssertEqual(tracker.allRides.distanceMeters, tracker.metrics.distanceMeters, accuracy: 0.01)
    }

    private func waitUntil(_ condition: () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(10)
        while !condition() && Date() < deadline { try await Task.sleep(for: .milliseconds(100)) }
        XCTAssertTrue(condition(), "Timed out waiting for simulator readings")
    }
}
#endif
