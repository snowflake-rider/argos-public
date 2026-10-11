import XCTest
@testable import Argos

/// Native status contract, with synthetic values and no coordinates from real riders.
enum TelemetryFixture {
    static let now = Date(timeIntervalSince1970: 1_700_000_000)
    static let observed = now.timeIntervalSince1970 * 1000

    static func snapshot(device: String = "pi0805", observedAt: Double = observed,
                         samples: [String: [String: Any]] = [:],
                         readings: [String: [String: Any]] = [:],
                         inventory: [String: String] = [:],
                         envelope: [String: Any] = [:]) throws -> TelemetrySnapshot {
        var sensors: [String: Any] = [:]
        let packets: [String: [String: Any]] = [
            "gps": ["recorded_at_ms": observed - 500, "fix_valid": 1,
                    "latitude": 37.65, "longitude": 126.77, "satellites_used": 8],
            "uwb": ["received_at_ms": observed - 500, "distance_m": 0.53,
                    "peer_address": device == "pi0805" ? "AA02" : "AA01"],
            "radar": ["received_at_ms": observed - 500, "connected": true,
                      "stale": false, "radar_present": true, "target_count": 0, "targets": []],
            "lora": ["received_at_ms": observed - 500, "rider_id": device == "pi0805" ? 1 : 2,
                     "peer_rider_id": device == "pi0805" ? 2 : 1, "connected": true,
                     "delivery_confirmed": true, "last_ack_ms": observed - 500, "sent_count": 10,
                     "fix_valid": false]
        ]
        for sensor in TelemetrySensor.allCases {
            var sample = packets[sensor.rawValue]!
            sample.merge(samples[sensor.rawValue] ?? [:]) { _, new in new }
            var reading: [String: Any] = ["sensor": sensor.rawValue,
                "source": sensor == .lora ? "lora:runtime-memory" : "synthetic",
                "state": sensor == .gps ? "fix" : sensor == .radar ? "ok" : "available",
                "freshness": "fresh", "age_ms": 500, "sample": sample]
            reading.merge(readings[sensor.rawValue] ?? [:]) { _, new in new }
            sensors[sensor.rawValue] = reading
        }
        var devices = ["gps": ["state": "found"], "uwb": ["state": "found"], "lora": ["state": "configured"]]
        for (sensor, state) in inventory { devices[sensor] = ["state": state] }
        var json: [String: Any] = ["schema_version": 1, "device": device, "observed_at_ms": observedAt,
            "ok": true, "data": ["sensors": sensors, "inventory": devices]]
        json.merge(envelope) { _, new in new }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(TelemetrySnapshot.self, from: JSONSerialization.data(withJSONObject: json))
    }

    @MainActor static func rows() throws -> [TelemetryRow] {
        let model = TelemetryModel()
        model.receive(try snapshot(samples: [
            "gps": ["fix_valid": 0, "satellites_used": 0],
            "uwb": ["received_at_ms": observed - 5_722_000]
        ], readings: ["uwb": ["freshness": "stale", "age_ms": 5_722_000]]), requestStartedAt: now)
        return model.rows(at: now)
    }
}

@MainActor
final class TelemetryTests: XCTestCase {
    private let now = TelemetryFixture.now

    func testGPSResponseIsIndependentOfFixAndUWBUSBOfRanging() throws {
        let rows = try TelemetryFixture.rows()
        XCTAssertEqual(rows[0].deviceTone, .ok)
        XCTAssertEqual(rows[0].dataState, "Waiting")
        XCTAssertTrue(rows[0].value.contains("Waiting for satellites"))
        XCTAssertEqual(rows[1].device, "USB connected")
        XCTAssertEqual(rows[1].deviceTone, .ok)
        XCTAssertEqual(rows[1].dataState, "Stale")
        XCTAssertEqual(rows[1].value, "0.53 m")
        XCTAssertEqual(rows[1].ageText, "1h 35m ago")
    }

    func testZeroTargetsAndLoRaNoGPSFixAreValidLiveDataForBothPis() throws {
        for device in ["pi0805", "pi2304"] {
            let model = TelemetryModel()
            model.receive(try TelemetryFixture.snapshot(device: device), requestStartedAt: now)
            XCTAssertEqual(model.row(for: .radar, at: now).value, "0 targets")
            XCTAssertEqual(model.row(for: .radar, at: now).dataState, "Live")
            XCTAssertEqual(model.row(for: .lora, at: now).deviceTone, .ok)
            XCTAssertEqual(model.row(for: .lora, at: now).value, "Peer confirmed")
            XCTAssertEqual(model.row(for: .lora, at: now).dataState, "Live")
        }
    }

