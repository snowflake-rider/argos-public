import XCTest
import Network
@testable import Argos

/// The Pi's UDP feed, with synthetic values only.
@MainActor
final class PiFeedTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_700_000_000)
    private var sent: Double { now.timeIntervalSince1970 * 1000 }

    func testSharedPiReplyUsesThePhoneInitiatedUDPSocket() async throws {
        // Keep the ordinary push listener active as on a real phone. The return
        // packet must still reach the connection that opened the shared Pi path.
        PiFeed.shared.start()
        let pi = try NWListener(using: .udp, on: NWEndpoint.Port(rawValue: PiFeed.piPort)!)
        let received = expectation(description: "Reply on phone-initiated UDP connection")
        let payload = Data("synthetic-pi-reply".utf8)
        pi.newConnectionHandler = { connection in
            connection.start(queue: .main)
            connection.receiveMessage { data, _, _, error in
                XCTAssertNil(error)
                XCTAssertEqual(data, Data([0]))
                if case .hostPort(_, let port) = connection.endpoint { XCTAssertNotEqual(port.rawValue, 0) }
                connection.send(content: payload, completion: .contentProcessed { _ in })
            }
        }
        pi.start(queue: .main)
        let phone = PiFeed.returnConnection(host: "127.0.0.1")
        defer { phone.cancel(); pi.cancel() }
        phone.start(queue: .main)
        phone.receiveMessage { data, _, _, error in
            XCTAssertNil(error)
            XCTAssertEqual(data, payload)
            received.fulfill()
        }
        phone.send(content: Data([0]), completion: .contentProcessed { _ in })
        await fulfillment(of: [received], timeout: 5)
    }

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
        XCTAssertNotNil(PiDatagram.decode(try datagram("radar", device: "pi2305", rider: 2, body: radar), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("radar", device: "pi2304", rider: 2, body: radar), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("radar", device: "pi2305", rider: 1, body: radar), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(Data("not json".utf8), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("camera", body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", device: "pi0805", rider: 2, body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", device: "elsewhere", body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", seq: 0, body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", sentAt: 0, body: [:]), receivedAt: now))
        XCTAssertNil(PiDatagram.decode(try datagram("gps", body: ["pad": String(repeating: "x", count: 5000)]), receivedAt: now))
    }

    func testOnlyTailnetSendersAreTrusted() {
        func endpoint(_ host: String) -> NWEndpoint { .hostPort(host: NWEndpoint.Host(host), port: 8770) }
        XCTAssertTrue(PiFeed.trusted(endpoint("100.64.10.1")))
        XCTAssertTrue(PiFeed.trusted(endpoint("fd7a:115c:a1e0::a01")))
        XCTAssertFalse(PiFeed.trusted(endpoint("192.168.1.20")))
        XCTAssertFalse(PiFeed.trusted(endpoint("100.128.0.1")))
        XCTAssertFalse(PiFeed.trusted(endpoint("8.8.8.8")))
        XCTAssertEqual(PiFeed.device(for: "http://100.64.10.3:8766"), "pi2305")
        XCTAssertNil(PiFeed.device(for: "http://100.64.10.2:8766"))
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
        XCTAssertFalse(try accept(6, session: "a", distance: 99), "Delayed packet from before the restart")
        XCTAssertEqual(state.session, "b")
        XCTAssertEqual(state.latest["uwb"]?.body["distance_m"] as? Double, 2)
    }

    func testAClockCorrectionCannotLeaveAnOldSensorInChargeOfNewReadings() throws {
        var feed = PiFeedState()
        let ahead = sent + 3_600_000
        let old = try datagram("uwb", seq: 1, sentAt: ahead, body: [
            "distance_m": 44, "peer_address": "AA02", "received_at_ms": ahead - 100])
        feed.accept(try XCTUnwrap(PiDatagram.decode(old, receivedAt: now)))
        let model = TelemetryModel()
        model.receive(feed)
        let corrected = now.addingTimeInterval(1)
        let gps = try datagram("gps", seq: 3, sentAt: sent + 1000, body: [
            "fix_valid": true, "latitude": 37, "longitude": 127, "received_at_ms": sent + 800])
        feed.accept(try XCTUnwrap(PiDatagram.decode(gps, receivedAt: corrected)))
        model.receive(feed)
        XCTAssertEqual(feed.newest?.seq, 3)
        XCTAssertEqual(model.row(for: .gps, at: corrected).dataState, "Live")
        XCTAssertNil(feed.reading(.uwb))
        let delayed = try datagram("uwb", seq: 2, sentAt: ahead + 10, body: [
            "distance_m": 45, "peer_address": "AA02", "received_at_ms": ahead])
        XCTAssertFalse(feed.accept(try XCTUnwrap(PiDatagram.decode(delayed, receivedAt: corrected))))
        let fresh = try datagram("uwb", seq: 4, sentAt: sent + 1000, body: [
            "distance_m": 2, "peer_address": "AA02", "received_at_ms": sent + 900])
        feed.accept(try XCTUnwrap(PiDatagram.decode(fresh, receivedAt: corrected)))
        model.receive(feed)
        XCTAssertEqual(model.row(for: .uwb, at: corrected).value, "2.00 m")
        XCTAssertEqual(model.row(for: .uwb, at: corrected).dataState, "Live")
    }

    func testRadarBodyDecodesAndAgesFromArrival() throws {
        let value = try XCTUnwrap(PiDatagram.decode(try datagram("radar", body: radar), receivedAt: now))
        let snapshot = try XCTUnwrap(value.decodeBody(RearRadarSnapshot.self))
        let model = RearRadarModel()
        model.receive(snapshot, requestStartedAt: value.receivedAt, now: now)
        XCTAssertTrue(model.hasFreshReading(at: now.addingTimeInterval(1)))
        XCTAssertFalse(model.hasFreshReading(at: now.addingTimeInterval(2)))
    }

    func testLateEmptyRadarCannotClearAWarningAfterNewerGPSAndFreshRadarRecovers() throws {
        var feed = PiFeedState()
        let model = RearRadarModel()
        var warning = radar
        warning["warning"] = "DANGER"
        warning["target_count"] = 1
        warning["targets"] = [["angle_deg": 0, "distance_m": 6, "direction": 1,
                                "speed_kmh": 30, "snr": 90]]
        let danger = try datagram("radar", seq: 10, body: warning)
        XCTAssertTrue(feed.accept(try XCTUnwrap(PiDatagram.decode(danger, receivedAt: now))))
        model.receive(feed, now: now)
        XCTAssertEqual(model.snapshot?.warning, "DANGER")
        let gps = try datagram("gps", seq: 24, sentAt: sent + 3000, body: ["received_at_ms": sent + 3000])
        XCTAssertTrue(feed.accept(try XCTUnwrap(PiDatagram.decode(gps, receivedAt: now.addingTimeInterval(3)))))
        let delayed = now.addingTimeInterval(3.05)
        let old = try XCTUnwrap(PiDatagram.decode(try datagram("radar", seq: 11, body: radar), receivedAt: delayed))
        XCTAssertTrue(feed.accept(old))
        XCTAssertFalse(feed.accept(old))
        model.receive(feed, now: delayed)
        XCTAssertNil(feed.reading(.radar)?.liveAge(for: .radar, at: delayed))
        XCTAssertFalse(model.hasFreshReading(at: delayed))
        XCTAssertEqual(model.snapshot?.warning, "DANGER")
        XCTAssertEqual(model.requestStartedAt, now)

        var empty = radar
        empty["received_at_ms"] = sent + 3100
        let fresh = try datagram("radar", seq: 25, sentAt: sent + 3200, body: empty)
        let recovered = now.addingTimeInterval(3.2)
        XCTAssertTrue(feed.accept(try XCTUnwrap(PiDatagram.decode(fresh, receivedAt: recovered))))
        model.receive(feed, now: recovered)
        XCTAssertTrue(model.hasFreshReading(at: recovered))
        XCTAssertEqual(model.snapshot?.warning, "SAFE")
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

    func testDelayedGPSPacketCannotResetAgeAfterANewerSensorPacket() throws {
        var feed = PiFeedState()
        let newer = try datagram("uwb", seq: 20, sentAt: sent + 4000, body: [:])
        let old = try datagram("gps", seq: 4, body: ["received_at_ms": sent - 100, "fix_valid": true,
                                                    "latitude": 37, "longitude": 127])
        let late = now.addingTimeInterval(4.1)
        XCTAssertTrue(feed.accept(try XCTUnwrap(PiDatagram.decode(newer, receivedAt: now.addingTimeInterval(4)))))
        XCTAssertTrue(feed.accept(try XCTUnwrap(PiDatagram.decode(old, receivedAt: late))))
        XCTAssertNil(feed.position(now: late)?.livePoint(receivedAt: late, now: late))
    }

    func testTelemetryRowsFromPushedReadings() throws {
        var state = PiFeedState()
        let bodies: [(String, [String: Any])] = [
            ("gps", ["fix_valid": true, "received_at_ms": sent - 400,
                     "latitude": 37.65, "longitude": 126.77, "satellites_used": 9]),
            ("uwb", ["distance_m": 1.25, "peer_address": "AA02", "received_at_ms": sent - 300]),
            ("radar", radar),
            ("lora", ["connected": true, "received_at_ms": sent - 2000, "fix_valid": false])]
        for (index, entry) in bodies.enumerated() {
            state.accept(try XCTUnwrap(PiDatagram.decode(try datagram(entry.0, seq: index + 1, body: entry.1), receivedAt: now)))
        }
        let model = TelemetryModel()
        model.receive(state)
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
        let model = TelemetryModel()
        model.receive(state)
        XCTAssertEqual(model.row(for: .gps, at: now).device, "Unknown")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Waiting")
        // Indoors the receiver still reports to GPSD, and the Pi says so.
        state.accept(try XCTUnwrap(PiDatagram.decode(try datagram("gps", seq: 2, body: ["fix_valid": false,
            "received_at_ms": sent - 400, "satellites_used": 0, "receiver_reporting": true]), receivedAt: now)))
        model.receive(state)
        XCTAssertEqual(model.row(for: .gps, at: now).device, "Receiver detected")
        XCTAssertEqual(model.row(for: .gps, at: now).dataState, "Waiting")
    }

    /// Datagrams printed by `argos-sensor-stream`'s own encoder (`gps_payload` and `push` in
    /// devices/pi/src/sensor_stream.c) for the same two readings at a fixed time: `old` is the
    /// stream at argos-pi 0f27bd6, `new` the stream without the retired fields (`schema_version`,
    /// `type`, `source`, `row_id`, `inferred`, `recorded_at_ms`). Not hand-written.
    private static let captured: [(name: String, old: String, new: String)] = [
        ("fix",
         #"{"v":1,"kind":"gps","device":"pi0805","rider_id":1,"session":"0123456789abcdef0123456789abcdef","seq":1,"sent_at_ms":1791800000400,"body":{"schema_version":1,"type":"gps.live","event_id":"r1:0123456789abcdef0123456789abcdef:gps:4821","rider_id":1,"device":"/dev/argos-gps","source":"gpsd-direct","session":"0123456789abcdef0123456789abcdef","row_id":"4821","sequence":4821,"synthetic":false,"inferred":false,"fix_valid":true,"received_at_ms":1791800000000,"recorded_at_ms":1791800000000,"ts_ms":1791799999000,"latitude":37.6555,"longitude":126.765,"speed_kmh":18.4,"course_deg":271.5,"altitude_m":18.2,"satellites_used":11,"fix_quality":1,"hdop":0.8,"receiver_reporting":true}}"#,
         #"{"v":1,"kind":"gps","device":"pi0805","rider_id":1,"session":"0123456789abcdef0123456789abcdef","seq":1,"sent_at_ms":1791800000400,"body":{"event_id":"r1:0123456789abcdef0123456789abcdef:gps:4821","rider_id":1,"device":"/dev/argos-gps","session":"0123456789abcdef0123456789abcdef","sequence":4821,"synthetic":false,"fix_valid":true,"received_at_ms":1791800000000,"ts_ms":1791799999000,"latitude":37.6555,"longitude":126.765,"speed_kmh":18.4,"course_deg":271.5,"altitude_m":18.2,"satellites_used":11,"fix_quality":1,"hdop":0.8,"receiver_reporting":true}}"#),
        ("no fix",
         #"{"v":1,"kind":"gps","device":"pi0805","rider_id":1,"session":"0123456789abcdef0123456789abcdef","seq":2,"sent_at_ms":1791800000400,"body":{"schema_version":1,"type":"gps.live","event_id":"r1:0123456789abcdef0123456789abcdef:gps:4822","rider_id":1,"device":"/dev/argos-gps","source":"gpsd-direct","session":"0123456789abcdef0123456789abcdef","row_id":"4822","sequence":4822,"synthetic":false,"inferred":false,"fix_valid":false,"received_at_ms":1791800000000,"recorded_at_ms":1791800000000,"ts_ms":null,"latitude":null,"longitude":null,"satellites_used":0,"fix_quality":0,"receiver_reporting":true}}"#,
         #"{"v":1,"kind":"gps","device":"pi0805","rider_id":1,"session":"0123456789abcdef0123456789abcdef","seq":2,"sent_at_ms":1791800000400,"body":{"event_id":"r1:0123456789abcdef0123456789abcdef:gps:4822","rider_id":1,"device":"/dev/argos-gps","session":"0123456789abcdef0123456789abcdef","sequence":4822,"synthetic":false,"fix_valid":false,"received_at_ms":1791800000000,"ts_ms":null,"latitude":null,"longitude":null,"satellites_used":0,"fix_quality":0,"receiver_reporting":true}}"#)]

    func testOldAndNewPiGPSDatagramsDecodeToTheSameReading() throws {
        let arrived = Date(timeIntervalSince1970: 1_791_800_000.4)
        for (name, old, new) in Self.captured {
            XCTAssertLessThan(new.utf8.count, old.utf8.count, name)
            var states: [PiFeedState] = []
            for text in [old, new] {
                let datagram = try XCTUnwrap(PiDatagram.decode(Data(text.utf8), receivedAt: arrived), name)
                XCTAssertEqual(datagram.device, "pi0805")
                var state = PiFeedState()
                XCTAssertTrue(state.accept(datagram))
                states.append(state)
            }
            let positions = try states.map { try XCTUnwrap($0.position(now: arrived.addingTimeInterval(1)), name) }
            let fixed = name == "fix"
            for position in positions {
                XCTAssertEqual(position.sampleAgeS ?? 0, 1.4, accuracy: 0.001)
                XCTAssertFalse(position.stale)
                XCTAssertEqual(position.fixValid, fixed)
                XCTAssertEqual(position.position?.fixValid, fixed)
                XCTAssertEqual(position.position?.lat, fixed ? 37.6555 : nil)
                XCTAssertEqual(position.position?.lon, fixed ? 126.765 : nil)
                XCTAssertEqual(position.position?.speedKmh, fixed ? 18.4 : nil)
                XCTAssertEqual(position.position?.coordinate == nil, !fixed)
                let later = arrived.addingTimeInterval(1)
                XCTAssertEqual(position.livePoint(receivedAt: later, now: later) != nil, fixed)
            }
            let rows = states.map { state -> TelemetryRow in
                let model = TelemetryModel()
                model.receive(state)
                return model.row(for: .gps, at: arrived)
            }
            for row in rows {
                XCTAssertEqual(row.device, "Receiver detected")
                XCTAssertEqual(row.dataState, fixed ? "Live" : "Waiting")
                XCTAssertEqual(row.value, fixed ? "Fix acquired · 11 satellites" : "Waiting for satellites · 0 used")
                XCTAssertEqual(row.receivedAt, Date(timeIntervalSince1970: 1_791_800_000))
                XCTAssertEqual(row.age ?? -1, 0.4, accuracy: 0.001)
            }
            XCTAssertEqual(rows[0].deviceTone, rows[1].deviceTone)
            XCTAssertEqual(rows[0].dataTone, rows[1].dataTone)
        }
    }
}
