import XCTest
@testable import Argos

/// A Pi that accepts the replacement token only. Covers both the sharing
/// lease and the team snapshot without reading or modifying Keychain.
private final class TeamProtocol: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let authorized = request.value(forHTTPHeaderField: "Authorization") == "Bearer replacement"
        let response = HTTPURLResponse(url: request.url!, statusCode: authorized ? 200 : 401,
                                       httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(#"{"enabled":true,"configured":true,"members":[]}"#.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

final class TeamTests: XCTestCase {
    func testOnlyFreshValidTeamCoordinatesAppear() {
        let received = Date()
        let live = TeamMember(id: "rider2", name: "Rider 2", status: "live",
                              position: .init(lat: 37.5, lon: 127), sampleAgeS: 1)
        XCTAssertNotNil(live.coordinate(receivedAt: received, now: received))
        XCTAssertNil(live.coordinate(receivedAt: received, now: received.addingTimeInterval(2.1)))
        for status in ["not_sharing", "unavailable", "waiting_for_gps"] {
            let hidden = TeamMember(id: "rider2", name: "Rider 2", status: status,
                                    position: live.position, sampleAgeS: 0)
            XCTAssertNil(hidden.coordinate(receivedAt: received, now: received))
        }
        for (lat, age) in [(91.0, 0.0), (Double.nan, 0), (37, -1), (37, Double.infinity)] {
            let invalid = TeamMember(id: "rider2", name: "Rider 2", status: "live",
                                     position: .init(lat: lat, lon: 127), sampleAgeS: age)
            XCTAssertNil(invalid.coordinate(receivedAt: received, now: received))
        }
    }

    @MainActor
    func testFutureReceiptDoesNotKeepThePiOrPhoneVisibleAfterClockCorrection() throws {
        let now = TelemetryFixture.now
        let later = now.addingTimeInterval(30)
        let feed = try TelemetryFixture.feed(device: "pi2305", at: 30, bodies: ["lora": [
            "fix_valid": true, "latitude": 37.6, "longitude": 127.0, "fix_at_ms": TelemetryFixture.sent + 29000]])
        XCTAssertNil(feed.teamUWB(at: now))
        XCTAssertNil(feed.teamLoRa(at: now))
        // A new GPS packet must not revive UWB or LoRa from before the clock change.
        var next = feed
        let gps = PiDatagram(kind: "gps", device: "pi2305", riderId: 2, session: feed.session, seq: 5,
                             sentAtMs: TelemetryFixture.sent + 31_000, body: [:], receivedAt: now)
        XCTAssertTrue(next.accept(gps))
        XCTAssertNil(next.teamUWB(at: now))
        XCTAssertNil(next.teamLoRa(at: now))

        let range = TeamUWBRange(status: "live", distanceM: 3, sampleAgeS: 1)
        let pi = TeamMember(id: "rider2", name: "Pi", status: "live",
                            position: .init(lat: 37, lon: 127), sampleAgeS: 1, uwb: range)
        XCTAssertNil(pi.coordinate(receivedAt: later, now: now))
        XCTAssertNil(range.distance(receivedAt: later, now: now))
        let mac = TeamMember(id: pi.id, name: "Mac", status: "live",
                             position: .init(lat: 38, lon: 127), sampleAgeS: 1)
        let merged = TeamModel.merge(pi: [pi], piAt: later, central: [mac], centralAt: now, now: now)
        XCTAssertEqual(merged.first?.coordinate(receivedAt: now, now: now)?.latitude, 38)
        XCTAssertNil(merged.first?.uwb)
        XCTAssertTrue(TeamModel.merge(pi: [], piAt: now, central: [mac], centralAt: later, now: now).isEmpty)
    }

    @MainActor
    func testMacPositionFillsInOnlyWherePiHasNone() {
        let now = Date()
        let uwb = TeamUWBRange(status: "live", distanceM: 4, sampleAgeS: 0)
        let waiting = TeamMember(id: "rider2", name: "Rider 2", status: "waiting_for_gps",
                                 position: nil, sampleAgeS: nil, uwb: uwb)
        let mac = TeamMember(id: "rider2", name: "KHS", status: "live",
                             position: .init(lat: 37.6, lon: 127), sampleAgeS: 6, positionLimit: 15)
        func merged(_ pi: [TeamMember], centralAgo: Double = 2) -> [TeamMember] {
            TeamModel.merge(pi: pi, piAt: now, central: [mac], centralAt: now.addingTimeInterval(-centralAgo), now: now)
        }
        let filled = merged([waiting])[0]
        XCTAssertEqual(filled.name, "Rider 2")
        XCTAssertEqual(filled.coordinate(receivedAt: now, now: now)?.latitude, 37.6)
        XCTAssertEqual(filled.sampleAgeS, 8)
        XCTAssertEqual(filled.uwb?.distanceM, 4)
        XCTAssertNil(filled.coordinate(receivedAt: now, now: now.addingTimeInterval(8)))
        let live = TeamMember(id: "rider2", name: "Rider 2", status: "live",
                              position: .init(lat: 37.5, lon: 127), sampleAgeS: 1)
        XCTAssertEqual(merged([live])[0].position?.lat, 37.5)
        XCTAssertEqual(merged([])[0].name, "KHS")
        XCTAssertNil(merged([waiting], centralAgo: 10)[0].position)
        XCTAssertTrue(merged([], centralAgo: 10).isEmpty)
    }

    @MainActor
    func testLoRaPositionFillsInLastAndStandsAloneWithoutInternet() throws {
        let now = TelemetryFixture.now
        let sent = TelemetryFixture.sent
        // Rider 2's Pi heard rider 1 over LoRa one second ago.
        let heard = try TelemetryFixture.feed(device: "pi2305", bodies: ["lora": [
            "connected": true, "received_at_ms": sent - 600, "fix_valid": true,
            "latitude": 37.61, "longitude": 127.01, "fix_at_ms": sent - 1000]])
        let lora = try XCTUnwrap(heard.teamLoRa(at: now))
        XCTAssertEqual(lora.name, "Rider 1")
        XCTAssertEqual(lora.coordinate(receivedAt: now, now: now)?.latitude, 37.61)
        XCTAssertNil(lora.coordinate(receivedAt: now, now: now.addingTimeInterval(15)))
        // No peer fix, a silent peer and rider 1's own send-only body give no position.
        XCTAssertNil(try TelemetryFixture.feed(device: "pi2305").teamLoRa(at: now))
        XCTAssertNil(try TelemetryFixture.feed(bodies: ["lora": [
            "connected": false, "received_at_ms": NSNull(), "transmitted_at_ms": sent - 1000]]).teamLoRa(at: now))

        let waiting = TeamMember(id: "peer", name: "KHS", status: "waiting_for_gps", position: nil, sampleAgeS: nil)
        let live = TeamMember(id: "peer", name: "KHS", status: "live", position: .init(lat: 37.5, lon: 127), sampleAgeS: 1)
        XCTAssertEqual(TeamModel.withLoRa([], lora: lora, now: now).map(\.name), ["Rider 1"])
        let filled = TeamModel.withLoRa([waiting], lora: lora, now: now)[0]
        XCTAssertEqual(filled.name, "KHS")
        XCTAssertEqual(filled.coordinate(receivedAt: now, now: now)?.latitude, 37.61)
        XCTAssertEqual(TeamModel.withLoRa([live], lora: lora, now: now)[0].position?.lat, 37.5)
        XCTAssertTrue(TeamModel.withLoRa([], lora: nil, now: now).isEmpty)
    }

    @MainActor
    func testSuspensionClearsMembersAndSameHostTokenChangeRestartsSharing() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [TeamProtocol.self]
        let transport = URLSession(configuration: configuration)
        func client(_ token: String) -> PiClient {
            PiClient(configuration: .init(address: "https://example.invalid", token: token), transport: transport)
        }
        let model = TeamModel()
        addTeardownBlock {
            let release = await model.suspend()
            await release?.value
            transport.finishTasksAndInvalidate()
        }
        model.activate(client: client("old"))
        for _ in 0..<100 where !model.message.contains("denied") { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(model.message.contains("denied"))
        XCTAssertFalse(model.connected)
        model.changedPi(client: client("replacement"))
        for _ in 0..<100 where !model.connected { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(model.connected)
        XCTAssertTrue(model.configured)
        XCTAssertEqual(model.message, "Sharing on")
        await model.suspend()?.value
        XCTAssertFalse(model.connected)
        XCTAssertTrue(model.members.isEmpty)
        model.activate(client: client("replacement"))
        XCTAssertFalse(model.connected)
        XCTAssertTrue(model.members.isEmpty)
    }
}

final class TeamUWBTests: XCTestCase {
    func testUWBExpiresIndependentlyOfGPSAndPreservesMeasuredZero() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let member = try decoder.decode(TeamMember.self, from: Data("""
        {"id":"rider2","name":"Rider 2","status":"waiting_for_gps","position":null,"sample_age_s":null,
         "uwb":{"status":"live","distance_m":0,"sample_age_s":2}}
        """.utf8))
        let received = Date()
        XCTAssertNil(member.coordinate(receivedAt: received, now: received))
        XCTAssertEqual(member.uwb?.distance(receivedAt: received, now: received), 0)
        XCTAssertNil(member.uwb?.distance(receivedAt: received, now: received.addingTimeInterval(6.1)))
        XCTAssertEqual(member.distanceText(receivedAt: received, now: received.addingTimeInterval(7)), "No recent UWB data")
        for reading in [TeamUWBRange(status: "stale", distanceM: 4, sampleAgeS: 0),
                        TeamUWBRange(status: "live", distanceM: -1, sampleAgeS: 0),
                        TeamUWBRange(status: "live", distanceM: .infinity, sampleAgeS: 0),
                        TeamUWBRange(status: "live", distanceM: 1, sampleAgeS: -1)] {
            XCTAssertNil(reading.distance(receivedAt: received, now: received))
        }
    }
}
