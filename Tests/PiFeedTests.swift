import XCTest
import Network
@testable import Argos

/// The Pi's UDP feed, with synthetic values only.
@MainActor
final class PiFeedTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_700_000_000)
    private var sent: Double { now.timeIntervalSince1970 * 1000 }

    private func datagram(_ kind: String, seq: Int = 1, device: String = "pi0805", rider: Int = 1,
                          session: String = "a", sentAt: Double? = nil, body: [String: Any]) throws -> Data {
        try JSONSerialization.data(withJSONObject: ["v": 1, "kind": kind, "device": device, "rider_id": rider,
            "session": session, "seq": seq, "sent_at_ms": sentAt ?? sent, "body": body])
    }

    private var radar: [String: Any] {
        ["schema_version": 1, "source": "rear-radar", "status": "ok", "connected": true, "stale": false,
         "radar_present": true, "received_at_ms": sent - 100, "age_seconds": 0.1, "sequence": 7,
         "warning": "SAFE", "target_count": 0, "targets": []]
    }

    func testRejectsMalformedMismatchedAndOversizedDatagrams() throws {
        XCTAssertNotNil(PiDatagram.decode(try datagram("radar", body: radar), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(Data("not json".utf8), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("camera", body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", device: "pi0805", rider: 2, body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", device: "elsewhere", body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", seq: 0, body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", body: ["pad": String(repeating: "x", count: 5000)]), receivedAt: now))
    }

    func testOnlyTailnetSendersAreTrusted() {
        func endpoint(_ host: String) -> NWEndpoint { .hostPort(host: NWEndpoint.Host(host), port: 8770) }
        XCTAssertTrue(PiFeed.trusted(endpoint("100.64.10.1")))
        XCTAssertTrue(PiFeed.trusted(endpoint("fd7a:115c:a1e0::a01")))
        XCTAssertFalse(PiFeed.trusted(endpoint("192.168.1.20")))
        XCTAssertFalse(PiFeed.trusted(endpoint("100.128.0.1")))
        XCTAssertFalse(PiFeed.trusted(endpoint("8.8.8.8")))
        XCTAssertEqual(PiFeed.device(for: "http://100.64.10.2:8766"), "pi2304")
        XCTAssertEqual(PiFeed.device(for: "http://pi0805.example-tailnet.ts.net:8766"), "pi0805")
        XCTAssertNil(PiFeed.device(for: "http://other.example-tailnet.ts.net:8766"))
    }

    func testReorderedDatagramsNeverReplaceNewerReadingsAndRestartResets() throws {
        var state = PiFeedState()
        func accept(_ seq: Int, session: String = "a", distance: Double) throws -> Bool {
            state.accept(try XCTUnwrap(PiDatagram.decode(try datagram("uwb", seq: seq, session: session,
                body: ["distance_m": distance, "peer_address": "AA02", "received_at_ms": sent - 100]), receivedAt: now)))
        }
        XCTAssertTrue(try accept(5, distance: 1))
        XCTAssertFalse(try accept(4, distance: 9))
        XCTAssertFalse(try accept(5, distance: 9))
        XCTAssertEqual(state.latest["uwb"]?.body["distance_m"] as? Double, 1)
        XCTAssertTrue(try accept(1, session: "b", distance: 2))
        XCTAssertEqual(state.latest["uwb"]?.body["distance_m"] as? Double, 2)
    }

    func testRadarBodyDecodesAndAgesFromArrival() throws {
        let value = try XCTUnwrap(PiDatagram.decode(try datagram("radar", body: radar), receivedAt: now))
        let snapshot = try XCTUnwrap(value.decodeBody(RearRadarSnapshot.self))
        let model = RearRadarModel()
        model.receive(snapshot, requestStartedAt: value.receivedAt, now: now)
        XCTAssertTrue(model.hasFreshReading(at: now.addingTimeInterval(1)))
        XCTAssertFalse(model.hasFreshReading(at: now.addingTimeInterval(2)))
    }

    func testPositionUsesThePiClockAndExpires() throws {
        var state = PiFeedState()
        state.accept(try XCTUnwrap(PiDatagram.decode(try datagram("gps", seq: 3, body: ["fix_valid": true,
            "received_at_ms": sent - 400, "latitude": 37.65, "longitude": 126.77, "speed_kmh": 18.5,
            "satellites_used": 9]), receivedAt: now)))
        let position = try XCTUnwrap(state.position(now: now.addingTimeInterval(1)))
        XCTAssertEqual(position.sampleAgeS ?? 0, 1.4, accuracy: 0.001)
        XCTAssertNotNil(position.livePoint(receivedAt: now.addingTimeInterval(1), now: now.addingTimeInterval(1)))
        XCTAssertEqual(position.position?.speedKmh, 18.5)
        XCTAssertNil(state.position(now: now.addingTimeInterval(4))?.livePoint(
            receivedAt: now.addingTimeInterval(4), now: now.addingTimeInterval(4)))

        var indoors = PiFeedState()
        indoors.accept(try XCTUnwrap(PiDatagram.decode(try datagram("gps", body: ["fix_valid": false,
            "received_at_ms": sent - 400, "latitude": NSNull(), "longitude": NSNull(), "satellites_used": 0]), receivedAt: now)))
        XCTAssertNil(try XCTUnwrap(indoors.position(now: now)).livePoint(receivedAt: now, now: now))
    }

    func testTelemetryRowsFromPushedReadings() throws {
        var state = PiFeedState()
        let bodies: [(String, [String: Any])] = [
            ("gps", ["fix_valid": true, "received_at_ms": sent - 400, "recorded_at_ms": sent - 400,
                     "latitude": 37.65, "longitude": 126.77, "satellites_used": 9]),
            ("uwb", ["distance_m": 1.25, "peer_address": "AA02", "received_at_ms": sent - 300]),
            ("radar", radar),
            ("lora", ["connected": true, "received_at_ms": sent - 2000, "fix_valid": false])]
        for (index, entry) in bodies.enumerated() {
            state.accept(try XCTUnwrap(PiDatagram.decode(try datagram(entry.0, seq: index + 1, body: entry.1), receivedAt: now)))
        }
        let latest = try XCTUnwrap(state.telemetry())
        XCTAssertTrue(latest.snapshot.valid)
        let model = TelemetryModel()
        model.receive(latest.snapshot, requestStartedAt: latest.receivedAt)
        let rows = Dictionary(uniqueKeysWithValues: model.rows(at: now).map { ($0.sensor, $0) })
        XCTAssertEqual(rows[.gps]?.dataState, "Live")
        XCTAssertEqual(rows[.gps]?.device, "Receiver detected")
        XCTAssertEqual(rows[.uwb]?.value, "1.25 m")
        XCTAssertEqual(rows[.uwb]?.device, "USB connected")
        XCTAssertEqual(rows[.radar]?.dataState, "Live")
        XCTAssertEqual(rows[.radar]?.device, "BLE connected")
        XCTAssertEqual(rows[.lora]?.value, "Peer connected")
        XCTAssertEqual(rows[.lora]?.dataState, "Live")
        XCTAssertEqual(rows[.lora]?.device, "Responding")
        // A silent feed ages out without any further datagram.
        XCTAssertEqual(model.row(for: .radar, at: now.addingTimeInterval(3)).dataState, "Stale")
        XCTAssertEqual(model.row(for: .gps, at: now.addingTimeInterval(10)).dataState, "Unavailable")
    }

    func testNoFixWithoutSatellitesDoesNotClaimAReceiver() throws {
        var state = PiFeedState()
        state.accept(try XCTUnwrap(PiDatagram.decode(try datagram("gps", body: ["fix_valid": false,
            "received_at_ms": sent - 400, "satellites_used": 0]), receivedAt: now)))
        let latest = try XCTUnwrap(state.telemetry())
        let model = TelemetryModel()
        model.receive(latest.snapshot, requestStartedAt: latest.receivedAt)
        XCTAssertEqual(model.row(for: .gps, at: now).device, "Unknown")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Waiting")
        // Indoors the receiver still reports to GPSD, and the Pi says so.
        state.accept(try XCTUnwrap(PiDatagram.decode(try datagram("gps", seq: 2, body: ["fix_valid": false,
            "received_at_ms": sent - 400, "satellites_used": 0, "receiver_reporting": true]), receivedAt: now)))
        let indoors = try XCTUnwrap(state.telemetry())
        model.receive(indoors.snapshot, requestStartedAt: indoors.receivedAt)
        XCTAssertEqual(model.row(for: .gps, at: now).device, "Receiver detected")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Waiting")
    }
}
