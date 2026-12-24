import Network
import XCTest
@testable import Argos

@MainActor
final class WebSensorSharingTests: XCTestCase {
    private let rider = Rider.all[0]
    private let now = TelemetryFixture.now
    private let sent = TelemetryFixture.sent
    private let suite = "WebSensorSharingTests." + UUID().uuidString
    private var defaults: UserDefaults!
    private var api: MacAPI!

    override func setUp() {
        defaults = UserDefaults(suiteName: suite)
        api = MacAPI(userID: "first", info: ["ArgosSessionAPIURL": "https://example.invalid"])
        api.transport = StubURLProtocol.session()
        api.token = { "signed-in" }
        StubURLProtocol.requests = []
        StubURLProtocol.respond = { _ in
            XCTFail("Unexpected sensor upload")
            throw URLError(.cancelled)
        }
    }

    override func tearDown() {
        api.transport.invalidateAndCancel()
        StubURLProtocol.respond = nil
        defaults.removePersistentDomain(forName: suite)
    }

    private func sender(_ ip: String) -> NWEndpoint { .hostPort(host: NWEndpoint.Host(ip), port: 8771) }

    private func snapshot(_ bodies: [String: [String: Any]?] = [:], after: TimeInterval = 0) throws -> WebSensorSnapshot {
        let feed = try TelemetryFixture.feed(sender: sender(rider.piIPv4), bodies: bodies)
        return WebSensorSnapshot(device: rider.pi, feed: feed, at: now.addingTimeInterval(after))
    }

    func testOnlyAllowedFieldsLeavePhoneEvenWithCoordinatesAndRawFrames() throws {
        let value = try snapshot([
            "uwb": ["distance_m": 0.53125, "raw": "range"],
            "radar": ["device_address": "private", "frame": "raw"],
            "lora": ["latitude": 37.6, "longitude": 126.8, "peer_id": 2, "fix_valid": true]
        ], after: 0.75)
        let json = try JSONSerialization.jsonObject(with: JSONEncoder().encode(value)) as? NSDictionary
        XCTAssertEqual(json, [
            "device": rider.pi, "sent_at_ms": Int64(sent) + 750,
            "uwb": ["age_ms": 1250, "distance_m": 0.53125],
            "radar": ["age_ms": 1250, "targets": 0],
            "lora": ["age_ms": 1250]
        ])
    }

    func testEachSensorExpiresAtItsOwnBoundaryIncludingFrameAgeAndTransit() throws {
        let readings: [String: [String: Any]?] = [
            "uwb": ["distance_m": 500.0, "received_at_ms": sent - 7500],
            "radar": ["age_seconds": 1.5],
            "lora": ["transmitted_at_ms": sent - 14500]
        ]
        let fresh = try snapshot(readings, after: 0.25)
        XCTAssertEqual(fresh.uwb?.distanceM, 500)
        XCTAssertEqual(fresh.uwb?.ageMs, 7750)
        XCTAssertEqual(fresh.radar?.ageMs, 1750)
        XCTAssertEqual(fresh.lora?.ageMs, 14750)
        XCTAssertTrue(try snapshot(readings, after: 0.5).isEmpty)
        XCTAssertTrue(try snapshot(after: 6).isEmpty)
        XCTAssertTrue(try snapshot(after: -1).isEmpty)
        XCTAssertNil(try snapshot(after: 1.5).radar)
        XCTAssertNotNil(try snapshot(after: 1.5).lora)
    }

    func testMalformedOrUnavailableMeasurementsAreOmittedIndependently() throws {
        XCTAssertTrue(try snapshot(["uwb": ["distance_m": 500.01], "radar": ["stale": true],
                                    "lora": ["connected": false]]).isEmpty)
        XCTAssertTrue(try snapshot(["uwb": ["peer_address": "wrong"], "radar": ["target_count": 11],
                                    "lora": ["received_at_ms": sent + 1]]).isEmpty)
        let range = try snapshot(["gps": nil, "radar": nil, "lora": nil, "uwb": ["distance_m": 0]])
        XCTAssertEqual(range.uwb?.distanceM, 0)
        XCTAssertNil(range.radar)
        XCTAssertNil(range.lora)
    }

    func testAnUnrelatedPacketCannotMakeFutureReadingsValid() throws {
        var feed = try TelemetryFixture.feed(sender: sender(rider.piIPv4), bodies: [
            "uwb": ["received_at_ms": sent + 500],
            "radar": ["received_at_ms": sent + 500],
            "lora": ["transmitted_at_ms": sent + 500, "fix_valid": true,
                     "fix_at_ms": sent + 500, "latitude": 37.0, "longitude": 127.0]
        ])
        XCTAssertTrue(WebSensorSnapshot(device: rider.pi, feed: feed, at: now).isEmpty)
        let later = now.addingTimeInterval(1)
        let packet = try JSONSerialization.data(withJSONObject: ["v": 1, "kind": "gps", "device": rider.pi,
            "rider_id": rider.id, "session": feed.session, "seq": 10, "sent_at_ms": sent + 1_000,
            "body": ["received_at_ms": sent + 900, "fix_valid": false]])
        feed.accept(try XCTUnwrap(PiDatagram.decode(packet, receivedAt: later, sender: sender(rider.piIPv4))))
        XCTAssertTrue(WebSensorSnapshot(device: rider.pi, feed: feed, at: later).isEmpty)
        XCTAssertNil(feed.teamUWB(at: later))
        XCTAssertNil(feed.teamLoRa(at: later))
        XCTAssertNil(RideCommentator.uwbDistance(feed, now: later))
    }

