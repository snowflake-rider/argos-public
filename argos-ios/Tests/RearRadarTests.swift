import XCTest
@testable import Argos

final class RearRadarTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1000)

    private func snapshot(_ overrides: [String: Any] = [:]) throws -> RearRadarSnapshot {
        var data: [String: Any] = ["schema_version": 1, "source": "rear-radar", "status": "ok",
            "connected": true, "stale": false, "radar_present": true, "age_seconds": 0.2,
            "sequence": 123, "warning": "SAFE", "target_count": 0, "targets": []]
        data.merge(overrides) { _, new in new }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(RearRadarSnapshot.self, from: JSONSerialization.data(withJSONObject: data))
    }

    private var target: [String: Any] {
        ["angle_deg": -15, "distance_m": 24, "direction": 1, "speed_kmh": 18, "snr": 12, "ttc_seconds": 4.8]
    }

    func testFreshZeroTargetsIsUsable() throws {
        let value = try snapshot()
        XCTAssertTrue(value.isFresh(requestStartedAt: now, now: now))
        XCTAssertTrue(value.targets.isEmpty)
    }

    func testDecodesApproachingTargetWithoutMirroringItsBearing() throws {
        let value = try snapshot(["targets": [target], "target_count": 1, "warning": "WARNING"])
        XCTAssertTrue(value.isFresh(requestStartedAt: now, now: now))
        XCTAssertEqual(value.targets[0].angleDeg, -15)
        XCTAssertEqual(value.targets[0].distanceM, 24)
        XCTAssertEqual(value.targets[0].speedKmh, 18)
        XCTAssertTrue(value.targets[0].approaching)
    }

    func testFreshnessIncludesNetworkTransitAndTimeSinceRequest() throws {
        let value = try snapshot(["age_seconds": 1.2])
        XCTAssertTrue(value.isFresh(requestStartedAt: now, now: now.addingTimeInterval(0.7)))
        XCTAssertFalse(value.isFresh(requestStartedAt: now, now: now.addingTimeInterval(0.81)))
        XCTAssertFalse(value.isFresh(requestStartedAt: now, now: now.addingTimeInterval(-1)))
        XCTAssertFalse(try snapshot(["age_seconds": 2]).isFresh(requestStartedAt: now, now: now))
        XCTAssertFalse(try snapshot(["age_seconds": -1]).isFresh(requestStartedAt: now, now: now))
    }

    func testMissingDisconnectedAndStaleNeverBecomeClearReadings() throws {
        for state in ["disconnected", "waiting", "radar_missing", "stale", "other"] {
            XCTAssertFalse(try snapshot(["status": state]).isFresh(requestStartedAt: now, now: now), state)
        }
        for override in [["connected": false], ["stale": true], ["radar_present": false],
                         ["radar_present": NSNull()], ["age_seconds": NSNull()],
                         ["sequence": NSNull()], ["target_count": NSNull()]] as [[String: Any]] {
            XCTAssertFalse(try snapshot(override).isFresh(requestStartedAt: now, now: now))
        }
    }

    func testUnexpectedSchemaAndInvalidTargetsAreRejected() throws {
        for override in [["schema_version": 2], ["source": "other"], ["warning": "UNKNOWN"],
                         ["target_count": 1]] as [[String: Any]] {
            XCTAssertFalse(try snapshot(override).isFresh(requestStartedAt: now, now: now))
        }
        for field in ["angle_deg", "distance_m", "speed_kmh", "direction", "snr", "ttc_seconds"] {
            var invalid = target
            invalid[field] = field == "ttc_seconds" ? -1 : 999
            XCTAssertFalse(try snapshot(["targets": [invalid], "target_count": 1])
                .isFresh(requestStartedAt: now, now: now), field)
        }
        XCTAssertFalse(try snapshot(["targets": Array(repeating: target, count: 11), "target_count": 11])
            .isFresh(requestStartedAt: now, now: now))
    }

    func testStationaryAndRecedingTargetsAreNotApproaching() throws {
        var still = target
        still["speed_kmh"] = 0
        var receding = target
        receding["direction"] = 0
        let value = try snapshot(["targets": [still, receding], "target_count": 2])
        XCTAssertFalse(value.targets[0].approaching)
        XCTAssertFalse(value.targets[1].approaching)
    }

    @MainActor
    func testDropoutsKeepLastValidTargetsAndOriginalTimestamp() throws {
        let radar = RearRadarModel()
        radar.receive(try snapshot(["targets": [target], "target_count": 1, "warning": "WARNING"]),
                      requestStartedAt: now, now: now)
        XCTAssertTrue(radar.isReceiving)
        XCTAssertTrue(radar.hasFreshReading(at: now))
        XCTAssertFalse(radar.hasFreshReading(at: now.addingTimeInterval(3)))
        let interruptions: [RearRadarSnapshot?] = [nil,
            try snapshot(["status": "disconnected"]),
            try snapshot(["stale": true]),
            try snapshot(["age_seconds": 3]),
            try snapshot(["target_count": 1])]
        for interruption in interruptions {
            radar.receive(interruption, requestStartedAt: now.addingTimeInterval(0.5),
                          now: now.addingTimeInterval(0.5))
            XCTAssertFalse(radar.isReceiving)
            XCTAssertFalse(radar.hasFreshReading(at: now.addingTimeInterval(0.5)))
            XCTAssertEqual(radar.snapshot?.sequence, 123)
            XCTAssertEqual(radar.snapshot?.targets.first?.distanceM, 24)
            XCTAssertEqual(radar.snapshot?.warning, "WARNING")
            XCTAssertEqual(radar.requestStartedAt, now)
        }
        let retained = try XCTUnwrap(radar.snapshot)
        XCTAssertFalse(retained.isFresh(requestStartedAt: try XCTUnwrap(radar.requestStartedAt),
                                       now: now.addingTimeInterval(10)))
    }

    @MainActor
    func testFreshZeroTargetFrameReplacesFrozenTargetsAfterRecovery() throws {
        let radar = RearRadarModel()
        radar.receive(try snapshot(["targets": [target], "target_count": 1, "warning": "WARNING"]),
                      requestStartedAt: now, now: now)
        radar.receive(nil, requestStartedAt: now, now: now)
        let recovered = now.addingTimeInterval(4)
        radar.receive(try snapshot(["sequence": 124]), requestStartedAt: recovered, now: recovered)
        XCTAssertTrue(radar.isReceiving)
        XCTAssertEqual(radar.snapshot?.sequence, 124)
        XCTAssertTrue(radar.hasFreshReading(at: recovered))
        XCTAssertTrue(try XCTUnwrap(radar.snapshot).targets.isEmpty)
        XCTAssertEqual(radar.snapshot?.warning, "SAFE")
        XCTAssertEqual(radar.requestStartedAt, recovered)
    }

    @MainActor
    func testNoFrameBeforeFirstValidReadingAndStoppingClearsRetainedData() throws {
        let radar = RearRadarModel()
        radar.receive(try snapshot(["status": "waiting"]), requestStartedAt: now, now: now)
        XCTAssertNil(radar.snapshot)
        XCTAssertNil(radar.requestStartedAt)
        XCTAssertFalse(radar.isReceiving)
        XCTAssertFalse(radar.hasFreshReading(at: now))
        radar.receive(try snapshot(), requestStartedAt: now, now: now)
        radar.stop()
        XCTAssertFalse(radar.hasFreshReading(at: now))
        XCTAssertNil(radar.snapshot)
        XCTAssertNil(radar.requestStartedAt)
        XCTAssertFalse(radar.isReceiving)
    }
}
