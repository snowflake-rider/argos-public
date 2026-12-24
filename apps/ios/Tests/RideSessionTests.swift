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
    var read: (() async throws -> ServerRideSession?)?
    func current() async throws -> ServerRideSession? {
        if let read { return try await read() }
        return snapshot
    }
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

    func testRestartBeforeFirstRecordedFixRetainsTheConfirmedRide() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = RideRouteStore(userID: "one", directory: directory)
        let service = SessionServiceFixture(), phone = SessionPhone()
        let now = Date(timeIntervalSince1970: 1_700_000_000)
        let first = PiRideTracker(phone: phone, now: { now }, routeStore: store, sessionService: service)
        ready(first, phone: phone)
        first.start()
        await settle(first)
        let id = try XCTUnwrap(first.serverSession?.id)
        first.shutDown()
        XCTAssertTrue(try XCTUnwrap(store.load()).segments.isEmpty)

        let nextPhone = SessionPhone()
        let next = PiRideTracker(phone: nextPhone, now: { now }, routeStore: store, sessionService: service)
        defer { next.shutDown() }
        service.read = { throw RideSessionError.unavailable }
        next.refreshSession()
        await settle(next)
        XCTAssertEqual(next.state, .paused)
        next.suspendMap()
        XCTAssertEqual(store.load()?.sessionID, id)
        service.read = nil
        next.refreshSession()
        await settle(next)
        XCTAssertEqual(next.state, .recording)
        XCTAssertEqual(next.serverSession?.id, id)
        XCTAssertEqual(service.commands.map(\.action), ["start"])
    }

    func testFirstServerRideFixIsSavedBeforeTheFiveSecondCheckpoint() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = RideRouteStore(userID: "one", directory: directory)
        let service = SessionServiceFixture(), phone = SessionPhone()
        var now = Date(timeIntervalSince1970: 1_700_000_000)
        let tracker = PiRideTracker(phone: phone, now: { now }, routeStore: store, sessionService: service)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        now += 1
        phone.onLocations?([CLLocation(coordinate: .init(latitude: 37, longitude: 127), altitude: 0,
                                       horizontalAccuracy: 3, verticalAccuracy: 3, timestamp: now)])
        XCTAssertEqual(tracker.metrics.segments.first?.count, 1)
        XCTAssertEqual(store.load()?.segments.first?.count, 1)
    }

    func testAStartOrResumeBlockedByAStaleFixShowsTheReason() async {
        let service = SessionServiceFixture(), phone = SessionPhone()
        var now = Date(timeIntervalSince1970: 1_700_000_000)
        let tracker = PiRideTracker(phone: phone, now: { now }, sessionService: service)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        tracker.pause()
        await settle(tracker)
        now += 15
        tracker.start()
        XCTAssertTrue(tracker.status(at: now)?.contains("fresh") == true)
        tracker.finish()
        await settle(tracker)
        tracker.start()
        XCTAssertTrue(tracker.status(at: now)?.contains("fresh") == true)
        XCTAssertEqual(service.commands.map(\.action), ["start", "pause", "finish"])
    }

    func testRemotePauseAndResumeBetweenPollsStartsANewSegment() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        var now = Date(timeIntervalSince1970: 1_700_000_000)
        let tracker = PiRideTracker(phone: phone, now: { now }, sessionService: service)
        defer { tracker.shutDown() }
        func fix(_ longitude: Double) {
            now += 1
            phone.onLocations?([CLLocation(coordinate: .init(latitude: 37, longitude: longitude),
                                           altitude: 0, horizontalAccuracy: 3, verticalAccuracy: 3,
                                           course: 90, speed: 5, timestamp: now)])
        }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        fix(127)
        tracker.refreshSession()
        await settle(tracker)
        fix(127.00005)
        let beforePause = tracker.metrics.distanceMeters
        XCTAssertGreaterThan(beforePause, 0, "An unchanged revision must preserve continuity")
        _ = try await service.send(.init(action: "pause"))
        _ = try await service.send(.init(action: "resume"))
        tracker.refreshSession()
        await settle(tracker)
        fix(127.00025)
        XCTAssertEqual(tracker.metrics.segments.map(\.count), [2, 1])
        XCTAssertEqual(tracker.metrics.distanceMeters, beforePause)
    }

    func testClockCorrectionKeepsTheRideAndUploadsANewSegment() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        let start = Date(timeIntervalSince1970: 1_700_000_000)
        var now = start
        var uploads: [PhoneGPSBatch] = []
        let queue = PhoneGPSUploader(file: nil, now: { now }) { uploads.append($0) }
        let tracker = PiRideTracker(phone: phone, now: { now }, sessionService: service, phoneGPS: queue)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        let ride = try XCTUnwrap(tracker.serverSession?.id)

        // The corrected clock is still after Start, but before the previous upload.
        for offset in [3_600.0, 2.0] {
            now = start.addingTimeInterval(offset)
            phone.onLocations?([CLLocation(coordinate: .init(latitude: 37, longitude: 127),
                                           altitude: 0, horizontalAccuracy: 3, verticalAccuracy: 3,
                                           course: 90, speed: 5, timestamp: now)])
            for _ in 0..<100 where queue.pendingCount > 0 { await Task.yield() }
        }
        XCTAssertEqual(uploads.map(\.sessionID), [ride, ride])
        XCTAssertEqual(uploads.flatMap(\.points).map(\.timeMs), [1_700_003_600_000, 1_700_000_002_000])
        XCTAssertEqual(tracker.metrics.segments.map(\.count), [1, 1])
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

    func testLateConflictRefreshAfterShutdownCannotRestartRecording() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        let tracker = PiRideTracker(phone: phone, now: { Date(timeIntervalSince1970: 1_700_000_000) },
                                    sessionService: service)
        defer { tracker.shutDown() }
        service.failure = RideSessionError.conflict
        var held: CheckedContinuation<ServerRideSession?, Never>?
        service.read = { await withCheckedContinuation { held = $0 } }
        ready(tracker, phone: phone)
        tracker.start()
        for _ in 0..<100 where held == nil { await Task.yield() }
        let request = try XCTUnwrap(held)
        tracker.shutDown()
        request.resume(returning: ServerRideSession(id: UUID().uuidString, device: "pi0805", revision: 0,
            startedAtMs: 1_700_000_000_000, stoppedAtMs: nil, pausedAtMs: nil, status: "recording"))
        await settle(tracker)
        XCTAssertNil(tracker.serverSession)
        XCTAssertEqual(tracker.state, .ready)
        XCTAssertFalse(phone.background)
    }

    func testLateGPSReceiptAfterSignOutCannotOverwriteNextLoginQueue() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        var held: CheckedContinuation<Void, Never>?
        let old = PhoneGPSUploader(file: file) { _ in await withCheckedContinuation { held = $0 } }
        let tracker = PiRideTracker(phone: SessionPhone(), phoneGPS: old)
        old.add(CLLocation(latitude: 37, longitude: 127), sessionID: "ride")
        for _ in 0..<100 where held == nil { await Task.yield() }
        let request = try XCTUnwrap(held)
        tracker.shutDown()
        let next = PhoneGPSUploader(file: file) { _ in throw PhoneGPSUploadError.unavailable }
        next.add(CLLocation(latitude: 37.1, longitude: 127), sessionID: "ride")
        XCTAssertEqual(next.pendingCount, 2)
        request.resume()
        for _ in 0..<20 { await Task.yield() }
        let restored = PhoneGPSUploader(file: file) { _ in }
        XCTAssertEqual(restored.pendingCount, 2)
        XCTAssertEqual(restored.waiting.last?.point.latitude, 37.1)
    }

    func testRestoredUploadDoesNotDependOnCurrentSessionLookup() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        let backlog = PhoneGPSUploader.Pending(sessionID: "finished",
            point: PhoneGPSPoint(CLLocation(latitude: 37, longitude: 127)))
        try JSONEncoder().encode([backlog]).write(to: file)
        var uploads: [String] = []
        let queue = PhoneGPSUploader(file: file) { uploads.append($0.sessionID) }
        let service = SessionServiceFixture()
        service.read = { throw RideSessionError.unavailable }
        let tracker = PiRideTracker(phone: SessionPhone(), sessionService: service, phoneGPS: queue)
        defer { tracker.shutDown() }
        tracker.refreshSession()
        await settle(tracker)
        for _ in 0..<100 where queue.pendingCount > 0 { await Task.yield() }
        XCTAssertNotNil(tracker.sessionNotice)
        XCTAssertEqual(uploads, ["finished"])
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testResumeAfterOfflineRelaunchChecksTheSameRideBeforeSendingAnyCommand() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = RideRouteStore(userID: "one", directory: directory)
        let savedID = UUID().uuidString.lowercased()
        let now = Date(timeIntervalSince1970: 1_700_000_000)
        var metrics = RideMetrics()
        let fix = CLLocation(coordinate: .init(latitude: 37, longitude: 127), altitude: 0,
                             horizontalAccuracy: 3, verticalAccuracy: 3, timestamp: now)
        XCTAssertTrue(metrics.ingest(fix, now: now))
        for (status, id) in [("paused", savedID), ("recording", savedID), ("missing", savedID),
                             ("finished", savedID), ("paused", UUID().uuidString.lowercased())] {
            try store.save(RecordedRide(metrics: metrics, finished: false, sessionID: savedID))
            let phone = SessionPhone(), service = SessionServiceFixture()
            let tracker = PiRideTracker(phone: phone, now: { now }, routeStore: store, sessionService: service)
            defer { tracker.shutDown() }
            service.read = { throw RideSessionError.unavailable }
            tracker.refreshSession()
            await settle(tracker)
            XCTAssertEqual(tracker.state, .paused)
            XCTAssertNil(tracker.serverSession)
            service.read = nil
            service.snapshot = status == "missing" ? nil : ServerRideSession(id: id, device: "pi0805", revision: 4,
                startedAtMs: 1_699_999_900_000, stoppedAtMs: status == "finished" ? 1_700_000_000_000 : nil,
                pausedAtMs: status == "paused" ? 1_699_999_990_000 : nil, status: status)
            ready(tracker, phone: phone)
            tracker.start()
            await settle(tracker)
            if status == "paused", id == savedID {
                XCTAssertEqual(service.commands.map(\.action), ["resume"])
                XCTAssertEqual(service.commands.first?.sessionID, savedID)
                XCTAssertEqual(service.commands.first?.revision, 4)
                XCTAssertEqual(tracker.state, .recording)
            } else if status == "missing" {
                XCTAssertTrue(service.commands.isEmpty)
                XCTAssertEqual(tracker.state, .ready, "Start a different ride only with an explicit Start")
                XCTAssertNotNil(tracker.sessionNotice)
                XCTAssertEqual(tracker.metrics.segments.count, 1)
            } else {
                XCTAssertTrue(service.commands.isEmpty, "Resume must not create or change another ride")
                XCTAssertEqual(tracker.serverSession?.status, status)
            }
        }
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
