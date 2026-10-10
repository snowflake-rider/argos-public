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

    private func page(_ points: [PiPoint], ride: String = "ride-1", store: String = "store-1", more: Bool = false) -> PiTrackPage {
        PiTrackPage(storeId: store, rideId: ride, points: points, more: more, nextSeq: points.last?.seq ?? 100)
    }

    func testLivePositionExpiresAndRejectsReplay() {
        let now = Date()
        XCTAssertNotNil(state().livePoint(receivedAt: now, now: now))
        XCTAssertNil(state().livePoint(receivedAt: now, now: now.addingTimeInterval(4)))
        XCTAssertNil(state(age: 2).livePoint(receivedAt: now, now: now.addingTimeInterval(2)))
        XCTAssertNil(state(stale: true).livePoint(receivedAt: now, now: now))
        XCTAssertNil(state(mode: "REPLAY").livePoint(receivedAt: now, now: now))
    }

    func testCatchUpUsesGPSIntervalsInsteadOfPhonePollingTime() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        try ride.append(page((101...111).map { point($0, Double($0 + 900), meters: Double($0 - 101) * 5) }))
        XCTAssertEqual(ride.metrics.distanceMeters, 50, accuracy: 0.1)
        XCTAssertEqual(ride.metrics.movingSeconds, 10)
        XCTAssertEqual(ride.metrics.averageKilometersPerHour!, 18, accuracy: 0.1)
        XCTAssertEqual(ride.cursor, 111)
    }

    func testDuplicatePageDoesNotDoubleCount() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        let batch = page([point(101, 1001), point(102, 1002, meters: 5)])
        try ride.append(batch)
        XCTAssertThrowsError(try ride.append(batch))
        XCTAssertEqual(ride.metrics.distanceMeters, 5, accuracy: 0.1)
        XCTAssertEqual(ride.cursor, 102)
    }

    func testStartCutoffExcludesReadingsBeforeButtonTap() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true, cutoff: 1002.5)
        try ride.append(page([point(101, 1001), point(102, 1002, meters: 5),
                              point(103, 1003, meters: 10), point(104, 1004, meters: 15)]))
        XCTAssertEqual(ride.metrics.distanceMeters, 5, accuracy: 0.1)
        XCTAssertEqual(ride.metrics.movingSeconds, 1)
    }

    func testInvalidFixAndSegmentBoundaryDoNotBridgeLostGPS() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        try ride.append(page([
            point(101, 1001), point(102, 1002, meters: 5), point(103, 1003, valid: false),
            point(104, 1004, meters: 500), point(105, 1005, meters: 505),
            point(106, 1006, meters: 900, segment: 1), point(107, 1007, meters: 905, segment: 1)
        ]))
        XCTAssertEqual(ride.metrics.distanceMeters, 15, accuracy: 0.1)
        XCTAssertEqual(ride.metrics.movingSeconds, 3)
        XCTAssertEqual(ride.metrics.segments.count, 3)
    }

    func testPauseResumeExcludesPausedTravelAndNewRideResets() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        try ride.append(page([point(101, 1001), point(102, 1002, meters: 5)]))
        let resume = PiState(storeId: "store-1", mode: "GPS", timestamp: 1100, ride: .init(id: "ride-1"),
                             sampleAgeS: 0, stale: false, fixValid: true, position: point(200, 1100), importError: nil)
        ride.begin(resume, reset: false)
        try ride.append(page([point(201, 1101, meters: 500), point(202, 1102, meters: 505)]))
        XCTAssertEqual(ride.metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertEqual(ride.metrics.movingSeconds, 2)
        ride.begin(resume, reset: true)
        XCTAssertEqual(ride.metrics.distanceMeters, 0)
        XCTAssertEqual(ride.metrics.movingSeconds, 0)
    }

    func testLoggerRestartSeparatesSegmentsAndStoreMismatchRejectsPage() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        try ride.append(page([point(101, 1001), point(102, 1002, meters: 5)]))
        ride.switchLoggerRide(to: "ride-2")
        try ride.append(page([point(1, 1003, meters: 500), point(2, 1004, meters: 505)], ride: "ride-2"))
        XCTAssertEqual(ride.metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertThrowsError(try ride.append(page([point(3, 1005)], ride: "ride-2", store: "changed")))
        XCTAssertEqual(ride.cursor, 2)
    }

    func testUnknownSpeedAndStationaryJitterDoNotInventMovement() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        try ride.append(page([point(101, 1001, speed: 0), point(102, 1002, meters: 2, speed: 0),
                              point(103, 1003, meters: 20, speed: nil), point(104, 1004, meters: 25)]))
        XCTAssertEqual(ride.metrics.distanceMeters, 0)
        XCTAssertEqual(ride.metrics.movingSeconds, 0)
    }

    func testPageValidationIsAtomicAndRequiresProgress() throws {
        var ride = PiRideAccumulator()
        ride.begin(state(), reset: true)
        XCTAssertThrowsError(try ride.append(page([point(101, 1001), point(101, 1002)])))
        XCTAssertEqual(ride.cursor, 100)
        XCTAssertEqual(ride.metrics.distanceMeters, 0)
        XCTAssertThrowsError(try ride.append(page([], more: true)))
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
