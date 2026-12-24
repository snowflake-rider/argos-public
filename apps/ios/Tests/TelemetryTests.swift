import Network
import XCTest
@testable import Argos

/// The Pi's UDP feed bodies, with synthetic values and no coordinates from real riders.
enum TelemetryFixture {
    static let now = Date(timeIntervalSince1970: 1_700_000_000)
    static let sent = now.timeIntervalSince1970 * 1000

    /// One datagram per sensor, sent and received `offset` seconds after `now`.
    /// `bodies` overrides single fields; a nil entry leaves that sensor out.
    static func feed(device: String = "pi0805", at offset: TimeInterval = 0,
                     sender: NWEndpoint? = nil, session: String = "a",
                     bodies: [String: [String: Any]?] = [:]) throws -> PiFeedState {
        let sentAt = sent + offset * 1000
        let defaults: [String: [String: Any]] = [
            "gps": ["fix_valid": true, "received_at_ms": sentAt - 500,
                    "latitude": 37.65, "longitude": 126.77, "satellites_used": 8, "receiver_reporting": true],
            "uwb": ["sequence": 1, "peer_address": device == "pi0805" ? "AA02" : "AA01",
                    "received_at_ms": sentAt - 500, "distance_m": 0.53],
            "radar": ["schema_version": 1, "source": "rear-radar", "status": "ok", "connected": true,
                      "stale": false, "radar_present": true, "received_at_ms": sentAt - 500, "age_seconds": 0.5,
                      "sequence": 7, "warning": "SAFE", "target_count": 0, "targets": []],
            "lora": ["connected": true, "received_at_ms": sentAt - 500, "fix_valid": false]
        ]
        var state = PiFeedState()
        for (index, kind) in PiDatagram.kinds.enumerated() {
            var body = defaults[kind]!
            if let change = bodies[kind] {
                guard let change else { continue }
                body.merge(change) { _, new in new }
            }
            let data = try JSONSerialization.data(withJSONObject: ["v": 1, "kind": kind, "device": device,
                "rider_id": device == "pi0805" ? 1 : 2, "session": session, "seq": index + 1,
                "sent_at_ms": sentAt, "body": body])
            state.accept(try XCTUnwrap(PiDatagram.decode(data, receivedAt: now.addingTimeInterval(offset),
                                                         sender: sender)))
        }
        return state
    }

    @MainActor static func rows() throws -> [TelemetryRow] {
        let model = TelemetryModel()
        model.receive(try feed(bodies: [
            "gps": ["fix_valid": false, "latitude": NSNull(), "longitude": NSNull(), "satellites_used": 0],
            "uwb": ["received_at_ms": sent - 10_500]
        ]))
        return model.rows(at: now)
    }
}

@MainActor
final class TelemetryTests: XCTestCase {
    private let now = TelemetryFixture.now
    private let sent = TelemetryFixture.sent

