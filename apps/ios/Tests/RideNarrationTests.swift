import CoreLocation
import XCTest
@testable import Argos

@MainActor
private final class NarrationPlayerFixture: RideNarrationPlaying {
    var onFinish: ((Bool) -> Void)?
    var played: [Data] = []
    var stops = 0
    var failure: Error?
    func play(_ data: Data) throws {
        if let failure { throw failure }
        played.append(data)
    }
    func stop() { stops += 1 }
}

@MainActor
private final class NarrationPhoneFixture: PhoneLocationSource {
    var authorization: CLAuthorizationStatus = .authorizedWhenInUse
    var onAuthorization: ((CLAuthorizationStatus) -> Void)?
    var onLocations: (([CLLocation]) -> Void)?
    var onFailure: (() -> Void)?
    func requestAccess() {}
    func start(background: Bool) {}
    func stop() {}
}

@MainActor
private final class NarrationSessionFixture: RideSessionService {
    let id = UUID().uuidString
    let startedAt = Date(timeIntervalSince1970: 1_700_000_000)
    var status = "recording"
    private var revision = 1
    func current() async throws -> ServerRideSession? { snapshot }
    func send(_ command: RideSessionCommand) async throws -> ServerRideSession {
        revision += 1
        status = command.action == "pause" ? "paused" : "finished"
        return snapshot
    }
    private var snapshot: ServerRideSession {
        // The two measured fixes at +0s and +2s both precede Pause.
        let start = Int64(startedAt.timeIntervalSince1970 * 1000)
        return ServerRideSession(id: id, device: "pi0805", revision: revision, startedAtMs: start,
            stoppedAtMs: status == "finished" ? start + 4000 : nil,
            pausedAtMs: status == "paused" ? start + 3000 : nil, status: status)
    }
}

@MainActor
final class RideNarrationTests: XCTestCase {
    private let id = UUID(uuidString: "1c61a842-6045-4e93-b190-23d11f9bc037")!
    private var wav: Data { Data("RIFF".utf8) + Data(repeating: 0, count: 4) + Data("WAVE".utf8) + Data(repeating: 0, count: 32) }

    private func body(speed: Double? = nil) throws -> RideNarrationBody {
        try RideNarrationBody(sessionID: id, distanceMeters: 1234.5, movingSeconds: 120,
                              currentSpeedKmh: speed, maximumSpeedKmh: 28)
    }

    private func reply(id: UUID? = nil) -> RideNarrationReply {
        RideNarrationReply(sessionID: id ?? self.id, line: "지금까지 1.2킬로미터를 달렸어!", audio: wav)
    }

    private func settle(_ condition: () -> Bool) async {
        for _ in 0..<100 where !condition() { await Task.yield() }
        XCTAssertTrue(condition())
    }

    func testSnapshotUsesCurrentPhoneRideAndOnlyFreshRecordingSpeed() async throws {
        let phone = NarrationPhoneFixture(), service = NarrationSessionFixture()
        var now = service.startedAt
        let tracker = PiRideTracker(phone: phone, now: { now }, sessionService: service)
        defer { tracker.shutDown() }
        XCTAssertThrowsError(try tracker.narrationSnapshot(at: now))
        tracker.refreshSession()
        await settle { !tracker.sessionBusy }
        func location(_ lat: Double) -> CLLocation {
            CLLocation(coordinate: .init(latitude: lat, longitude: 127), altitude: 0,
                       horizontalAccuracy: 3, verticalAccuracy: 3, course: 0, speed: 5, timestamp: now)
        }
        phone.onLocations?([location(37)])
        now += 2
        phone.onLocations?([location(37.00009)])
        let recording = try tracker.narrationSnapshot(at: now)
        XCTAssertEqual(recording.sessionID, UUID(uuidString: service.id))
        XCTAssertEqual(recording.distanceMeters, tracker.metrics.distanceMeters)
        XCTAssertGreaterThan(recording.distanceMeters, 0)
        XCTAssertEqual(recording.movingSeconds, 2)
        XCTAssertEqual(recording.maximumSpeedKmh, 18)
        XCTAssertEqual(recording.currentSpeedKmh, 18)
        XCTAssertNil(try tracker.narrationSnapshot(at: now.addingTimeInterval(11)).currentSpeedKmh)
        now += 1
        tracker.pause()
        await settle { !tracker.sessionBusy }
        let paused = try tracker.narrationSnapshot(at: now)
        XCTAssertNil(paused.currentSpeedKmh)
        XCTAssertEqual(paused.distanceMeters, recording.distanceMeters)
        XCTAssertEqual(paused.movingSeconds, recording.movingSeconds)
        now += 1
        tracker.finish()
        await settle { !tracker.sessionBusy }
        XCTAssertThrowsError(try tracker.narrationSnapshot(at: now))
    }