    func testSimulatorCannotPermanentlyRetireThePairedPiSession() throws {
        let paired = try TelemetryFixture.feed(sender: sender(rider.piIPv4))
        var feed = paired
        let simulated = try TelemetryFixture.feed(session: "sim-demo")
        feed.accept(try XCTUnwrap(simulated.latest["uwb"]))
        XCTAssertTrue(WebSensorSnapshot(device: rider.pi, feed: feed, at: now).isEmpty)
        XCTAssertTrue(feed.accept(try XCTUnwrap(paired.latest["uwb"])))
        XCTAssertNotNil(WebSensorSnapshot(device: rider.pi, feed: feed, at: now).uwb)
    }

    func testDelayedGPSDoesNotReviveSensorsThatExpiredOnThePhone() throws {
        var feed = try TelemetryFixture.feed(sender: sender(rider.piIPv4), bodies: [
            "lora": ["fix_valid": true, "fix_at_ms": sent, "latitude": 37.0, "longitude": 127.0]
        ])
        let later = now.addingTimeInterval(16)
        XCTAssertTrue(WebSensorSnapshot(device: rider.pi, feed: feed, at: later).isEmpty)
        // A GPS packet sent almost immediately can arrive long after the other sensors.
        let packet = try JSONSerialization.data(withJSONObject: ["v": 1, "kind": "gps", "device": rider.pi,
            "rider_id": rider.id, "session": feed.session, "seq": 10, "sent_at_ms": sent + 100,
            "body": ["received_at_ms": sent, "fix_valid": false]])
        feed.accept(try XCTUnwrap(PiDatagram.decode(packet, receivedAt: later, sender: sender(rider.piIPv4))))
        XCTAssertTrue(feed.reachable(at: later))
        XCTAssertTrue(WebSensorSnapshot(device: rider.pi, feed: feed, at: later).isEmpty)
        XCTAssertNil(feed.teamUWB(at: later)?.distance(receivedAt: later, now: later))
        XCTAssertNil(feed.teamLoRa(at: later)?.coordinate(receivedAt: later, now: later))
        XCTAssertNil(RideCommentator.uwbDistance(feed, now: later))
    }

    func testOnlyDatagramsFromTheNamedPiCanBeShared() throws {
        for owner in Rider.all {
            for ip in [owner.piIPv4, owner.piIPv6] {
                let feed = try TelemetryFixture.feed(device: owner.pi, sender: sender(ip))
                XCTAssertFalse(WebSensorSnapshot(device: owner.pi, feed: feed, at: now).isEmpty)
                let other = Rider.all.first { $0 != owner }!
                XCTAssertTrue(WebSensorSnapshot(device: other.pi, feed: feed, at: now).isEmpty)
            }
        }
        let rejected = try [
            TelemetryFixture.feed(),
            TelemetryFixture.feed(sender: sender("127.0.0.1")),
            TelemetryFixture.feed(sender: sender(Rider.all[1].piIPv4)),
            TelemetryFixture.feed(sender: sender(rider.piIPv4), session: "sim-session"),
            TelemetryFixture.feed(sender: sender(rider.piIPv4), bodies: ["gps": ["synthetic": true]]),
            TelemetryFixture.feed(sender: sender(rider.piIPv4), bodies: ["radar": ["synthetic": true]])
        ]
        for feed in rejected {
            XCTAssertTrue(WebSensorSnapshot(device: rider.pi, feed: feed, at: now).isEmpty)
            XCTAssertNotNil(feed.reading(.uwb)?.live, "Local telemetry still works")
        }
    }

    func testSignedInAccountMustOwnExactConfiguredPiAndUseRealFeed() throws {
        var current: WebSensorSharing.Account = ("first", rider.emails[0].uppercased())
        let sharing = WebSensorSharing(userID: "first", defaults: defaults, realPi: true, account: { current })
        for alias in [rider.pi, rider.piIPv4, rider.piIPv6] {
            XCTAssertEqual(sharing.device(for: try PiSelection.address(magicDNS: alias)), rider.pi)
        }
        XCTAssertNil(sharing.device(for: Rider.all[1].piAddress))
        XCTAssertNil(sharing.device(for: try PiSelection.address(magicDNS: rider.pi + ".other.ts.net")))
        XCTAssertNil(WebSensorSharing(userID: "first", defaults: defaults, realPi: false,
                                      account: { current }).device(for: rider.piAddress))
        #if targetEnvironment(simulator)
        XCTAssertFalse(WebSensorSharing.supportsSharing)
        #endif
        current = ("first", "unregistered@example.invalid")
        XCTAssertNil(sharing.device(for: rider.piAddress))
        current = ("second", rider.emails[0])
        XCTAssertNil(sharing.device(for: rider.piAddress))
        current = (nil, nil)
        XCTAssertNil(sharing.device(for: rider.piAddress))
    }

