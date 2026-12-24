import CoreLocation
import XCTest
@testable import Argos

@MainActor
final class PhoneGPSUploadTests: XCTestCase {
    private var clock = Date(timeIntervalSince1970: 1_791_700_000)
    private var sent: [(session: String, count: Int)] = []
    private var failure: PhoneGPSUploadError?

    private func location(_ offset: Double, speed: Double = 5, course: Double = 90, altitude: Double = 20) -> CLLocation {
        CLLocation(coordinate: CLLocationCoordinate2D(latitude: 37.5, longitude: 126.9), altitude: altitude,
                   horizontalAccuracy: 5, verticalAccuracy: 4, course: course, speed: speed,
                   timestamp: clock.addingTimeInterval(offset))
    }

    private func uploader(file: URL? = nil) -> PhoneGPSUploader {
        PhoneGPSUploader(file: file, now: { self.clock }) { batch in
            if let failure = self.failure { throw failure }
            self.sent.append((batch.sessionID, batch.points.count))
        }
    }

    private func settle() async {
        for _ in 0..<20 { await Task.yield() }
    }

    func testPointMatchesServerContractAndOmitsUnknownValues() throws {
        let known = try JSONSerialization.jsonObject(with: JSONEncoder().encode(PhoneGPSPoint(location(0.25)))) as? [String: Double]
        XCTAssertEqual(known, ["t_ms": 1_791_700_000_250, "lat": 37.5, "lon": 126.9, "accuracy_m": 5,
                               "altitude_m": 20, "speed_mps": 5, "course_deg": 90])
        let unknown = try JSONSerialization.jsonObject(
            with: JSONEncoder().encode(PhoneGPSPoint(location(0, speed: -1, course: -1)))) as? [String: Double]
        XCTAssertNil(unknown?["speed_mps"])
        XCTAssertNil(unknown?["course_deg"])
        let outOfRange = PhoneGPSPoint(location(0, speed: 101, course: 361, altitude: -1001))
        XCTAssertNil(outOfRange.speedMps)
        XCTAssertNil(outOfRange.courseDeg)
        XCTAssertNil(outOfRange.altitudeM)
        XCTAssertEqual(PhoneGPSPoint(location(0, speed: 100, altitude: 20_000)).altitudeM, 20_000)
    }

    func testAnExpiredPointDoesNotDiscardTheRestOfTheBatch() async throws {
        let week: Double = 7 * 86_400
        let cutoff = PhoneGPSPoint(location(-week)).timeMs
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let backlog = (-1..<199).map {
            PhoneGPSUploader.Pending(sessionID: "a", point: PhoneGPSPoint(location(-week + Double($0))))
        }
        try JSONEncoder().encode(backlog).write(to: file)
        var accepted: [Int64] = [], attempts: [Int] = []
        let queue = PhoneGPSUploader(file: file, now: { self.clock }) { batch in
            let points = batch.points
            attempts.append(points.count)
            if points.contains(where: { $0.timeMs < cutoff }) { throw PhoneGPSUploadError.rejected }
            accepted += points.map(\.timeMs)
        }
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(attempts, [1, 199])
        XCTAssertEqual(accepted, backlog.dropFirst().map(\.point.timeMs))
        XCTAssertEqual(uploader(file: file).pendingCount, 0)
    }

