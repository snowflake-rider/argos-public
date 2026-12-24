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
        XCTAssertEqual(metrics.maximumKilometersPerHour, 18)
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
        XCTAssertEqual(metrics.maximumKilometersPerHour, 0)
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

    func testClockCorrectionBreaksContinuityWithoutAcceptingOrdinaryReplays() {
        var metrics = RideMetrics()
        metrics.ingest(fix(600, meters: 0), now: start.addingTimeInterval(600))
        XCTAssertNil(metrics.currentKilometersPerHour(at: start))
        XCTAssertTrue(metrics.ingest(fix(0, meters: 900), now: start))
        XCTAssertFalse(metrics.ingest(fix(-1, meters: 899), now: start))
        XCTAssertTrue(metrics.ingest(fix(1, meters: 905), now: start.addingTimeInterval(1)))
        XCTAssertEqual(metrics.segments.count, 2)
        XCTAssertEqual(metrics.distanceMeters, 5, accuracy: 0.1)
        XCTAssertEqual(metrics.movingSeconds, 1)
    }

    func testUnknownSpeedRequiresMovementBeyondAccuracy() {
        var metrics = RideMetrics()
        metrics.ingest(fix(0, meters: 0, speed: -1), now: start)
        XCTAssertNil(metrics.maximumKilometersPerHour)
        metrics.ingest(fix(1, meters: 1, speed: -1), now: start.addingTimeInterval(1))
        XCTAssertEqual(metrics.distanceMeters, 0)
        metrics.ingest(fix(3, meters: 11, speed: -1), now: start.addingTimeInterval(3))
        XCTAssertEqual(metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertEqual(metrics.movingSeconds, 2)
        XCTAssertEqual(metrics.maximumKilometersPerHour!, 18, accuracy: 0.1)
    }

    func testMaximumUsesOnlyAcceptedFixesAndSurvivesSignalLoss() {
        var metrics = RideMetrics()
        XCTAssertNil(metrics.maximumKilometersPerHour)
        metrics.ingest(fix(0, meters: 0), now: start)
        metrics.ingest(fix(1, meters: 10, speed: 10), now: start.addingTimeInterval(1))
        metrics.ingest(fix(2, meters: 15, speed: 5), now: start.addingTimeInterval(2))
        XCTAssertEqual(metrics.maximumKilometersPerHour, 36)
        XCTAssertFalse(metrics.ingest(fix(3, meters: 1_000, speed: 40), now: start.addingTimeInterval(3)))
        XCTAssertFalse(metrics.ingest(fix(4, meters: 20, speed: 40, accuracy: 100), now: start.addingTimeInterval(4)))
        XCTAssertFalse(metrics.ingest(fix(1, meters: 10, speed: 40), now: start.addingTimeInterval(4)))
        XCTAssertFalse(metrics.ingest(fix(5, meters: 25, speed: 50), now: start.addingTimeInterval(5)))
        XCTAssertFalse(metrics.ingest(fix(6, meters: 30, speed: 40), now: start.addingTimeInterval(30)))
        metrics.breakContinuity()
        XCTAssertEqual(metrics.maximumKilometersPerHour, 36)
        XCTAssertNil(metrics.currentKilometersPerHour(at: start.addingTimeInterval(30)))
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

    private func fix(_ seconds: Double, meters: Double, accuracy: Double = 3, speed: Double = 5) -> CLLocation {
        CLLocation(coordinate: .init(latitude: 0, longitude: meters / 111_319.49),
                   altitude: 0, horizontalAccuracy: accuracy, verticalAccuracy: 3,
                   course: 90, speed: speed, timestamp: epoch.addingTimeInterval(seconds))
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
        XCTAssertNil(tracker.status(at: now))
    }

    func testRecordingRecoversAfterPhoneClockRollsBackPastStart() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = RideRouteStore(userID: "one", directory: directory)
        let phone = TestPhoneLocation()
        var now = epoch.addingTimeInterval(600)
        let tracker = PiRideTracker(phone: phone, now: { now }, routeStore: store)
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(600, meters: 0)])
        tracker.start()
        now += 2
        phone.onLocations?([fix(601, meters: 5), fix(602, meters: 10)])
        now = epoch
        phone.onLocations?([fix(-1, meters: 900), fix(0, meters: 1000)])
        XCTAssertEqual(try XCTUnwrap(store.load()).segments.count, 2)
        now += 1
        phone.onLocations?([fix(1, meters: 1005)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 10, accuracy: 0.1)
        XCTAssertEqual(tracker.metrics.movingSeconds, 2)
        XCTAssertEqual(tracker.currentSpeed(at: now), 18)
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
        XCTAssertEqual(tracker.status(at: now)?.contains("Settings"), true)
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
        XCTAssertEqual(tracker.metrics.maximumKilometersPerHour, 18)
        tracker.start()
        XCTAssertEqual(tracker.metrics.distanceMeters, 0)
        XCTAssertNil(tracker.metrics.maximumKilometersPerHour)
    }

    func testAllRideTotalsPersistWithoutDoubleCountingAcrossRidesAndRelaunch() throws {
        let suite = "RideTotalsTests." + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = RideTotalsStore(userID: "rider-a", defaults: defaults)
        let phone = TestPhoneLocation()
        var now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now }, totalsStore: store)
        defer { tracker.shutDown() }
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        XCTAssertEqual(tracker.allRides, RideTotals())
        tracker.start()
        now = epoch.addingTimeInterval(2)
        phone.onLocations?([fix(1, meters: 5), fix(2, meters: 10)])
        XCTAssertEqual(store.load(), tracker.allRides)
        XCTAssertEqual(store.load().distanceMeters, 5, accuracy: 0.1)
        phone.onLocations?([fix(1, meters: 5), fix(2, meters: 10)])
        tracker.pause()
        now = epoch.addingTimeInterval(100)
        phone.onLocations?([fix(100, meters: 1_000, speed: 25)])
        XCTAssertEqual(tracker.allRides.distanceMeters, 5, accuracy: 0.1)
        XCTAssertEqual(tracker.allRides.maximumKilometersPerHour, 18)
        tracker.start()
        now = epoch.addingTimeInterval(103)
        phone.onLocations?([fix(101, meters: 1_005), fix(103, meters: 1_025, speed: 10)])
        tracker.finish()
        tracker.finish()
        XCTAssertEqual(tracker.allRides.distanceMeters, 25, accuracy: 0.1)
        XCTAssertEqual(tracker.allRides.movingSeconds, 3)
        XCTAssertEqual(tracker.allRides.maximumKilometersPerHour, 36)

        tracker.start()
        XCTAssertEqual(tracker.metrics.distanceMeters, 0)
        XCTAssertEqual(tracker.allRides.distanceMeters, 25, accuracy: 0.1)
        now = epoch.addingTimeInterval(105)
        phone.onLocations?([fix(104, meters: 1_045, speed: 20), fix(105, meters: 1_065, speed: 20)])
        XCTAssertEqual(tracker.metrics.distanceMeters, 20, accuracy: 0.1)
        XCTAssertEqual(tracker.metrics.maximumKilometersPerHour, 72)
        XCTAssertEqual(tracker.allRides.distanceMeters, 45, accuracy: 0.1)
        XCTAssertEqual(tracker.allRides.movingSeconds, 4)
        XCTAssertEqual(tracker.allRides.averageKilometersPerHour!, 40.5, accuracy: 0.1)
        XCTAssertEqual(tracker.allRides.maximumKilometersPerHour, 72)
        XCTAssertEqual(store.load(), tracker.allRides)
        tracker.shutDown()

        let restored = PiRideTracker(phone: TestPhoneLocation(), now: { now }, totalsStore: store)
        defer { restored.shutDown() }
        XCTAssertEqual(restored.state, .ready)
        XCTAssertEqual(restored.metrics.distanceMeters, 0)
        XCTAssertEqual(restored.allRides, tracker.allRides)
        restored.finish()
        XCTAssertEqual(restored.allRides, tracker.allRides)
        XCTAssertEqual(RideTotalsStore(userID: "rider-b", defaults: defaults).load(), RideTotals())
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

    func testRouteRecoveryResumesAsSeparateSegmentWithoutRecountingTotals() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let suite = "RouteRecoveryTests." + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer {
            try? FileManager.default.removeItem(at: directory)
            defaults.removePersistentDomain(forName: suite)
        }
        let store = RideRouteStore(userID: "rider", directory: directory)
        let totals = RideTotalsStore(userID: "rider", defaults: defaults)
        let phone = TestPhoneLocation()
        var now = epoch
        let tracker = PiRideTracker(phone: phone, now: { now }, totalsStore: totals, routeStore: store)
        tracker.requestPhoneAccess()
        phone.onLocations?([fix(0, meters: 0)])
        tracker.start()
        for i in 1...7 {
            now = epoch.addingTimeInterval(Double(i))
            phone.onLocations?([fix(Double(i), meters: Double(i) * 5)])
        }
        // The first fix and then five-second checkpoints are saved during a ride.
        XCTAssertEqual(store.load()?.segments.first?.count, 6)
        tracker.suspendMap()
        XCTAssertEqual(store.load()?.segments.first?.count, 7)
        tracker.shutDown()

        let nextPhone = TestPhoneLocation()
        let recovered = PiRideTracker(phone: nextPhone, now: { now }, totalsStore: totals, routeStore: store)
        XCTAssertEqual(recovered.state, .paused)
        XCTAssertEqual(recovered.metrics.segments.first?.count, 7)
        XCTAssertNil(recovered.phoneLocation)
        XCTAssertNil(recovered.currentSpeed(at: now))
        XCTAssertEqual(recovered.allRides, tracker.allRides)
        XCTAssertEqual(recovered.metrics.distanceMeters, 30, accuracy: 0.1)
        now = epoch.addingTimeInterval(100)
        recovered.requestPhoneAccess()
        nextPhone.onLocations?([fix(100, meters: 5_000)])
        recovered.start()
        now = epoch.addingTimeInterval(102)
        nextPhone.onLocations?([fix(101, meters: 5_005), fix(102, meters: 5_010)])
        recovered.pause()
        XCTAssertEqual(recovered.metrics.segments.map(\.count), [7, 2])
        XCTAssertEqual(recovered.metrics.distanceMeters, 35, accuracy: 0.1)
        XCTAssertEqual(recovered.allRides.distanceMeters, 35, accuracy: 0.1)
        recovered.finish()
        recovered.shutDown()

        let lastPhone = TestPhoneLocation()
        let finished = PiRideTracker(phone: lastPhone, now: { now }, totalsStore: totals, routeStore: store)
        XCTAssertEqual(finished.state, .finished)
        XCTAssertEqual(finished.metrics.segments.map(\.count), [7, 2])
        XCTAssertEqual(finished.allRides, recovered.allRides)
        finished.requestPhoneAccess()
        lastPhone.onLocations?([fix(102, meters: 5_010)])
        finished.start()
        XCTAssertTrue(finished.metrics.segments.isEmpty)
        XCTAssertTrue(try XCTUnwrap(store.load()).segments.isEmpty)
        XCTAssertEqual(finished.allRides, recovered.allRides)
        finished.shutDown()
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

    func testPiStaleRestartAndOutageNeverChangePhoneRecording() async {
        let phone = TestPhoneLocation()
        var now = epoch
        let point = PiPoint(lat: 37, lon: 127, speedKmh: 100, fixValid: true)
        var response = PiState(sampleAgeS: 0, stale: false, fixValid: true, position: point)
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
        for mode in ["GPS", "STALE", "OUTAGE"] {
            tracker.suspendMap()
            unavailable = mode == "OUTAGE"
            response = PiState(sampleAgeS: 0, stale: mode == "STALE", fixValid: true, position: point)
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
