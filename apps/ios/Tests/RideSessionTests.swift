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
    var lookup: ((String) async throws -> ServerRideSession?)?
    func session(id: String) async throws -> ServerRideSession? {
        if let lookup { return try await lookup(id) }
        return try await current()
    }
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

    private func movingFix(_ second: Int, speed: Double = 5) -> CLLocation {
        CLLocation(coordinate: .init(latitude: 37, longitude: 127 + Double(second) * 0.00005),
            altitude: 0, horizontalAccuracy: 3, verticalAccuracy: 3, course: 90, speed: speed,
            timestamp: Date(timeIntervalSince1970: 1_700_000_000 + Double(second)))
    }

    func testFreshUDPDoesNotAuthorizeTokenReplacementAndSameHostRefreshes() async throws {
        let transport = StubURLProtocol.session()
        StubURLProtocol.requests = []
        let tracker = PiRideTracker(phone: SessionPhone(), fetchPiState: { _ in
            PiState(sampleAgeS: 0, stale: false, fixValid: false, position: nil)
        })
        defer { tracker.shutDown(); transport.invalidateAndCancel(); StubURLProtocol.respond = nil }
        var saved = ["working"]
        func connect(_ token: String) async throws {
            try await tracker.connect(address: "https://example.invalid", token: token, transport: transport) {
                saved.append($0.token)
            }
        }
        StubURLProtocol.respond = { _ in (401, Data()) }
        do { try await connect(" \n "); XCTFail("Expected blank token rejection") }
        catch PiConnectionError.missingToken {}
        XCTAssertTrue(StubURLProtocol.requests.isEmpty)
        do { try await connect("typo"); XCTFail("Expected rejection") }
        catch PiConnectionError.unauthorized {}
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.url?.path, "/v1/team")
        XCTAssertEqual(request.httpMethod, "GET")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer typo")
        StubURLProtocol.respond = { _ in (200, Data("{}".utf8)) }
        do { try await connect("other"); XCTFail("Expected invalid reply") }
        catch is DecodingError {}
        XCTAssertEqual(saved, ["working"])
        XCTAssertEqual(tracker.piConfigurationRevision, 0)
        StubURLProtocol.respond = { _ in
            (200, Data(#"{"configured":true,"enabled":false,"members":[]}"#.utf8))
        }
        try await connect(" replacement ")
        try await connect("new")
        XCTAssertEqual(saved, ["working", "replacement", "new"])
        XCTAssertEqual(tracker.piConfigurationRevision, 2)
        XCTAssertTrue(tracker.connected)
        tracker.suspendMap()
        do { try await connect("late"); XCTFail("Expected cancellation") }
        catch is CancellationError {}
        XCTAssertEqual(saved.last, "new")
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

    func testWebStopWhileLockedRestoresOnlyTheRideThroughTheCutoffAfterALostReply() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        let origin = Date(timeIntervalSince1970: 1_700_000_000)
        var now = origin, requests = 0
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer {
            try? FileManager.default.removeItem(at: root)
            defaults.removePersistentDomain(forName: suite)
        }
        let routes = RideRouteStore(userID: "rider", directory: root)
        let totals = RideTotalsStore(userID: "rider", defaults: defaults)
        var prior = RideTotals()
        prior.add(distance: 900, movingTime: 120, maximumSpeed: 9)
        totals.save(prior)
        let queue = PhoneGPSUploader(file: nil, now: { now }) { _ in throw PhoneGPSUploadError.unavailable }
        let tracker = PiRideTracker(phone: phone, now: { now }, totalsStore: totals, routeStore: routes,
                                    sessionService: service, phoneGPS: queue)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        let session = try XCTUnwrap(tracker.serverSession)
        tracker.suspendMap()
        service.read = {
            requests += 1
            if requests == 1 { throw RideSessionError.unavailable }
            return ServerRideSession(id: session.id, device: session.device, revision: 1,
                startedAtMs: session.startedAtMs, stoppedAtMs: session.startedAtMs + 3_000,
                pausedAtMs: nil, status: "finished")
        }
        func fix(_ second: Int) async {
            now = origin.addingTimeInterval(Double(second))
            phone.onLocations?([movingFix(second, speed: second <= 3 ? 5 : 15)])
            for _ in 0..<10 { await Task.yield() }
        }
        for second in 1...3 { await fix(second) }
        let valid = tracker.allRides
        let acceptedDistance = tracker.metrics.distanceMeters
        XCTAssertGreaterThan(acceptedDistance, 0)
        for second in 4...15 { await fix(second) }
        XCTAssertEqual(requests, 2)
        XCTAssertEqual(tracker.state, .finished)
        XCTAssertFalse(phone.background)
        XCTAssertEqual(tracker.metrics.distanceMeters, acceptedDistance, accuracy: 0.001)
        XCTAssertEqual(tracker.metrics.movingSeconds, 2)
        XCTAssertEqual(tracker.metrics.maximumSpeedMetersPerSecond, 5)
        XCTAssertEqual(tracker.metrics.segments.map(\.count), [3])
        XCTAssertEqual(tracker.allRides.distanceMeters, valid.distanceMeters, accuracy: 0.001)
        XCTAssertEqual(tracker.allRides.movingSeconds, valid.movingSeconds)
        XCTAssertEqual(tracker.allRides.maximumSpeedMetersPerSecond, 9)
        XCTAssertEqual(totals.load(), tracker.allRides)
        XCTAssertTrue(try XCTUnwrap(routes.load()).finished)
        XCTAssertEqual(routes.load()?.segments.first?.count, 3)
        XCTAssertGreaterThanOrEqual(queue.pendingCount, 3, "A delayed valid GPS batch must survive a remote Stop")
        XCTAssertEqual(queue.active?.sessionID, session.id)
    }

    func testRelaunchCorrectsPreviousRideBeforeAdoptingNewRide() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer {
            try? FileManager.default.removeItem(at: directory)
            defaults.removePersistentDomain(forName: suite)
        }
        let routes = RideRouteStore(userID: "rider", directory: directory)
        let totals = RideTotalsStore(userID: "rider", defaults: defaults)
        var date = movingFix(0).timestamp
        let first = PiRideTracker(phone: phone, now: { date }, totalsStore: totals, routeStore: routes, sessionService: service)
        ready(first, phone: phone)
        first.start()
        await settle(first)
        let old = try XCTUnwrap(first.serverSession)
        date = movingFix(4).timestamp
        phone.onLocations?([movingFix(1), movingFix(2), movingFix(3, speed: 17), movingFix(4)])
        XCTAssertEqual(first.allRides.movingSeconds, 3)
        first.shutDown()
        let newID = UUID().uuidString.lowercased()
        service.snapshot = ServerRideSession(id: newID, device: old.device, revision: 0,
            startedAtMs: old.startedAtMs + 5_000, stoppedAtMs: nil, pausedAtMs: nil, status: "recording")
        var lookedUp: [String] = []
        service.lookup = { id in
            lookedUp.append(id)
            return ServerRideSession(id: old.id, device: old.device, revision: 1, startedAtMs: old.startedAtMs,
                stoppedAtMs: old.startedAtMs + 2_000, pausedAtMs: nil, status: "finished")
        }
        date = movingFix(6).timestamp
        let nextPhone = SessionPhone()
        let next = PiRideTracker(phone: nextPhone, now: { date }, totalsStore: totals, routeStore: routes,
                                 sessionService: service)
        defer { next.shutDown() }
        next.refreshSession()
        await settle(next)
        XCTAssertEqual(lookedUp, [old.id])
        XCTAssertEqual(next.state, .recording)
        XCTAssertEqual(next.serverSession?.id, newID)
        XCTAssertTrue(next.metrics.segments.isEmpty)
        XCTAssertEqual(next.allRides.movingSeconds, 1)
        XCTAssertEqual(totals.load().maximumSpeedMetersPerSecond, 5)
        nextPhone.onLocations?([movingFix(6), movingFix(7)])
        XCTAssertEqual(next.metrics.movingSeconds, 1)
        XCTAssertEqual(next.allRides.movingSeconds, 2)
    }

    func testRecordingChecksIgnoreWrongIDAndRevisionAndExcludeThePauseInstant() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        var date = movingFix(0).timestamp
        let tracker = PiRideTracker(phone: phone, now: { date }, sessionService: service)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        let ride = try XCTUnwrap(tracker.serverSession)
        var requests = 0
        service.lookup = { id in
            requests += 1
            return ServerRideSession(id: requests == 1 ? "different" : id, device: ride.device,
                revision: requests == 2 ? ride.revision : ride.revision + 1, startedAtMs: ride.startedAtMs,
                stoppedAtMs: nil, pausedAtMs: ride.startedAtMs + 10_000, status: "paused")
        }
        for second in [5, 10, 15] {
            date = movingFix(second).timestamp
            phone.onLocations?([movingFix(second - 1), movingFix(second)])
            for _ in 0..<20 { await Task.yield() }
            XCTAssertEqual(tracker.state, second < 15 ? .recording : .paused)
        }
        XCTAssertEqual(requests, 3)
        XCTAssertFalse(phone.background)
        XCTAssertEqual(tracker.metrics.segments.map(\.count), [3])
        XCTAssertEqual(tracker.allRides.movingSeconds, 5)
    }

    func testSlowRecordingCheckIsSingleFlightAndCannotUndoLocalPause() async throws {
        let service = SessionServiceFixture(), phone = SessionPhone()
        var date = movingFix(0).timestamp
        let tracker = PiRideTracker(phone: phone, now: { date }, sessionService: service)
        defer { tracker.shutDown() }
        ready(tracker, phone: phone)
        tracker.start()
        await settle(tracker)
        let ride = try XCTUnwrap(tracker.serverSession)
        var held: CheckedContinuation<ServerRideSession?, Never>?
        var requests = 0
        service.lookup = { _ in
            requests += 1
            guard requests == 1 else { return nil }
            return await withCheckedContinuation { held = $0 }
        }
        for second in [5, 10, 15] {
            date = movingFix(second).timestamp
            phone.onLocations?([movingFix(second)])
            for _ in 0..<20 { await Task.yield() }
        }
        XCTAssertEqual(requests, 1)
        XCTAssertFalse(tracker.sessionBusy)
        let request = try XCTUnwrap(held)
        tracker.pause()
        await settle(tracker)
        request.resume(returning: ServerRideSession(id: ride.id, device: ride.device, revision: 2,
            startedAtMs: ride.startedAtMs, stoppedAtMs: nil, pausedAtMs: nil, status: "recording"))
        for _ in 0..<20 { await Task.yield() }
        XCTAssertEqual(tracker.state, .paused)
        XCTAssertFalse(phone.background)
        XCTAssertEqual(tracker.serverSession?.revision, 1)
    }

    func testReconciliationKeepsValidSegmentsAfterAClockCorrection() throws {
        var metrics = RideMetrics()
        let previous = RideTotals()
        for second in [3600, 3601, 1, 2, 3, 4] {
            let fix = movingFix(second, speed: second > 60 ? 16 : (second == 3 ? 0 : 5))
            XCTAssertTrue(metrics.ingest(fix, now: fix.timestamp, account: previous))
        }
        XCTAssertEqual(metrics.segments.map(\.count), [2, 3])
        let all = try XCTUnwrap(metrics.reconcile(through: 1_700_000_003_000))
        XCTAssertEqual(metrics.segments.map(\.count), [2])
        XCTAssertEqual(metrics.segments.first?.first?.longitude, movingFix(1).coordinate.longitude)
        XCTAssertEqual(all.movingSeconds, 1)
        XCTAssertEqual(all.maximumSpeedMetersPerSecond, 5)
        XCTAssertNil(metrics.reconcile(through: 1_700_000_003_000))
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