    func testOutsideARideSharesTheNewestPositionEveryThreeSecondsWithoutQueueing() async {
        var shared: [Int64] = []
        let queue = PhoneGPSUploader(file: nil, now: { self.clock }, share: { shared.append($0.timeMs) }) { _ in }
        queue.share(location(0))
        await settle()
        clock += 2
        queue.share(location(0))
        clock += 1
        queue.share(location(0))
        await settle()
        XCTAssertEqual(shared, [1_791_700_000_000, 1_791_700_003_000])
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testClockCorrectionResetsOutsideRideShareInterval() async {
        var shared: [Int64] = []
        let queue = PhoneGPSUploader(file: nil, now: { self.clock }, share: { shared.append($0.timeMs) }) { _ in }
        queue.share(location(0))
        await settle()
        clock -= 600
        queue.share(location(0))
        await settle()
        clock += 1
        queue.share(location(0))
        await settle()
        XCTAssertEqual(shared, [1_791_700_000_000, 1_791_699_400_000])
    }

    func testUploadsEachSecondAndKeepsSessionsApart() async {
        let queue = uploader()
        queue.add(location(0), sessionID: "a")
        await settle()
        XCTAssertEqual(sent.map(\.count), [1])
        queue.add(location(1), sessionID: "a")
        queue.add(location(2), sessionID: "b")
        await settle()
        XCTAssertEqual(sent.count, 1, "at most one upload a second")
        clock.addTimeInterval(1)
        queue.flush()
        await settle()
        XCTAssertEqual(sent.map(\.session), ["a", "a", "b"])
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testTemporaryFailureAtFinishRecoversWithoutAnotherLocationOrRelaunch() async {
        let retried = expectation(description: "A failed final batch is retried")
        var attempts: [PhoneGPSBatch] = []
        let queue = PhoneGPSUploader(file: nil, now: { self.clock }) { batch in
            attempts.append(batch)
            if attempts.count == 1 { throw PhoneGPSUploadError.unavailable }
            retried.fulfill()
        }
        queue.add(location(0), sessionID: "ride")
        await fulfillment(of: [retried], timeout: 4)
        await settle()
        XCTAssertEqual(attempts.count, 2)
        XCTAssertEqual(attempts.first, attempts.last)
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testThrottledLastLocationIsSentEvenWhenGPSGoesSilent() async {
        let uploaded = expectation(description: "The trailing point is sent")
        var attempts = 0
        let queue = PhoneGPSUploader(file: nil, now: { self.clock }) { _ in
            attempts += 1
            if attempts == 2 { uploaded.fulfill() }
        }
        queue.add(location(0), sessionID: "ride")
        await settle()
        queue.add(location(0.25), sessionID: "ride")
        await settle()
        XCTAssertEqual(attempts, 1)
        await fulfillment(of: [uploaded], timeout: 4)
        await settle()
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testNewLocationsRespectBackoffAndFinishBypassesIt() async {
        var attempts: [PhoneGPSBatch] = []
        let queue = PhoneGPSUploader(file: nil, now: { self.clock }) { batch in
            attempts.append(batch)
            if attempts.count <= 4 { throw PhoneGPSUploadError.unavailable }
        }
        let start = clock
        for (second, count) in [(0, 1), (1, 2), (2, 2), (3, 3), (6, 3), (7, 4)] {
            clock = start.addingTimeInterval(Double(second))
            queue.add(location(0), sessionID: "ride")
            await settle()
            XCTAssertEqual(attempts.count, count)
        }
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(attempts.count, 6)
        XCTAssertEqual(Set(attempts.prefix(5).map(\.key)).count, 1)
        XCTAssertEqual(attempts.last?.points.count, 5)
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testOutageKeepsPointsOnDiskAndRejectionDropsThem() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        failure = .unavailable
        var queue = uploader(file: file)
        queue.add(location(0), sessionID: "a")
        await settle()
        XCTAssertEqual(queue.pendingCount, 1)
        queue = uploader(file: file)
        XCTAssertEqual(queue.pendingCount, 1, "pending points survive a relaunch")
        failure = nil
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(sent.map(\.count), [1])
        XCTAssertEqual(uploader(file: file).pendingCount, 0)

        failure = .rejected
        queue.add(location(20), sessionID: "gone")
        clock.addTimeInterval(2)
        queue.flush()
        await settle()
        XCTAssertEqual(queue.pendingCount, 0, "a batch the server will never accept is not retried forever")
    }

    /// A send that stays in flight until the test lets it finish.
    private var sentTimes: [[Int64]] = []
    private var sentKeys: [UUID] = []
    private var held: CheckedContinuation<Void, Never>?

    private func heldUploader(file: URL? = nil) -> PhoneGPSUploader {
        PhoneGPSUploader(file: file, now: { self.clock }) { batch in
            self.sentTimes.append(batch.points.map(\.timeMs))
            self.sentKeys.append(batch.key)
            if self.sentTimes.count == 1 { await withCheckedContinuation { self.held = $0 } }
            if let failure = self.failure { throw failure }
        }
    }

    func testAddingAPointWhileSendingDoesNotForceARetryOnFailure() async {
        let queue = heldUploader()
        failure = .unavailable
        queue.add(location(0), sessionID: "a")
        await settle()
        queue.add(location(1), sessionID: "a")
        held?.resume()
        await settle()
        XCTAssertEqual(sentTimes.count, 1)
        XCTAssertEqual(queue.pendingCount, 2)
    }

    func testFinishWhileSendingRetriesAFailedUploadOnce() async {
        let queue = heldUploader()
        failure = .unavailable
        queue.add(location(0), sessionID: "a")
        await settle()
        queue.add(location(1), sessionID: "a")
        queue.flush(force: true)
        queue.flush(force: true)
        XCTAssertEqual(sentTimes.count, 1, "only one request at a time")
        held?.resume()
        await settle()
        let times = [PhoneGPSPoint(location(0)).timeMs, PhoneGPSPoint(location(1)).timeMs]
        XCTAssertEqual(sentTimes, [[times[0]], [times[0]]], "a retry must not absorb new arrivals")
        XCTAssertEqual(queue.active?.points.map(\.timeMs), [times[0]])
        XCTAssertEqual(queue.waiting.map(\.point.timeMs), [times[1]])
        failure = nil
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(sentTimes, [[times[0]], [times[0]], [times[0]], [times[1]]])
        XCTAssertEqual(Set(sentKeys.prefix(3)).count, 1)
        XCTAssertNotEqual(sentKeys.first, sentKeys.last)
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testCapTrimDuringASendNeverDropsUnsentPoints() async {
        let queue = heldUploader()
        queue.add(location(0), sessionID: "a")
        await settle()
        XCTAssertEqual(sentTimes.count, 1, "the first point is in flight")
        // A long outage fills the waiting queue while the original request is still open.
        for second in 1...PhoneGPSUploader.capacity { queue.add(location(Double(second)), sessionID: "a") }
        XCTAssertEqual(queue.waiting.count, PhoneGPSUploader.capacity)
        let firstUnsent = PhoneGPSPoint(location(1)).timeMs
        XCTAssertEqual(queue.waiting.first?.point.timeMs, firstUnsent)
        held?.resume()
        for _ in 0..<10_000 where queue.pendingCount > 0 { await Task.yield() }
        XCTAssertEqual(queue.pendingCount, 0)
        let expected = (1...PhoneGPSUploader.capacity).map { PhoneGPSPoint(location(Double($0))).timeMs }
        let sentAfter = Array(sentTimes.dropFirst().joined())
        XCTAssertEqual(sentAfter.first, firstUnsent, "the point after the trimmed one is sent, not skipped")
        XCTAssertEqual(sentAfter.count, expected.count)
        XCTAssertTrue(sentAfter == expected, "every point still queued is sent once, in order")
    }

    func testRetryRetainsItsKeyAndBodyAfterTheQueueOverflows() async throws {
        let queue = heldUploader()
        failure = .unavailable
        queue.add(location(0), sessionID: "a")
        await settle()
        let original = try XCTUnwrap(queue.active)
        for second in 1...(PhoneGPSUploader.capacity + 1) { queue.add(location(Double(second)), sessionID: "a") }
        held?.resume()
        await settle()
        XCTAssertEqual(queue.active, original)
        XCTAssertEqual(queue.waiting.count, PhoneGPSUploader.capacity)
        XCTAssertEqual(queue.waiting.first?.point.timeMs, PhoneGPSPoint(location(2)).timeMs)
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(sentKeys, [original.key, original.key])
        XCTAssertEqual(sentTimes, Array(repeating: original.points.map(\.timeMs), count: 2))
    }

    func testLostReceiptSurvivesMigrationNewPointsAndRelaunch() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let legacy = [0.0, 1.0].map { PhoneGPSUploader.Pending(sessionID: "a", point: PhoneGPSPoint(location($0))) }
        try JSONEncoder().encode(legacy).write(to: file)
        var requests: [PhoneGPSBatch] = []
        var stored: [UUID: PhoneGPSBatch] = [:]
        func launch() -> PhoneGPSUploader {
            PhoneGPSUploader(file: file, now: { self.clock }) { batch in
                requests.append(batch)
                if let previous = stored[batch.key] { XCTAssertEqual(previous, batch) }
                stored[batch.key] = batch
                if requests.count == 1 { throw PhoneGPSUploadError.unavailable }
            }
        }
        var queue = launch()
        queue.flush(force: true)
        await settle()
        let first = try XCTUnwrap(requests.first)
        XCTAssertEqual(first.points, legacy.map(\.point))
        queue.add(location(2), sessionID: "a")
        // The first point crosses the seven-day cutoff between attempts.
        clock += 7 * 86_400 + 0.5
        queue = launch()
        XCTAssertEqual(queue.active, first)
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(Array(requests.prefix(2)), [first, first])
        XCTAssertEqual(requests.count, 3)
        XCTAssertNotEqual(requests.last?.key, first.key)
        XCTAssertEqual(stored.values.map { $0.points.count }.sorted(), [1, 2])
        XCTAssertEqual(launch().pendingCount, 0)
    }

    func testRejectedRetryKeepsTheValidWindowWithANewDurableKey() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        let week: Double = 7 * 86_400
        let session = UUID().uuidString.lowercased()
        let backlog = [0, 1, 2].map {
            PhoneGPSUploader.Pending(sessionID: session, point: PhoneGPSPoint(location(Double($0) - week)))
        }
        try JSONEncoder().encode(backlog).write(to: file)
        failure = .unavailable
        let original = uploader(file: file)
        original.flush(force: true)
        await settle()
        let first = try XCTUnwrap(original.active)
        original.add(location(0), sessionID: "next")
        original.stop()
        clock += 1

        let transport = StubURLProtocol.session()
        defer { transport.invalidateAndCancel(); StubURLProtocol.respond = nil }
        var client = PhoneGPSClient(session: RideSessionClient(userID: nil))
        client.api.baseURL = URL(string: "https://example.invalid")
        client.api.transport = transport
        client.api.token = { "identity" }
        let lower = backlog[1].point.timeMs, upper = PhoneGPSPoint(location(120)).timeMs
        StubURLProtocol.respond = { _ in
            (400, try JSONSerialization.data(withJSONObject: ["error": [
                "code": "point_time_out_of_range", "message": "Point time out of range.",
                "min_t_ms": lower, "max_t_ms": upper]]))
        }
        let response = expectation(description: "The server confirms no receipt exists for this key")
        var attempts: [PhoneGPSBatch] = []
        let retry = PhoneGPSUploader(file: file, now: { self.clock }) { batch in
            attempts.append(batch)
            XCTAssertEqual(self.uploader(file: file).active, batch, "Persist each new key before sending")
            if attempts.count == 1 {
                defer { response.fulfill() }
                try await client.send(batch)
            } else { throw PhoneGPSUploadError.unavailable }
        }
        retry.flush(force: true)
        await fulfillment(of: [response], timeout: 3)
        await settle()
        retry.stop()
        XCTAssertEqual(attempts.first, first)
        let reduced = try XCTUnwrap(uploader(file: file).active)
        XCTAssertEqual(attempts, [first, reduced])
        XCTAssertNotEqual(reduced.key, first.key)
        XCTAssertEqual(reduced.sessionID, session)
        XCTAssertEqual(reduced.points, backlog.dropFirst().map(\.point))
        XCTAssertEqual(uploader(file: file).waiting.map(\.sessionID), ["next"])
    }

    func testTimeWindowRetryKeepsBothBoundariesAndStopsWhenNothingChanges() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        let backlog = (0...3).map { PhoneGPSUploader.Pending(sessionID: "a", point: PhoneGPSPoint(location(Double($0)))) }
        try JSONEncoder().encode(backlog).write(to: file)
        let window = backlog[1].point.timeMs...backlog[2].point.timeMs
        var attempts: [PhoneGPSBatch] = []
        let queue = PhoneGPSUploader(file: file, now: { self.clock }) { batch in
            attempts.append(batch)
            if attempts.count <= 2 { throw PhoneGPSUploadError.rejectedTimeWindow(window) }
            XCTFail("Never issue a third request for the same subset")
        }
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(attempts.map(\.points), [backlog.map(\.point), backlog[1...2].map(\.point)])
        XCTAssertEqual(uploader(file: file).pendingCount, 0)
    }

    func testUnwritableQueueDoesNotSendAnUnrecoverableKey() async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        try Data().write(to: directory)
        let queue = uploader(file: directory.appendingPathComponent("queue.json"))
        queue.add(location(0), sessionID: "a")
        await settle()
        XCTAssertTrue(sent.isEmpty)
        XCTAssertEqual(queue.pendingCount, 1)
        try FileManager.default.removeItem(at: directory)
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(sent.map(\.count), [1])
        XCTAssertEqual(queue.pendingCount, 0)
    }

    func testEveryPointIsOnDiskBeforeItsUploadFinishes() async {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let queue = heldUploader(file: file)
        queue.add(location(0), sessionID: "a")
        await settle()
        queue.add(location(1), sessionID: "a")
        // The app is killed here, with the first request still open.
        XCTAssertEqual(uploader(file: file).pendingCount, 2, "a relaunch still has both points")
        held?.resume()
        await settle()
        XCTAssertEqual(uploader(file: file).pendingCount, 0, "confirmed points leave the disk too")
    }

    func testQueueFileFromTheEarlierAppVersionStillLoads() throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        try Data("""
        [
          {"sessionID":"a","point":{"t_ms":1791700000000,"lat":37.5,"lon":126.9,"accuracy_m":5}},
          {"sessionID":"a","point":{"t_ms":1791700001000,"lat":37.5,"lon":126.9,"accuracy_m":5,"altitude_m":25000}}
        ]
        """.utf8).write(to: file)
        let restored = uploader(file: file).waiting
        XCTAssertEqual(restored.map(\.sessionID), ["a", "a"])
        XCTAssertNil(restored.last?.point.altitudeM, "an older build could queue an out-of-range altitude")
    }
}
