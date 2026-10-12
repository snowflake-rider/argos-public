import XCTest
@testable import Argos

final class PiSourceTests: XCTestCase {
    private func state(stale: Bool = false, age: Double = 0, fixed: Bool = true) -> PiState {
        PiState(sampleAgeS: age, stale: stale, fixValid: fixed,
                position: PiPoint(lat: 0, lon: 0, speedKmh: 18, fixValid: fixed))
    }

    func testLivePositionExpires() {
        let now = Date()
        XCTAssertNotNil(state().livePoint(receivedAt: now, now: now))
        XCTAssertNil(state().livePoint(receivedAt: now, now: now.addingTimeInterval(4)))
        XCTAssertNil(state(age: 2).livePoint(receivedAt: now, now: now.addingTimeInterval(2)))
        XCTAssertNil(state(stale: true).livePoint(receivedAt: now, now: now))
        XCTAssertNil(state(fixed: false).livePoint(receivedAt: now, now: now))
    }

    /// `GET /v1/state` exactly as each simulator answers it today, with and without a fix:
    /// `tools/simulator` (`readings` in sensors.py, phases healthy and gps-loss) and
    /// `mac-server/argos-sensor-sim` (`Simulation.api` in model.py, scenarios healthy and gps-loss).
    /// The app reads the position and its age and ignores the rest.
    private static let simulatorStates: [(name: String, fixed: Bool, json: String)] = [
        ("tools/simulator healthy", true,
         #"{"synthetic": true, "store_id": "argos-simulator-ilsan-bike-v2", "mode": "GPS", "timestamp": 1791700012, "ride": {"id": "simulation"}, "sample_age_s": 0.25, "stale": false, "fix_valid": true, "position": {"seq": 13, "timestamp": 1791700012, "segment": 0, "lat": 37.651410894474886, "lon": 126.77039439497261, "speed_kmh": 18, "fix_valid": true}, "import_error": null}"#),
        ("tools/simulator gps-loss", false,
         #"{"synthetic": true, "store_id": "argos-simulator-ilsan-bike-v2", "mode": "GPS", "timestamp": 1791700012, "ride": {"id": "simulation"}, "sample_age_s": 0.25, "stale": true, "fix_valid": false, "position": {"seq": 13, "timestamp": 1791700012, "segment": 0, "lat": 37.651410894474886, "lon": 126.77039439497261, "speed_kmh": 18, "fix_valid": false}, "import_error": null}"#),
        ("argos-sensor-sim healthy", true,
         #"{"synthetic": true, "store_id": "sim-sample", "mode": "GPS", "timestamp": 1700000008.75, "ride": {"id": "sample"}, "sample_age_s": 0.75, "stale": false, "fix_valid": true, "position": {"seq": 9, "timestamp": 1700000008.0, "segment": 0, "lat": 37.65586972325773, "lon": 126.76791628464636, "speed_kmh": 19.113, "fix_valid": true}, "import_error": null}"#),
        ("argos-sensor-sim gps-loss", false,
         #"{"synthetic": true, "store_id": "sim-sample", "mode": "GPS", "timestamp": 1700000008.75, "ride": {"id": "sample"}, "sample_age_s": 0.75, "stale": true, "fix_valid": false, "position": {"seq": 9, "timestamp": 1700000008.0, "segment": 0, "lat": null, "lon": null, "speed_kmh": null, "fix_valid": false}, "import_error": null}"#)]

    func testBothSimulatorsStateRepliesDecode() throws {
        // The decoder `PiClient` uses.
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let now = Date()
        for (name, fixed, json) in Self.simulatorStates {
            let value = try decoder.decode(PiState.self, from: Data(json.utf8))
            XCTAssertEqual(value.fixValid, fixed, name)
            XCTAssertEqual(value.stale, !fixed, name)
            XCTAssertEqual(value.position?.fixValid, fixed, name)
            XCTAssertEqual(value.livePoint(receivedAt: now, now: now)?.coordinate != nil, fixed, name)
        }
        let first = try decoder.decode(PiState.self, from: Data(Self.simulatorStates[0].json.utf8))
        XCTAssertEqual(first.sampleAgeS, 0.25)
        XCTAssertEqual(first.position?.speedKmh, 18)
        XCTAssertEqual(first.position?.coordinate?.latitude, 37.651410894474886)
        XCTAssertEqual(first.position?.coordinate?.longitude, 126.77039439497261)
    }

    func testConnectionAddressRejectsEmbeddedCredentialsAndPaths() throws {
        XCTAssertEqual(try PiConfiguration.baseURL(" http://pi0805.local:8766/ ").absoluteString, "http://pi0805.local:8766")
        for address in ["ftp://pi.local", "http://user:secret@pi.local", "http://pi.local/v1", "http://pi.local?token=x"] {
            XCTAssertThrowsError(try PiConfiguration.baseURL(address))
        }
    }
}
