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

@MainActor
private final class TestPhoneLocation: PhoneLocationSource {
    var authorization: CLAuthorizationStatus = .authorizedWhenInUse
    var onAuthorization: ((CLAuthorizationStatus) -> Void)?
    var onLocations: (([CLLocation]) -> Void)?
    var onFailure: (() -> Void)?
    var background = false
    var updating = false
    var requested = false
    func requestAccess() { requested = true }
    func start(background: Bool) { updating = true; self.background = background }
    func stop() { updating = false; background = false }
    func authorize(_ status: CLAuthorizationStatus) {
        authorization = status
        onAuthorization?(status)
    }
}

@MainActor
final class PhoneRideTrackerTests: XCTestCase {
    private let epoch = Date(timeIntervalSince1970: 1_700_000_000)

    private func fix(_ seconds: Double, meters: Double, accuracy: Double = 3) -> CLLocation {
        CLLocation(coordinate: .init(latitude: 0, longitude: meters / 111_319.49),
                   altitude: 0, horizontalAccuracy: accuracy, verticalAccuracy: 3,
                   course: 90, speed: 5, timestamp: epoch.addingTimeInterval(seconds))
    }

    func testStartsWithoutPiAndUsesPhoneForAllMetrics() {
        let phone = TestPhoneLocation()
        var now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now })
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        XCTAssertEqual(tracker.state, .recording)
        XCTAssertFalse(tracker.connected)
        XCTAssertTrue(phone.background)
        for i in 1...11 {
            now = epoch.addingTimeInterval(Double(i))
            phone.onLocations?([fix(Double(i), meters: Double(i) * 5)])
        }
        XCTAssertEqual(tracker.metrics.distanceMeters, 50, accuracy: 0.1)
        XCTAssertEqual(tracker.metrics.movingSeconds, 10)
        XCTAssertEqual(tracker.currentSpeed(at: now), 18)
        XCTAssertEqual(tracker.status(at: now), "iPhone GPS · recording ride")
    }

    func testPermissionAndFreshFixRequiredButPiCannotSubstitute() {
        let phone = TestPhoneLocation()
        phone.authorization = .notDetermined
        let now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now })
        defer { tracker.shutDown() }
        tracker.start()
        XCTAssertTrue(phone.requested)
        XCTAssertEqual(tracker.state, .ready)
        XCTAssertFalse(phone.updating)
        phone.authorize(.denied)
        tracker.start()
        XCTAssertEqual(tracker.state, .ready)
        XCTAssertTrue(tracker.status(at: now).contains("Settings"))
        phone.authorize(.authorizedWhenInUse)
        phone.onLocations?([fix(-20, meters: 0)])
        tracker.start()
        XCTAssertEqual(tracker.state, .ready)
        phone.onLocations?([fix(0, meters: 0, accuracy: 100)])
        tracker.start()
        XCTAssertEqual(tracker.state, .ready)
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        XCTAssertEqual(tracker.state, .recording)
    }

    func testPauseResumeAndNewStartDoNotCountPausedOrCachedTravel() {
        let phone = TestPhoneLocation()
        var now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now })
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        now = epoch.addingTimeInterval(2)
        phone.onLocations?([fix(1, meters: 5), fix(2, meters: 10)])
        tracker.pause()
        XCTAssertFalse(phone.background)
        XCTAssertNil(tracker.currentSpeed(at: now))
        now = epoch.addingTimeInterval(100)
        phone.onLocations?([fix(100, meters: 500)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 5, accuracy: 0.1)
        tracker.start()
        now = epoch.addingTimeInterval(102)
        phone.onLocations?([fix(99, meters: 495), fix(101, meters: 505), fix(102, meters: 510)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertEqual(tracker.metrics.movingSeconds, 2)
        XCTAssertEqual(tracker.metrics.segments.count, 2)
        tracker.finish()
        XCTAssertEqual(tracker.state, .finished)
        XCTAssertFalse(phone.background)
        XCTAssertEqual(tracker.metrics.distanceMeters, 10, accuracy: 0.1)
        tracker.start()
        XCTAssertEqual(tracker.metrics.distanceMeters, 0)
    }

    func testBackgroundRideContinuesAndShutdownStopsLocation() {
        let phone = TestPhoneLocation()
        var now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now })
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        tracker.suspendMap()
        XCTAssertTrue(phone.updating)
        XCTAssertTrue(phone.background)
        now = epoch.addingTimeInterval(2)
        phone.onLocations?([fix(1, meters: 5), fix(2, meters: 10)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 5, accuracy: 0.1)
        tracker.pause()
        XCTAssertFalse(phone.updating)
        tracker.shutDown()
        now = epoch.addingTimeInterval(3)
        phone.onLocations?([fix(3, meters: 15)])
        XCTAssertNil(tracker.phoneLocation)
        XCTAssertEqual(tracker.metrics.distanceMeters, 5, accuracy: 0.1)
    }

    func testPermissionLossAndLocationErrorBreakContinuity() {
        let phone = TestPhoneLocation()
        var now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now })
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        now = epoch.addingTimeInterval(2)
        phone.onLocations?([fix(1, meters: 5), fix(2, meters: 10)])
        phone.authorize(.denied)
        XCTAssertFalse(phone.updating)
        XCTAssertNil(tracker.currentSpeed(at: now))
        now = epoch.addingTimeInterval(4)
        phone.onLocations?([fix(3, meters: 500)])
        phone.authorize(.authorizedWhenInUse)
        phone.onLocations?([fix(4, meters: 505)])
        now = epoch.addingTimeInterval(5)
        phone.onLocations?([fix(5, meters: 510)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 10, accuracy: 0.1)
        phone.onFailure?()
        XCTAssertNil(tracker.currentSpeed(at: now))
        now = epoch.addingTimeInterval(7)
        phone.onLocations?([fix(6, meters: 1000), fix(7, meters: 1005)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 15, accuracy: 0.1)
    }

    func testPiReplayRestartAndOutageNeverChangePhoneRecording() async {
        let phone = TestPhoneLocation()
        var now = epoch
        var response = PiState(storeId: "original", mode: "GPS", timestamp: epoch.timeIntervalSince1970,
                               ride: nil, sampleAgeS: 0, stale: false, fixValid: true,
                               position: PiPoint(seq: 1, timestamp: epoch.timeIntervalSince1970, segment: 0,
                                                 lat: 37, lon: 127, speedKmh: 100, fixValid: true), importError: nil)
        var unavailable = false
        var polled: XCTestExpectation?
        let tracker = PiRideTracker(phone: phone, now: { now }, fetchPiState: { _ in
            defer { polled?.fulfill(); polled = nil }
            if unavailable { throw PiConnectionError.response(503) }
            return response
        })
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        for mode in ["GPS", "REPLAY", "OUTAGE"] {
            tracker.suspendMap()
            unavailable = mode == "OUTAGE"
            response = PiState(storeId: mode, mode: mode, timestamp: now.timeIntervalSince1970,
                               ride: nil, sampleAgeS: 0, stale: false, fixValid: true,
                               position: response.position, importError: nil)
            let fetched = expectation(description: mode)
            polled = fetched
            tracker.activateMap()
            await fulfillment(of: [fetched], timeout: 3)
            XCTAssertEqual(tracker.state, .recording)
            XCTAssertEqual(tracker.metrics.distanceMeters, 0)
            XCTAssertNil(tracker.currentSpeed(at: now))
            if mode == "GPS" { XCTAssertNotNil(tracker.currentPoint(at: now)) }
            else { XCTAssertNil(tracker.currentPoint(at: now)) }
        }
        now = epoch.addingTimeInterval(2)
        phone.onLocations?([fix(1, meters: 5), fix(2, meters: 10)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 5, accuracy: 0.1)
        XCTAssertEqual(tracker.currentSpeed(at: now), 18)
    }
}
