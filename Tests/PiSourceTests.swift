import XCTest
@testable import Argos

final class PiSourceTests: XCTestCase {
    private func point(_ seq: Int, _ seconds: Double, meters: Double = 0,
                       segment: Int = 0, speed: Double? = 18, valid: Bool = true) -> PiPoint {
        PiPoint(seq: seq, timestamp: seconds, segment: segment,
                lat: valid ? 0 : nil, lon: valid ? meters / 111_319.49 : nil,
                speedKmh: speed, fixValid: valid)
    }

    private func state(mode: String = "GPS", stale: Bool = false, age: Double = 0,
                       ride: String = "ride-1", store: String = "store-1") -> PiState {
        PiState(storeId: store, mode: mode, timestamp: 1000, ride: .init(id: ride),
                sampleAgeS: age, stale: stale, fixValid: true,
                position: point(100, 1000), importError: nil)
    }

    func testLivePositionExpiresAndRejectsReplay() {
        let now = Date()
        XCTAssertNotNil(state().livePoint(receivedAt: now, now: now))
        XCTAssertNil(state().livePoint(receivedAt: now, now: now.addingTimeInterval(4)))
        XCTAssertNil(state(age: 2).livePoint(receivedAt: now, now: now.addingTimeInterval(2)))
        XCTAssertNil(state(stale: true).livePoint(receivedAt: now, now: now))
        XCTAssertNil(state(mode: "REPLAY").livePoint(receivedAt: now, now: now))
    }

    func testAPIResponseDecodesSnakeCase() throws {
        let data = Data("""
        {"store_id":"s","mode":"GPS","timestamp":1000,"ride":{"id":"r"},
         "sample_age_s":0.2,"stale":false,"fix_valid":true,"import_error":null,
         "position":{"seq":1,"timestamp":999.8,"segment":0,"lat":37.5,"lon":127.1,"speed_kmh":18,"fix_valid":true}}
        """.utf8)
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let value = try decoder.decode(PiState.self, from: data)
        XCTAssertEqual(value.position?.speedKmh, 18)
        XCTAssertEqual(value.position?.coordinate?.latitude, 37.5)
    }

    func testConnectionAddressRejectsEmbeddedCredentialsAndPaths() throws {
        XCTAssertEqual(try PiConfiguration.baseURL(" http://pi0805.local:8766/ ").absoluteString, "http://pi0805.local:8766")
        for address in ["ftp://pi.local", "http://user:secret@pi.local", "http://pi.local/v1", "http://pi.local?token=x"] {
            XCTAssertThrowsError(try PiConfiguration.baseURL(address))
        }
    }
}
