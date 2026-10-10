import XCTest
import CoreLocation
@testable import Argos

final class RideMetricsTests: XCTestCase {
    private let start = Date(timeIntervalSince1970: 1_700_000_000)

    private func fix(_ seconds: Double, meters: Double, speed: Double = 5, accuracy: Double = 3) -> CLLocation {
        CLLocation(coordinate: CLLocationCoordinate2D(latitude: 0, longitude: meters / 111_319.49),
                   altitude: 0, horizontalAccuracy: accuracy, verticalAccuracy: 3,
                   course: 90, speed: speed, timestamp: start.addingTimeInterval(seconds))
    }

    func testMovingRideComputesDistanceTimeAndAverage() {
        var metrics = RideMetrics()
        for index in 0...10 {
            let point = fix(Double(index), meters: Double(index) * 5)
            XCTAssertTrue(metrics.ingest(point, now: point.timestamp))
        }
        XCTAssertEqual(metrics.distanceMeters, 50, accuracy: 0.1)
        XCTAssertEqual(metrics.movingSeconds, 10)
        XCTAssertEqual(metrics.averageKilometersPerHour!, 18, accuracy: 0.1)
        XCTAssertEqual(metrics.currentKilometersPerHour(at: start.addingTimeInterval(10)), 18)
        XCTAssertEqual(metrics.movingTime, "00:10")
    }

    func testStationaryJitterDoesNotAccumulate() {
        var metrics = RideMetrics()
        for index in 0...10 {
            let point = fix(Double(index), meters: Double(index % 2) * 2, speed: 0)
            metrics.ingest(point, now: point.timestamp)
        }
        XCTAssertEqual(metrics.distanceMeters, 0)
        XCTAssertEqual(metrics.movingSeconds, 0)
        XCTAssertNil(metrics.averageKilometersPerHour)
    }

    func testPauseAndResumeDoNotBridgeDistanceOrTime() {
        var metrics = RideMetrics()
        metrics.ingest(fix(0, meters: 0), now: start)
        metrics.ingest(fix(1, meters: 5), now: start.addingTimeInterval(1))
        metrics.breakContinuity()
        metrics.ingest(fix(100, meters: 500), now: start.addingTimeInterval(100))
        metrics.ingest(fix(101, meters: 505), now: start.addingTimeInterval(101))
        XCTAssertEqual(metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertEqual(metrics.movingSeconds, 2)
        XCTAssertEqual(metrics.segments.count, 2)
    }

    func testBadAccuracyAndTeleportCannotInflateRide() {
        var metrics = RideMetrics()
        metrics.ingest(fix(0, meters: 0), now: start)
        XCTAssertFalse(metrics.ingest(fix(1, meters: 1_000), now: start.addingTimeInterval(1)))
        XCTAssertFalse(metrics.ingest(fix(2, meters: 20, accuracy: 100), now: start.addingTimeInterval(2)))
        metrics.ingest(fix(3, meters: 15), now: start.addingTimeInterval(3))
        metrics.ingest(fix(4, meters: 20), now: start.addingTimeInterval(4))
        XCTAssertEqual(metrics.distanceMeters, 5, accuracy: 0.1)
        XCTAssertEqual(metrics.movingSeconds, 1)
    }

    func testStaleAndOutOfOrderFixesDoNotCount() {
        var metrics = RideMetrics()
        XCTAssertFalse(metrics.ingest(fix(0, meters: 0), now: start.addingTimeInterval(30)))
        metrics.ingest(fix(31, meters: 100), now: start.addingTimeInterval(31))
        XCTAssertFalse(metrics.ingest(fix(30, meters: 90), now: start.addingTimeInterval(31)))
        XCTAssertFalse(metrics.ingest(fix(31, meters: 100), now: start.addingTimeInterval(31)))
        XCTAssertNil(metrics.currentKilometersPerHour(at: start.addingTimeInterval(42)))
        XCTAssertEqual(metrics.distanceMeters, 0)
    }

    func testSignalGapStartsNewSegment() {
        var metrics = RideMetrics()
        metrics.ingest(fix(0, meters: 0), now: start)
        metrics.ingest(fix(20, meters: 100), now: start.addingTimeInterval(20))
        XCTAssertEqual(metrics.distanceMeters, 0)
        XCTAssertEqual(metrics.movingSeconds, 0)
        XCTAssertEqual(metrics.segments.count, 2)
    }

    func testUnknownSpeedRequiresMovementBeyondAccuracy() {
        var metrics = RideMetrics()
        metrics.ingest(fix(0, meters: 0, speed: -1), now: start)
        metrics.ingest(fix(1, meters: 1, speed: -1), now: start.addingTimeInterval(1))
        XCTAssertEqual(metrics.distanceMeters, 0)
        metrics.ingest(fix(3, meters: 11, speed: -1), now: start.addingTimeInterval(3))
        XCTAssertEqual(metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertEqual(metrics.movingSeconds, 2)
    }
}
