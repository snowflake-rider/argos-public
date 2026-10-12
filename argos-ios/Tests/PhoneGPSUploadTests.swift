import CoreLocation
import XCTest
@testable import Argos

@MainActor
final class PhoneGPSUploadTests: XCTestCase {
    private var clock = Date(timeIntervalSince1970: 1_791_700_000)
    private var sent: [(session: String, count: Int)] = []
    private var failure: PhoneGPSUploadError?

    private func location(_ offset: Double, speed: Double = 5, course: Double = 90) -> CLLocation {
        CLLocation(coordinate: CLLocationCoordinate2D(latitude: 37.5, longitude: 126.9), altitude: 20,
                   horizontalAccuracy: 5, verticalAccuracy: 4, course: course, speed: speed,
                   timestamp: clock.addingTimeInterval(offset))
    }

    private func uploader(file: URL? = nil) -> PhoneGPSUploader {
        PhoneGPSUploader(file: file, now: { self.clock }) { session, points in
            if let failure = self.failure { throw failure }
            self.sent.append((session, points.count))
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
    }

    func testOutsideARideSharesTheNewestPositionEveryThreeSecondsWithoutQueueing() async {
        var shared: [Int64] = []
        let queue = PhoneGPSUploader(file: nil, now: { self.clock }, share: { shared.append($0.timeMs) }) { _, _ in }
        queue.share(location(0))
        clock += 2
        queue.share(location(0))
        clock += 1
        queue.share(location(0))
        await settle()
        XCTAssertEqual(shared, [1_791_700_000_000, 1_791_700_003_000])
        XCTAssertTrue(queue.pending.isEmpty)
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
        XCTAssertTrue(queue.pending.isEmpty)
    }

    func testOutageKeepsPointsOnDiskAndRejectionDropsThem() async throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        failure = .unavailable
        var queue = uploader(file: file)
        queue.add(location(0), sessionID: "a")
        await settle()
        XCTAssertEqual(queue.pending.count, 1)
        queue = uploader(file: file)
        XCTAssertEqual(queue.pending.count, 1, "pending points survive a relaunch")
        failure = nil
        queue.flush(force: true)
        await settle()
        XCTAssertEqual(sent.map(\.count), [1])
        XCTAssertTrue(uploader(file: file).pending.isEmpty)

        failure = .rejected
        queue.add(location(20), sessionID: "gone")
        clock.addTimeInterval(2)
        queue.flush()
        await settle()
        XCTAssertTrue(queue.pending.isEmpty, "a batch the server will never accept is not retried forever")
    }

    /// A send that stays in flight until the test lets it finish.
    private var sentTimes: [[Int64]] = []
    private var held: CheckedContinuation<Void, Never>?

    private func heldUploader(file: URL? = nil) -> PhoneGPSUploader {
        PhoneGPSUploader(file: file, now: { self.clock }) { _, points in
            self.sentTimes.append(points.map(\.timeMs))
            if self.sentTimes.count == 1 { await withCheckedContinuation { self.held = $0 } }
        }
    }

    func testCapTrimDuringASendNeverDropsUnsentPoints() async {
        let queue = heldUploader()
        queue.add(location(0), sessionID: "a")
        await settle()
        XCTAssertEqual(sentTimes.count, 1, "the first point is in flight")
        // A long outage ends while that request is still open: the cap drops the in-flight point from the queue.
        for second in 1...PhoneGPSUploader.capacity { queue.add(location(Double(second)), sessionID: "a") }
        XCTAssertEqual(queue.pending.count, PhoneGPSUploader.capacity)
        let firstUnsent = PhoneGPSPoint(location(1)).timeMs
        XCTAssertEqual(queue.pending.first?.point.timeMs, firstUnsent)
        held?.resume()
        for _ in 0..<10_000 where !queue.pending.isEmpty { await Task.yield() }
        XCTAssertTrue(queue.pending.isEmpty)
        let expected = (1...PhoneGPSUploader.capacity).map { PhoneGPSPoint(location(Double($0))).timeMs }
        let sentAfter = Array(sentTimes.dropFirst().joined())
        XCTAssertEqual(sentAfter.first, firstUnsent, "the point after the trimmed one is sent, not skipped")
        XCTAssertEqual(sentAfter.count, expected.count)
        XCTAssertTrue(sentAfter == expected, "every point still queued is sent once, in order")
    }

    func testEveryPointIsOnDiskBeforeItsUploadFinishes() async {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        let queue = heldUploader(file: file)
        queue.add(location(0), sessionID: "a")
        await settle()
        queue.add(location(1), sessionID: "a")
        // The app is killed here, with the first request still open.
        XCTAssertEqual(uploader(file: file).pending.count, 2, "a relaunch still has both points")
        held?.resume()
        await settle()
        XCTAssertTrue(uploader(file: file).pending.isEmpty, "confirmed points leave the disk too")
    }

    func testQueueFileFromTheEarlierAppVersionStillLoads() throws {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".json")
        defer { try? FileManager.default.removeItem(at: file) }
        try Data(#"[{"sessionID":"a","point":{"t_ms":1791700000000,"lat":37.5,"lon":126.9,"accuracy_m":5}}]"#.utf8)
            .write(to: file)
        XCTAssertEqual(uploader(file: file).pending.map(\.sessionID), ["a"])
    }
}
