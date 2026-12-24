import XCTest
@testable import Argos

@MainActor
final class RideCommentaryTests: XCTestCase {
    private var spoken: [(line: String, voice: RideCommentaryVoice)] = []
    private var asked: [Double?] = []
    private var reply: RideCommentaryReply? = .init(line: "KHS, 앞쪽 40미터, 시속 14킬로미터.")

    private func commentator(_ defaults: UserDefaults) -> RideCommentator {
        RideCommentator(defaults: defaults, speak: { self.spoken.append(($0, $1)) }) { uwb in
            self.asked.append(uwb)
            return self.reply
        }
    }

    private func preferences() -> UserDefaults {
        let name = "RideCommentaryTests." + UUID().uuidString
        addTeardownBlock { UserDefaults().removePersistentDomain(forName: name) }
        return UserDefaults(suiteName: name)!
    }

    func testSpeaksOnlyWhileRecordingAndEnabled() async {
        let defaults = preferences()
        let voice = commentator(defaults)
        await voice.tick(recording: true, uwb: nil)
        defaults.set(true, forKey: RideCommentator.enabledKey)
        await voice.tick(recording: false, uwb: nil)
        XCTAssertTrue(asked.isEmpty)

        defaults.set("giant", forKey: RideCommentator.voiceKey)
        await voice.tick(recording: true, uwb: 12.5)
        XCTAssertEqual(asked, [12.5])
        XCTAssertEqual(spoken.map(\.line), ["KHS, 앞쪽 40미터, 시속 14킬로미터."])
        XCTAssertEqual(spoken.first?.voice, .giant)
    }

    func testSilentWithoutASentence() async {
        let defaults = preferences()
        defaults.set(true, forKey: RideCommentator.enabledKey)
        let voice = commentator(defaults)
        for missing in [nil, RideCommentaryReply(line: nil), RideCommentaryReply(line: "")] {
            reply = missing
            await voice.tick(recording: true, uwb: nil)
        }
        XCTAssertEqual(asked.count, 3)
        XCTAssertTrue(spoken.isEmpty)
    }

    func testNarrationStopsSpeechAndDropsCommentaryAlreadyInFlight() async {
        let defaults = preferences()
        defaults.set(true, forKey: RideCommentator.enabledKey)
        var pending: CheckedContinuation<RideCommentaryReply?, Never>?
        var stops = 0
        let voice = RideCommentator(defaults: defaults,
            speak: { self.spoken.append(($0, $1)) }, stopSpeaking: { stops += 1 }) { _ in
                await withCheckedContinuation { pending = $0 }
            }
        let task = Task { await voice.tick(recording: true, uwb: nil) }
        for _ in 0..<100 where pending == nil { await Task.yield() }
        XCTAssertNotNil(pending)
        voice.setNarrationActive(true)
        XCTAssertEqual(stops, 1)
        // A periodic API reply that predates the narration stays discarded even after playback ends.
        voice.setNarrationActive(false)
        pending?.resume(returning: reply)
        await task.value
        XCTAssertTrue(spoken.isEmpty)
        voice.setNarrationActive(true)
        await voice.tick(recording: true, uwb: nil)
        XCTAssertTrue(spoken.isEmpty)
        XCTAssertEqual(stops, 2)
    }