    func testJSONIsExactlyTheContractIncludingExplicitNullSpeed() throws {
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(body())) as? [String: Any])
        XCTAssertEqual(Set(json.keys), ["session_id", "distance_m", "moving_seconds", "current_speed_kmh", "max_speed_kmh"])
        XCTAssertEqual(UUID(uuidString: try XCTUnwrap(json["session_id"] as? String)), id)
        XCTAssertEqual(json["session_id"] as? String, id.uuidString.lowercased())
        XCTAssertEqual(json["distance_m"] as? Double, 1234.5)
        XCTAssertEqual(json["moving_seconds"] as? Double, 120)
        XCTAssertEqual(json["max_speed_kmh"] as? Double, 28)
        XCTAssertTrue(json["current_speed_kmh"] is NSNull)
    }

    func testMetricsRejectNonFiniteNegativeAndOutOfContractValues() throws {
        for invalid in [-1, .nan, .infinity, 10_000_001] {
            XCTAssertThrowsError(try RideNarrationBody(sessionID: id, distanceMeters: invalid, movingSeconds: 0, currentSpeedKmh: nil, maximumSpeedKmh: 0))
        }
        for invalid in [-1, .nan, .infinity, 604_801] {
            XCTAssertThrowsError(try RideNarrationBody(sessionID: id, distanceMeters: 0, movingSeconds: invalid, currentSpeedKmh: nil, maximumSpeedKmh: 0))
        }
        for invalid in [-1, .nan, .infinity, 162.1] {
            XCTAssertThrowsError(try body(speed: invalid))
            XCTAssertThrowsError(try RideNarrationBody(sessionID: id, distanceMeters: 0, movingSeconds: 0, currentSpeedKmh: nil, maximumSpeedKmh: invalid))
        }
    }

    func testAuthenticatedClientUsesNarrationPathAnd120SecondTimeout() async throws {
        let transport = StubURLProtocol.session()
        StubURLProtocol.requests = []
        defer { transport.invalidateAndCancel(); StubURLProtocol.respond = nil }
        var client = RideNarrationClient(session: RideSessionClient(userID: nil, info: ["ArgosSessionAPIURL": "https://example.invalid"]))
        client.api.transport = transport
        client.api.token = { "identity" }
        let json = try JSONSerialization.data(withJSONObject: ["session_id": id.uuidString, "line": reply().line, "audio_wav_base64": wav.base64EncodedString()])
        StubURLProtocol.respond = { _ in (200, json) }
        let result = try await client.narrate(body())
        XCTAssertEqual(result, reply())
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.path, "/v1/session/narration")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(request.timeoutInterval, 120)
        let posted = try JSONSerialization.jsonObject(with: XCTUnwrap(StubURLProtocol.body(request))) as? [String: Any]
        XCTAssertTrue(posted?["current_speed_kmh"] is NSNull)
        for (status, expected) in [(409, RideNarrationError.changedSession), (503, .unavailable), (401, .signIn)] {
            StubURLProtocol.respond = { _ in (status, Data(#"{"error":{"message":"server detail"}}"#.utf8)) }
            do { _ = try await client.narrate(body()); XCTFail("Expected \(status)") }
            catch { XCTAssertEqual(error as? RideNarrationError, expected) }
        }
    }

    func testReplyRejectsDifferentSessionAndInvalidWav() throws {
        XCTAssertThrowsError(try reply(id: UUID()).validate(for: id))
        let invalid = RideNarrationReply(sessionID: id, line: "요약", audio: Data("not audio".utf8))
        XCTAssertThrowsError(try invalid.validate(for: id))
        XCTAssertThrowsError(try RideNarrationReply(sessionID: id, line: "  ", audio: wav).validate(for: id))
        XCTAssertThrowsError(try RideNarrationReply(sessionID: id, line: "요약", audio: wav + Data(repeating: 0, count: 6_000_000)).validate(for: id))
    }

    func testDuplicateCommandDoesNotSendAgainAndCancellationDiscardsLateAudio() async throws {
        let player = NarrationPlayerFixture()
        // Use a player whose calls can be observed while the API deliberately ignores cancellation.
        let observed = RideNarrator(player: player)
        var activities: [Bool] = [], asked = 0
        var continuation: CheckedContinuation<RideNarrationReply, Error>?
        observed.onActivityChanged = { activities.append($0) }
        let ask: (RideNarrationBody) async throws -> RideNarrationReply = { _ in
            asked += 1
            return try await withCheckedThrowingContinuation { continuation = $0 }
        }
        observed.start(try body(), ask: ask, isCurrent: { true })
        await settle { continuation != nil }
        observed.start(try body(), ask: ask, isCurrent: { true })
        XCTAssertEqual(asked, 1)
        observed.cancel()
        continuation?.resume(returning: reply())
        for _ in 0..<10 { await Task.yield() }
        XCTAssertTrue(player.played.isEmpty)
        XCTAssertFalse(observed.busy)
        XCTAssertNil(observed.notice)
        XCTAssertEqual(activities, [true, false])
    }

    func testChangedRideOrVisibilityBeforeReplyNeverPlaysIt() async throws {
        let player = NarrationPlayerFixture()
        let observed = RideNarrator(player: player)
        var current = true
        var continuation: CheckedContinuation<RideNarrationReply, Error>?
        observed.start(try body(), ask: { _ in
            try await withCheckedThrowingContinuation { continuation = $0 }
        }, isCurrent: { current })
        await settle { continuation != nil }
        current = false
        continuation?.resume(returning: reply())
        await settle { !observed.busy }
        XCTAssertTrue(player.played.isEmpty)
        XCTAssertNil(observed.notice)
    }

    func testPlaybackHoldsExclusiveAudioUntilFinishAndOldCallbacksCannotEndANewRequest() async throws {
        let player = NarrationPlayerFixture()
        let narrator = RideNarrator(player: player)
        var activities: [Bool] = []
        narrator.onActivityChanged = { activities.append($0) }
        narrator.start(try body(), ask: { _ in self.reply() }, isCurrent: { true })
        await settle { player.played.count == 1 }
        XCTAssertTrue(narrator.busy)
        let previousFinish = player.onFinish
        narrator.cancel()
        narrator.start(try body(), ask: { _ in self.reply() }, isCurrent: { true })
        await settle { player.played.count == 2 }
        previousFinish?(true)
        XCTAssertTrue(narrator.busy)
        player.onFinish?(true)
        XCTAssertFalse(narrator.busy)
        XCTAssertEqual(narrator.notice, reply().line)
        XCTAssertEqual(activities, [true, false, true, false])
    }

    func testUnavailableServerShowsKoreanNoticeWithoutPlayingFallback() async throws {
        let player = NarrationPlayerFixture()
        let observed = RideNarrator(player: player)
        observed.start(try body(), ask: { _ in throw RideNarrationError.unavailable }, isCurrent: { true })
        await settle { !observed.busy }
        XCTAssertEqual(observed.notice, RideNarrationError.unavailable.localizedDescription)
        XCTAssertTrue(player.played.isEmpty)
    }
}