    func testFreshnessIncludesNetworkTransitAndAgesWithoutPolling() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.snapshot(), requestStartedAt: now)
        for sensor in TelemetrySensor.allCases {
            let expired = now.addingTimeInterval(sensor.freshnessLimit)
            XCTAssertNotEqual(model.row(for: sensor, at: expired).dataState, "Live")
        }
        model.receive(try TelemetryFixture.snapshot(), requestStartedAt: now.addingTimeInterval(-3))
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Stale")
        XCTAssertEqual(model.row(for: .radar, at: now).dataState, "Stale")
        XCTAssertEqual(model.row(for: .uwb, at: now).dataState, "Live")
    }

    func testPollingCannotRefreshAnOldReceiptTimestamp() throws {
        let model = TelemetryModel()
        let snapshot = try TelemetryFixture.snapshot()
        model.receive(snapshot, requestStartedAt: now)
        let original = model.row(for: .uwb, at: now)
        model.receive(try TelemetryFixture.snapshot(observedAt: TelemetryFixture.observed + 10_000),
                      requestStartedAt: now.addingTimeInterval(10))
        let later = model.row(for: .uwb, at: now.addingTimeInterval(10))
        XCTAssertEqual(later.receivedAt, original.receivedAt)
        XCTAssertEqual(later.age!, 10.5, accuracy: 0.01)
        XCTAssertEqual(later.dataState, "Stale")
    }

    func testOfflineAndDisconnectedRetainLatestDataButCannotClaimLive() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.snapshot(), requestStartedAt: now)
        let date = model.row(for: .radar, at: now).receivedAt
        model.receive(try TelemetryFixture.snapshot(samples: ["radar": ["connected": false, "received_at_ms": NSNull()]]),
                      requestStartedAt: now.addingTimeInterval(1))
        XCTAssertEqual(model.row(for: .radar, at: now.addingTimeInterval(1)).deviceTone, .disconnected)
        XCTAssertEqual(model.row(for: .radar, at: now.addingTimeInterval(1)).dataState, "Stale")
        model.receive(nil, requestStartedAt: now.addingTimeInterval(2))
        let offline = model.row(for: .radar, at: now.addingTimeInterval(2))
        XCTAssertEqual(offline.deviceTone, .unknown)
        XCTAssertEqual(offline.dataState, "Unavailable")
        XCTAssertEqual(offline.receivedAt, date)
        model.stop()
        XCTAssertEqual(model.row(for: .radar, at: now).receivedAt, date)
        XCTAssertEqual(model.row(for: .radar, at: now).deviceTone, .unknown)
        model.receive(try TelemetryFixture.snapshot(device: "pi2304", readings: ["radar": ["sample": NSNull()]]), requestStartedAt: now)
        XCTAssertNil(model.row(for: .radar, at: now).receivedAt)
    }

    func testPartialCollectionAndMalformedSensorDoNotHideOtherSensors() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.snapshot(samples: ["uwb": ["distance_m": "bad"]],
                                                   envelope: ["ok": false]), requestStartedAt: now)
        XCTAssertNil(model.row(for: .uwb, at: now).receivedAt)
        XCTAssertEqual(model.row(for: .uwb, at: now).device, "USB connected")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Live")
        XCTAssertEqual(model.row(for: .radar, at: now).dataState, "Live")
        model.receive(try TelemetryFixture.snapshot(envelope: ["schema_version": 99]), requestStartedAt: now)
        XCTAssertNil(model.snapshot)
        XCTAssertEqual(model.row(for: .gps, at: now).deviceTone, .unknown)
    }

    func testMissingFutureInvalidAndWrongPeerSamplesNeverBecomeLive() throws {
        let badSamples: [[String: [String: Any]]] = [
            ["gps": ["latitude": 91], "uwb": ["distance_m": -1], "radar": ["target_count": 1], "lora": ["peer_rider_id": 9]],
            ["gps": ["recorded_at_ms": TelemetryFixture.observed + 1],
             "uwb": ["received_at_ms": NSNull()], "radar": ["received_at_ms": 0],
             "lora": ["received_at_ms": TelemetryFixture.observed + 1, "last_ack_ms": TelemetryFixture.observed + 1]]
        ]
        for samples in badSamples {
            let model = TelemetryModel()
            model.receive(try TelemetryFixture.snapshot(samples: samples), requestStartedAt: now)
            for row in model.rows(at: now) {
                XCTAssertNil(row.receivedAt, row.sensor.name)
                XCTAssertNotEqual(row.dataState, "Live", row.sensor.name)
            }
        }
    }

    func testLoRaModuleResponseDoesNotRequirePeerButUARTAloneIsNotOK() throws {
        let model = TelemetryModel()
        let silent: [String: Any] = ["received_at_ms": NSNull(), "last_ack_ms": NSNull(),
                                   "connected": false, "delivery_confirmed": false]
        model.receive(try TelemetryFixture.snapshot(samples: ["lora": silent]), requestStartedAt: now)
        XCTAssertEqual(model.row(for: .lora, at: now).deviceTone, .waiting)
        var sent = silent
        sent["sent_count"] = 11
        model.receive(try TelemetryFixture.snapshot(samples: ["lora": sent]), requestStartedAt: now.addingTimeInterval(1))
        XCTAssertEqual(model.row(for: .lora, at: now.addingTimeInterval(1)).deviceTone, .ok)
        XCTAssertEqual(model.row(for: .lora, at: now.addingTimeInterval(1)).dataState, "Waiting")
        XCTAssertNil(model.row(for: .lora, at: now.addingTimeInterval(1)).receivedAt)
        model.receive(try TelemetryFixture.snapshot(samples: ["lora": sent]), requestStartedAt: now.addingTimeInterval(16))
        XCTAssertEqual(model.row(for: .lora, at: now.addingTimeInterval(16)).deviceTone, .waiting)
    }

    func testLoRaOldAckDoesNotImplyPeerConfirmationAndCounterResetClearsProof() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.snapshot(samples: ["lora": ["last_ack_ms": TelemetryFixture.observed - 20_000]]), requestStartedAt: now)
        XCTAssertEqual(model.row(for: .lora, at: now).deviceTone, .ok)
        XCTAssertEqual(model.row(for: .lora, at: now).dataState, "Waiting")
        XCTAssertTrue(model.row(for: .lora, at: now).value.contains("awaiting ACK"))
        let silent: [String: Any] = ["received_at_ms": NSNull(), "last_ack_ms": NSNull(), "connected": false, "delivery_confirmed": false, "sent_count": 0]
        model.receive(try TelemetryFixture.snapshot(samples: ["lora": silent]), requestStartedAt: now.addingTimeInterval(1))
        XCTAssertEqual(model.row(for: .lora, at: now.addingTimeInterval(1)).deviceTone, .waiting)
    }

    func testOptionalSatelliteCountAndContradictoryOrInvalidReadingStatus() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.snapshot(samples: ["gps": ["satellites_used": NSNull()]],
            readings: ["uwb": ["age_ms": 1e30], "radar": ["state": "unavailable"], "lora": ["freshness": "stale"]]),
            requestStartedAt: now)
        XCTAssertEqual(model.row(for: .gps, at: now).value, "Fix acquired")
        XCTAssertEqual(model.row(for: .gps, at: now).deviceTone, .ok)
        XCTAssertNil(model.row(for: .uwb, at: now).ageText)
        XCTAssertNotEqual(model.row(for: .radar, at: now).dataState, "Live")
        XCTAssertNotEqual(model.row(for: .lora, at: now).dataState, "Live")
    }

    func testRecentNoFixReportDoesNotProveGPSDeviceIsPresent() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.snapshot(samples: ["gps": ["fix_valid": 0, "satellites_used": 0]],
                                                   inventory: ["gps": "missing"]), requestStartedAt: now)
        XCTAssertEqual(model.row(for: .gps, at: now).deviceTone, .disconnected)
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Waiting")
        model.receive(try TelemetryFixture.snapshot(inventory: ["gps": "unknown"]), requestStartedAt: now)
        XCTAssertEqual(model.row(for: .gps, at: now).deviceTone, .unknown)
    }
}