    func testGPSReceiverIsIndependentOfFixAndUWBUSBOfRanging() throws {
        let rows = try TelemetryFixture.rows()
        XCTAssertEqual(rows[0].device, "Receiver detected")
        XCTAssertEqual(rows[0].deviceTone, .ok)
        XCTAssertEqual(rows[0].dataState, "Waiting")
        XCTAssertEqual(rows[0].value, "Waiting for satellites · 0 used")
        XCTAssertEqual(rows[1].device, "USB connected")
        XCTAssertEqual(rows[1].deviceTone, .ok)
        XCTAssertEqual(rows[1].dataState, "Stale")
        XCTAssertEqual(rows[1].value, "0.53 m")
        XCTAssertEqual(rows[1].ageText, "10s ago")
        // A range older than fifteen seconds no longer shows the adapter either.
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed(bodies: ["uwb": ["received_at_ms": sent - 5_722_000]]))
        XCTAssertEqual(model.row(for: .uwb, at: now).device, "Unknown")
        XCTAssertEqual(model.row(for: .uwb, at: now).ageText, "1h 35m ago")
    }

    func testZeroTargetsAndLoRaNoGPSFixAreValidLiveDataForBothPis() throws {
        for device in ["pi0805", "pi2305"] {
            let model = TelemetryModel()
            model.receive(try TelemetryFixture.feed(device: device))
            XCTAssertEqual(model.row(for: .radar, at: now).value, "0 targets")
            XCTAssertEqual(model.row(for: .radar, at: now).dataState, "Live")
            XCTAssertEqual(model.row(for: .radar, at: now).device, "BLE connected")
            XCTAssertEqual(model.row(for: .uwb, at: now).dataState, "Live")
            XCTAssertEqual(model.row(for: .lora, at: now).device, "Responding")
            XCTAssertEqual(model.row(for: .lora, at: now).deviceTone, .ok)
            XCTAssertEqual(model.row(for: .lora, at: now).value, "Peer connected")
            XCTAssertEqual(model.row(for: .lora, at: now).dataState, "Live")
            XCTAssertEqual(model.message, "")
        }
    }

    func testLoRaSenderShowsItsLastSendAndListenerShowsThePeer() throws {
        // Rider 1's Pi only sends: no peer, but the radio's last accepted send.
        let sender = TelemetryModel()
        sender.receive(try TelemetryFixture.feed(bodies: [
            "lora": ["connected": false, "received_at_ms": NSNull(), "transmitted_at_ms": sent - 1000]]))
        XCTAssertEqual(sender.row(for: .lora, at: now).value, "Sending position")
        XCTAssertEqual(sender.row(for: .lora, at: now).dataState, "Live")
        XCTAssertEqual(sender.row(for: .lora, at: now).device, "Responding")
        XCTAssertEqual(sender.row(for: .lora, at: now.addingTimeInterval(15)).value, "Position sent")
        XCTAssertNotEqual(sender.row(for: .lora, at: now.addingTimeInterval(15)).dataState, "Live")
        // Rider 2's Pi listens: unchanged.
        let listener = TelemetryModel()
        listener.receive(try TelemetryFixture.feed(device: "pi2305"))
        XCTAssertEqual(listener.row(for: .lora, at: now).value, "Peer connected")
    }

    func testFreshnessIncludesTransitAndAgesWithoutNewDatagrams() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed())
        for sensor in TelemetrySensor.allCases {
            XCTAssertEqual(model.row(for: sensor, at: now).dataTone, .ok)
            let expired = now.addingTimeInterval(sensor.freshnessLimit)
            XCTAssertNotEqual(model.row(for: sensor, at: expired).dataState, "Live")
        }
        XCTAssertEqual(model.row(for: .lora, at: now.addingTimeInterval(5)).device, "Responding")
        XCTAssertEqual(model.row(for: .lora, at: now.addingTimeInterval(6)).device, "Unknown")
        let delayed = TelemetryModel()
        delayed.receive(try TelemetryFixture.feed(at: -3))
        XCTAssertEqual(delayed.row(for: .gps, at: now).dataState, "Stale")
        XCTAssertEqual(delayed.row(for: .radar, at: now).dataState, "Stale")
        XCTAssertEqual(delayed.row(for: .uwb, at: now).dataState, "Live")
        // An arrival time ahead of the phone's clock proves nothing.
        XCTAssertEqual(delayed.row(for: .uwb, at: now.addingTimeInterval(-4)).dataState, "Unavailable")
    }

    func testOtherDatagramsCannotRefreshAnOldReceiptTimestamp() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed())
        let original = model.row(for: .uwb, at: now)
        model.receive(try TelemetryFixture.feed(at: 10, bodies: ["uwb": ["received_at_ms": sent - 500]]))
        let later = model.row(for: .uwb, at: now.addingTimeInterval(10))
        XCTAssertEqual(later.receivedAt, original.receivedAt)
        XCTAssertEqual(later.age!, 10.5, accuracy: 0.01)
        XCTAssertEqual(later.dataState, "Stale")
        XCTAssertEqual(later.device, "USB connected")
        XCTAssertEqual(model.row(for: .gps, at: now.addingTimeInterval(10)).dataState, "Live")
    }

    func testSilentFeedAndDisconnectedRadarRetainLatestDataButCannotClaimLive() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed())
        let date = model.row(for: .radar, at: now).receivedAt
        XCTAssertNotNil(date)
        model.receive(try TelemetryFixture.feed(at: 1, bodies: ["radar": ["status": "disconnected", "connected": false,
            "stale": true, "radar_present": NSNull(), "warning": "UNKNOWN", "target_count": NSNull()]]))
        let disconnected = model.row(for: .radar, at: now.addingTimeInterval(1))
        XCTAssertEqual(disconnected.device, "BLE disconnected")
        XCTAssertEqual(disconnected.deviceTone, .disconnected)
        XCTAssertEqual(disconnected.dataState, "Stale")
        XCTAssertEqual(disconnected.receivedAt, date)
        // Six seconds without any datagram: the Pi is unreachable.
        let silent = model.row(for: .radar, at: now.addingTimeInterval(7))
        XCTAssertEqual(silent.deviceTone, .unknown)
        XCTAssertEqual(silent.dataState, "Unavailable")
        XCTAssertEqual(silent.value, "0 targets")
        XCTAssertEqual(silent.receivedAt, date)
        model.receive(nil)
        XCTAssertEqual(model.row(for: .radar, at: now.addingTimeInterval(1)).dataState, "Unavailable")
        XCTAssertFalse(model.message.isEmpty)
        model.stop()
        XCTAssertEqual(model.row(for: .radar, at: now).receivedAt, date)
        XCTAssertEqual(model.row(for: .radar, at: now).deviceTone, .unknown)
        // Another Pi's feed never inherits these readings.
        model.receive(try TelemetryFixture.feed(device: "pi2305", bodies: ["radar": nil]))
        XCTAssertNil(model.row(for: .radar, at: now).receivedAt)
        XCTAssertEqual(model.row(for: .radar, at: now).dataState, "Waiting")
        XCTAssertEqual(model.row(for: .radar, at: now).value, "No readings yet")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Live")
    }

    func testStaleRadarFrameKeepsTheLinkButAwaitsTheRadar() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed())
        model.receive(try TelemetryFixture.feed(at: 1, bodies: ["radar": ["status": "stale", "stale": true,
            "radar_present": NSNull(), "age_seconds": 3.5, "warning": "UNKNOWN", "target_count": NSNull()]]))
        let row = model.row(for: .radar, at: now.addingTimeInterval(1))
        XCTAssertEqual(row.device, "BLE connected · awaiting radar")
        XCTAssertEqual(row.deviceTone, .waiting)
        XCTAssertEqual(row.dataState, "Stale")
        XCTAssertEqual(row.value, "0 targets")
        for change in [["status": "stale"], ["stale": true], ["stale": NSNull()], ["age_seconds": NSNull()], ["age_seconds": 2.0]] as [[String: Any]] {
            let contradictory = TelemetryModel()
            contradictory.receive(try TelemetryFixture.feed(bodies: ["radar": change]))
            XCTAssertNotEqual(contradictory.row(for: .radar, at: now).dataState, "Live", "\(change)")
            XCTAssertNotNil(contradictory.row(for: .radar, at: now).receivedAt)
        }
    }

    func testMalformedOrMissingSensorDoesNotHideOtherSensors() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed(bodies: ["uwb": ["distance_m": "bad"], "lora": nil]))
        XCTAssertNil(model.row(for: .uwb, at: now).receivedAt)
        XCTAssertEqual(model.row(for: .uwb, at: now).dataState, "Waiting")
        XCTAssertEqual(model.row(for: .uwb, at: now).device, "USB connected")
        XCTAssertEqual(model.row(for: .lora, at: now).dataState, "Waiting")
        XCTAssertEqual(model.row(for: .lora, at: now).device, "Unknown")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Live")
        XCTAssertEqual(model.row(for: .gps, at: now).value, "Fix acquired · 8 satellites")
        XCTAssertEqual(model.row(for: .radar, at: now).dataState, "Live")
    }

    func testMissingFutureInvalidAndWrongPeerSamplesNeverBecomeLive() throws {
        let target: [String: Any] = ["angle_deg": 0, "distance_m": 300, "direction": 1, "speed_kmh": 10, "snr": 5]
        let badBodies: [[String: [String: Any]?]] = [
            ["gps": ["latitude": 91], "uwb": ["distance_m": -1], "radar": ["target_count": 1], "lora": ["received_at_ms": 0]],
            ["gps": ["received_at_ms": sent + 1], "uwb": ["received_at_ms": NSNull()],
             "radar": ["received_at_ms": 0], "lora": ["received_at_ms": sent + 1]],
            ["gps": ["fix_valid": NSNull()], "uwb": ["peer_address": "AA01"],
             "radar": ["target_count": 1, "targets": [target]], "lora": ["received_at_ms": "soon"]],
            ["gps": ["satellites_used": -1], "uwb": ["distance_m": NSNull()],
             "radar": ["radar_present": false], "lora": ["received_at_ms": NSNull()]]
        ]
        for bodies in badBodies {
            let model = TelemetryModel()
            model.receive(try TelemetryFixture.feed(bodies: bodies))
            for row in model.rows(at: now) {
                XCTAssertNil(row.receivedAt, row.sensor.name)
                XCTAssertEqual(row.dataState, "Waiting", row.sensor.name)
                XCTAssertEqual(row.value, "No readings yet", row.sensor.name)
            }
        }
    }

    func testLoRaPeerSilenceIsNotLiveAndDoesNotShowTheRadioResponding() throws {
        let model = TelemetryModel()
        // The peer has never been heard: the Pi sends no receipt time.
        model.receive(try TelemetryFixture.feed(bodies: ["lora": ["connected": false, "received_at_ms": NSNull()]]))
        XCTAssertEqual(model.row(for: .lora, at: now).device, "Unknown")
        XCTAssertEqual(model.row(for: .lora, at: now).dataState, "Waiting")
        XCTAssertNil(model.row(for: .lora, at: now).receivedAt)
        // The peer went silent twenty seconds ago: its last packet stays, dated.
        model.receive(try TelemetryFixture.feed(bodies: ["lora": ["connected": false, "received_at_ms": sent - 20_000]]))
        let row = model.row(for: .lora, at: now)
        XCTAssertEqual(row.device, "Unknown")
        XCTAssertEqual(row.dataState, "Stale")
        XCTAssertEqual(row.value, "Packet received")
        XCTAssertEqual(row.ageText, "20s ago")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Live")
    }

    func testOptionalSatelliteCount() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed(bodies: ["gps": ["satellites_used": NSNull(), "receiver_reporting": false]]))
        XCTAssertEqual(model.row(for: .gps, at: now).value, "Fix acquired")
        XCTAssertEqual(model.row(for: .gps, at: now).device, "Receiver detected")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Live")
    }

    func testOlderReadingNeverReplacesTheRetainedOne() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed())
        model.receive(try TelemetryFixture.feed(at: 1, bodies: ["uwb": ["received_at_ms": sent - 2000, "distance_m": 9]]))
        let row = model.row(for: .uwb, at: now.addingTimeInterval(1))
        XCTAssertEqual(row.value, "0.53 m")
        XCTAssertEqual(row.dataState, "Stale")
    }

    func testRestartWithCorrectedClockCanReplaceAnOlderSessionsReadings() throws {
        let model = TelemetryModel()
        model.receive(try TelemetryFixture.feed(at: 3_600, session: "before"))
        model.stop()
        model.receive(try TelemetryFixture.feed(session: "after", bodies: ["radar": nil]))
        XCTAssertEqual(model.row(for: .uwb, at: now).dataState, "Live")
        XCTAssertEqual(model.row(for: .uwb, at: now).receivedAt, now.addingTimeInterval(-0.5))
        XCTAssertNil(model.row(for: .radar, at: now).receivedAt)
    }
}