    func testOptInIsOffByDefaultAndSavedSeparatelyForEachAccount() {
        let sharing = WebSensorSharing(userID: "first", defaults: defaults)
        XCTAssertFalse(sharing.isEnabled)
        sharing.isEnabled = true
        XCTAssertTrue(WebSensorSharing(userID: "first", defaults: defaults).isEnabled)
        XCTAssertFalse(WebSensorSharing(userID: "second", defaults: defaults).isEnabled)
        XCTAssertFalse(WebSensorSharing(userID: nil, defaults: defaults).isEnabled)
        sharing.isEnabled = false
        XCTAssertFalse(WebSensorSharing(userID: "first", defaults: defaults).isEnabled)
    }

    func testLatestOnlyAfterTimeoutAndOneClearOnLoss() async throws {
        let fourthPoll = expectation(description: "No more clear messages while silent")
        let samples = try [1.0, 2.0].map { distance in
            try TelemetryFixture.feed(at: Date().timeIntervalSince(now), sender: sender(rider.piIPv4),
                                      bodies: ["uwb": ["distance_m": distance]])
        }
        var polls = 0
        let sharing = WebSensorSharing(userID: "first", defaults: defaults, realPi: true,
            account: { ("first", self.rider.emails[0]) }, feed: { device in
                XCTAssertEqual(device, self.rider.pi)
                polls += 1
                if polls == 4 { fourthPoll.fulfill() }
                return polls <= samples.count ? samples[polls - 1] : nil
            }, api: api)
        StubURLProtocol.respond = { request in
            XCTAssertEqual(request.url?.path, "/v1/session/sensors")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer signed-in")
            XCTAssertNil(request.value(forHTTPHeaderField: "Idempotency-Key"))
            let data = try XCTUnwrap(StubURLProtocol.body(request))
            let json = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
            let attempt = StubURLProtocol.requests.count
            if attempt <= 2 {
                XCTAssertEqual((json["uwb"] as? [String: Any])?["distance_m"] as? Double, Double(attempt))
                if attempt == 1 { throw URLError(.timedOut) }
            } else {
                XCTAssertEqual(Set(json.keys), ["device", "sent_at_ms"])
            }
            return (200, Data(#"{"accepted":true}"#.utf8))
        }
        sharing.update(active: true, address: rider.piAddress)
        await Task.yield()
        XCTAssertEqual(polls, 0)
        sharing.isEnabled = true
        await fulfillment(of: [fourthPoll], timeout: 8)
        sharing.stop()
        XCTAssertEqual(StubURLProtocol.requests.count, 3)
    }

    func testLeavingForegroundOptingOutOrSigningOutCancelsPendingUpload() async throws {
        let dispatched = expectation(description: "No sensor data may go out after cancellation")
        dispatched.isInverted = true
        dispatched.assertForOverFulfill = false
        StubURLProtocol.respond = { _ in dispatched.fulfill(); throw URLError(.cancelled) }
        for reason in ["inactive", "disabled", "signed out", "changed Pi"] {
            let waiting = expectation(description: "Token refresh began")
            let cancelled = expectation(description: "Refresh cancelled on " + reason)
            api.token = {
                waiting.fulfill()
                do { try await Task.sleep(for: .seconds(10)) }
                catch { cancelled.fulfill() }
                // A token refresh can complete even after its caller cancelled.
                return "late-token"
            }
            let feed = try TelemetryFixture.feed(at: Date().timeIntervalSince(now), sender: sender(rider.piIPv4))
            let sharing = WebSensorSharing(userID: "first", defaults: defaults, realPi: true,
                account: { ("first", self.rider.emails[0]) }, feed: { _ in feed }, api: api)
            sharing.isEnabled = true
            sharing.update(active: true, address: rider.piAddress)
            await fulfillment(of: [waiting], timeout: 2)
            if reason == "inactive" { sharing.update(active: false, address: rider.piAddress) }
            else if reason == "disabled" { sharing.isEnabled = false }
            else if reason == "changed Pi" { sharing.update(active: true, address: Rider.all[1].piAddress) }
            else { sharing.stop() }
            await fulfillment(of: [cancelled], timeout: 2)
        }
        await fulfillment(of: [dispatched], timeout: 0.25)
        XCTAssertTrue(StubURLProtocol.requests.isEmpty)
    }
}