    func testRequestAndReplyMatchTheServerContract() throws {
        let body = try JSONSerialization.jsonObject(with: JSONEncoder().encode(RideCommentaryClient.Body(uwbM: 12.5)))
        XCTAssertEqual(body as? [String: Double], ["uwb_m": 12.5])
        XCTAssertEqual(String(data: try JSONEncoder().encode(RideCommentaryClient.Body(uwbM: nil)), encoding: .utf8), "{}")
        let json = #"{"line":"KHS, 앞쪽 40미터.","facts":{"gap_m":40,"where":"ahead","my_speed_kmh":null,"other_speed_kmh":14}}"#
        XCTAssertEqual(try JSONDecoder().decode(RideCommentaryReply.self, from: Data(json.utf8)).line, "KHS, 앞쪽 40미터.")
        XCTAssertNil(try JSONDecoder().decode(RideCommentaryReply.self, from: Data(#"{"line":null,"facts":null}"#.utf8)).line)
    }

    func testClientPostsToCommentaryAndIsSilentOnAnyFailure() async throws {
        let transport = StubURLProtocol.session()
        StubURLProtocol.requests = []
        defer { transport.invalidateAndCancel(); StubURLProtocol.respond = nil }
        var client = RideCommentaryClient(session: RideSessionClient(userID: nil, info: ["ArgosSessionAPIURL": "https://example.invalid"]))
        client.api.transport = transport
        client.api.token = { "identity" }

        StubURLProtocol.respond = { _ in (200, Data(#"{"line":"KHS, 앞쪽 40미터.","facts":null}"#.utf8)) }
        let spoken = await client.ask(uwb: 12.5)
        XCTAssertEqual(spoken, RideCommentaryReply(line: "KHS, 앞쪽 40미터."))
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.absoluteString, "https://example.invalid/v1/commentary")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")
        XCTAssertEqual(request.timeoutInterval, 8)
        let body = try XCTUnwrap(StubURLProtocol.body(request))
        XCTAssertEqual(try JSONSerialization.jsonObject(with: body) as? NSDictionary, ["uwb_m": 12.5])

        for (status, text) in [(500, ""), (401, ""), (200, "not json")] {
            StubURLProtocol.respond = { _ in (status, Data(text.utf8)) }
            let reply = await client.ask(uwb: nil)
            XCTAssertNil(reply, "\(status) \(text)")
        }
        StubURLProtocol.respond = { _ in throw URLError(.notConnectedToInternet) }
        let offline = await client.ask(uwb: nil)
        XCTAssertNil(offline)
        client.api.token = { throw MacAPIError.signIn }
        let signedOut = await client.ask(uwb: nil)
        XCTAssertNil(signedOut)
        client.api.baseURL = nil
        let unconfigured = await client.ask(uwb: nil)
        XCTAssertNil(unconfigured)
    }

    func testUWBDistanceNeedsAFreshReadingFromThePeer() {
        let now = Date(timeIntervalSince1970: 1_791_700_000)
        func state(device: String = "pi0805", peer: String, distance: Double, age: TimeInterval,
                   ageOnPi: Double = 0) -> PiFeedState {
            var state = PiFeedState()
            let sent = (now.timeIntervalSince1970 - age) * 1000
            state.accept(PiDatagram(kind: "uwb", device: device, riderId: 1, session: "s", seq: 1, sentAtMs: sent,
                                    body: ["peer_address": peer, "distance_m": distance,
                                           "received_at_ms": sent - 1000 * ageOnPi],
                                    receivedAt: now.addingTimeInterval(-age)))
            return state
        }
        XCTAssertEqual(RideCommentator.uwbDistance(state(peer: "AA02", distance: 12.5, age: 1), now: now), 12.5)
        XCTAssertNil(RideCommentator.uwbDistance(state(peer: "AA02", distance: 12.5, age: 9), now: now))
        XCTAssertNil(RideCommentator.uwbDistance(state(peer: "AA02", distance: 12.5, age: 1, ageOnPi: 4), now: now))
        XCTAssertNil(RideCommentator.uwbDistance(state(peer: "AA02", distance: 12.5, age: -1), now: now))
        XCTAssertNil(RideCommentator.uwbDistance(state(peer: "AA01", distance: 12.5, age: 1), now: now))
        // Rider 2's Pi ranges against rider 1's module.
        XCTAssertEqual(RideCommentator.uwbDistance(state(device: "pi2305", peer: "AA01", distance: 7, age: 1), now: now), 7)
        XCTAssertNil(RideCommentator.uwbDistance(state(device: "pi2305", peer: "AA02", distance: 7, age: 1), now: now))
        XCTAssertNil(RideCommentator.uwbDistance(nil, now: now))
    }
}
