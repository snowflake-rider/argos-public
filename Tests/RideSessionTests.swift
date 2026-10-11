import CoreLocation
import XCTest
@testable import Argos

@MainActor
private final class SessionPhone: PhoneLocationSource {
    var authorization: CLAuthorizationStatus = .authorizedWhenInUse
    var onAuthorization: ((CLAuthorizationStatus) -> Void)?
    var onLocations: (([CLLocation]) -> Void)?
    var onFailure: (() -> Void)?
    var background = false
    func requestAccess() {}
    func start(background: Bool) { self.background = background }
    func stop() { background = false }
}

@MainActor
private final class SessionServiceFixture: RideSessionService {
    var commands: [RideSessionCommand] = []
    var snapshot: ServerRideSession?
    var failure: Error?
    func current() async throws -> ServerRideSession? { snapshot }
    func send(_ command: RideSessionCommand) async throws -> ServerRideSession {
        commands.append(command)
        if let failure { throw failure }
        let status = ["start":"recording", "pause":"paused", "resume":"recording", "finish":"finished"][command.action]!
        snapshot = ServerRideSession(id: snapshot?.id ?? UUID().uuidString.lowercased(), device: "pi0805",
            revision: (snapshot?.revision ?? -1) + 1, startedAtMs: 1_700_000_000_000,
            stoppedAtMs: status == "finished" ? 1_700_000_100_000 : nil,
            pausedAtMs: status == "paused" ? 1_700_000_050_000 : nil, status: status)
        return snapshot!
    }
}

@MainActor
final class RideSessionTests: XCTestCase {
    private func ready(_ tracker: PiRideTracker, phone: SessionPhone) {
        tracker.requestPhoneAccess()
        phone.onLocations?([CLLocation(coordinate: .init(latitude: 37, longitude: 127),
            altitude: 0, horizontalAccuracy: 3, verticalAccuracy: 3, course: 0, speed: 0,
            timestamp: Date(timeIntervalSince1970: 1_700_000_000))])
    }

    private func settle(_ tracker: PiRideTracker) async {
        for _ in 0..<100 where tracker.sessionBusy { await Task.yield() }
        XCTAssertFalse(tracker.sessionBusy)
    }

    func testButtonsCommitThenApplyPauseResumeAndFinish() async {
        let phone = SessionPhone(), service = SessionServiceFixture()
        let tracker = PiRideTracker(phone: phone, now: { Date(timeIntervalSince1970: 1_700_000_000) }, sessionService: service)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        XCTAssertEqual(tracker.state, .ready)
        tracker.start() // A double tap must issue only one Start.
        await settle(tracker)
        XCTAssertEqual(tracker.state, .recording)
        XCTAssertTrue(phone.background)
        XCTAssertEqual(service.commands.count, 1)
        XCTAssertNil(service.commands[0].sessionID)
        XCTAssertNotEqual(service.commands[0].requestID, tracker.serverSession?.id)
        let id = tracker.serverSession?.id
        tracker.pause(); await settle(tracker)
        XCTAssertEqual(tracker.state, .paused)
        XCTAssertFalse(phone.background)
        tracker.start(); await settle(tracker)
        XCTAssertEqual(tracker.state, .recording)
        tracker.finish(); await settle(tracker)
        XCTAssertEqual(tracker.state, .finished)
        XCTAssertEqual(tracker.serverSession?.id, id)
        XCTAssertEqual(service.commands.map(\.action), ["start", "pause", "resume", "finish"])
    }

    func testLostStartReplyKeepsRetryIDAcrossRelaunchAndAccountIsolation() async {
        let suite = "argos.session.tests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = RideSessionStore(userID: "one", defaults: defaults)
        let service = SessionServiceFixture()
        service.failure = RideSessionError.unavailable
        let phone = SessionPhone()
        let tracker = PiRideTracker(phone: phone, now: { Date(timeIntervalSince1970: 1_700_000_000) },
                                    sessionService: service, sessionStore: store)
        ready(tracker, phone: phone); tracker.start(); await settle(tracker)
        XCTAssertEqual(tracker.state, .ready)
        XCTAssertNotNil(tracker.sessionNotice)
        let key = store.pendingStartID
        XCTAssertNotNil(key)
        tracker.shutDown()
        XCTAssertNil(RideSessionStore(userID: "two", defaults: defaults).pendingStartID)
        service.failure = nil
        let nextPhone = SessionPhone()
        let restored = PiRideTracker(phone: nextPhone, now: { Date(timeIntervalSince1970: 1_700_000_000) },
                                     sessionService: service, sessionStore: store)
        defer { restored.shutDown() }
        ready(restored, phone: nextPhone); restored.start(); await settle(restored)
        XCTAssertEqual(service.commands.last?.requestID, key)
        XCTAssertNil(store.pendingStartID)
    }

    func testServerStateRestoresAndPauseFailureNeverClaimsSuccess() async {
        let service = SessionServiceFixture(), phone = SessionPhone()
        service.snapshot = ServerRideSession(id: UUID().uuidString, device: "pi0805", revision: 3,
            startedAtMs: 1_700_000_000_000, stoppedAtMs: nil, pausedAtMs: nil, status: "recording")
        let tracker = PiRideTracker(phone: phone, sessionService: service)
        defer { tracker.shutDown() }
        tracker.refreshSession(); await settle(tracker)
        XCTAssertEqual(tracker.state, .recording)
        XCTAssertTrue(phone.background)
        service.failure = RideSessionError.unavailable
        tracker.pause(); await settle(tracker)
        XCTAssertEqual(tracker.state, .recording)
        XCTAssertNotNil(tracker.sessionNotice)
    }

    func testCommandJSONUsesOnlySessionAndRevisionOrStartRetryKey() throws {
        let command = RideSessionCommand(action: "pause", sessionID: "session", revision: 2)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(command)) as? [String: Any])
        XCTAssertEqual(Set(json.keys), ["action", "session_id", "revision"])
        let start = RideSessionCommand(action: "start", requestID: "retry")
        let startJSON = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(start)) as? [String: Any])
        XCTAssertEqual(Set(startJSON.keys), ["action", "request_id"])
    }
}
