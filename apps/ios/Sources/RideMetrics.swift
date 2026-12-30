import CoreLocation

/// Keep the contribution of recent fixes until the server confirms Stop or Pause.
/// A clock correction can leave a valid segment after an out-of-window segment.
struct PendingRideMeasurements: Codable {
    struct Step: Codable {
        let timeMs: Int64
        let distance: Double
        let duration: Double
        let speed: Double?
        let segment: Int?

        func add(to totals: inout RideTotals) {
            totals.add(distance: distance, movingTime: duration, maximumSpeed: speed)
        }
    }

    private(set) var steps: [Step] = []
    private(set) var rideBefore = RideTotals()
    private(set) var accountBefore = RideTotals()

    mutating func append(_ step: Step, ride: RideTotals, account: RideTotals) {
        if steps.isEmpty {
            rideBefore = ride
            accountBefore = account
        }
        // Match the offline GPS queue. Fold a batch at once on long rides.
        if steps.count >= PhoneGPSUploader.capacity {
            for oldest in steps.prefix(PhoneGPSUploader.batchSize) {
                oldest.add(to: &rideBefore)
                oldest.add(to: &accountBefore)
            }
            steps.removeFirst(PhoneGPSUploader.batchSize)
        }
        steps.append(step)
    }
}

/// A deterministic accumulator, independent of permissions and the UI.
struct RideMetrics {
    static let futureTolerance: TimeInterval = 2
    private(set) var distanceMeters = 0.0
    private(set) var movingSeconds = 0.0
    private(set) var speedMetersPerSecond: Double?
    private(set) var maximumSpeedMetersPerSecond: Double?
    private(set) var lastFix: CLLocation?
    private(set) var segments: [[CLLocationCoordinate2D]] = []
    private(set) var pending = PendingRideMeasurements()
    private var previous: CLLocation?

    init() {}

    init(recordedRide: RecordedRide) {
        guard recordedRide.isValid else { return }
        distanceMeters = recordedRide.totals.distanceMeters
        movingSeconds = recordedRide.totals.movingSeconds
        maximumSpeedMetersPerSecond = recordedRide.totals.maximumSpeedMetersPerSecond
        segments = recordedRide.segments.map { $0.map(\.coordinate) }
        pending = recordedRide.pending ?? PendingRideMeasurements()
        // Resume starts a new segment; an archived fix is never a live location.
    }

    var averageKilometersPerHour: Double? {
        movingSeconds > 0 ? distanceMeters / movingSeconds * 3.6 : nil
    }

    var maximumKilometersPerHour: Double? {
        maximumSpeedMetersPerSecond.map { $0 * 3.6 }
    }

    mutating func breakContinuity() {
        previous = nil
        speedMetersPerSecond = nil
    }

    static func isUsable(_ location: CLLocation, now: Date) -> Bool {
        CLLocationCoordinate2DIsValid(location.coordinate)
            && location.coordinate.latitude.isFinite && location.coordinate.longitude.isFinite
            && location.horizontalAccuracy.isFinite && (0...25).contains(location.horizontalAccuracy)
            && location.speed.isFinite && location.speed <= 45
            && location.timestamp.timeIntervalSince1970.isFinite
            && (-futureTolerance...10).contains(now.timeIntervalSince(location.timestamp))
    }

    /// Returns false for stale, inaccurate, out-of-order or implausible fixes.
    @discardableResult
    mutating func ingest(_ location: CLLocation, now: Date, account: RideTotals? = nil) -> Bool {
        guard Self.isUsable(location, now: now) else {
            breakContinuity()
            return false
        }
        if let lastFix, location.timestamp <= lastFix.timestamp {
            // Reject duplicates and late callbacks. If the previous fix itself
            // is on a clock that has jumped back, start a separate segment.
            guard lastFix.timestamp.timeIntervalSince(now) > Self.futureTolerance else { return false }
            breakContinuity()
        }

        let reportedSpeed: Double? = location.speed >= 0 ? location.speed : nil
        let before = RideTotals(metrics: self)
        let segmentCount = segments.count
        if let previous {
            let duration = location.timestamp.timeIntervalSince(previous.timestamp)
            let distance = location.distance(from: previous)
            guard duration > 0 else { return false }
            guard duration <= 10 else {
                breakContinuity()
                return ingest(location, now: now, account: account)
            }
            guard distance / duration <= 45 else {
                breakContinuity()
                return false
            }
            // Prefer Core Location's Doppler speed. Without it, only accept
            // displacement greater than the combined accuracy uncertainty.
            let inferredSpeed = distance > max(3, hypot(previous.horizontalAccuracy, location.horizontalAccuracy))
                ? distance / duration : 0
            let speed = reportedSpeed ?? inferredSpeed
            if speed >= 0.8 {
                distanceMeters += distance
                movingSeconds += duration
                segments[segments.count - 1].append(location.coordinate)
            }
            speedMetersPerSecond = speed
        } else {
            segments.append([location.coordinate])
            speedMetersPerSecond = reportedSpeed
        }
        if let speed = speedMetersPerSecond {
            maximumSpeedMetersPerSecond = max(maximumSpeedMetersPerSecond ?? 0, speed)
        }
        previous = location
        lastFix = location
        if let account {
            let duration = movingSeconds - before.movingSeconds
            let addedPoint = segments.count > segmentCount || duration > 0
            pending.append(.init(timeMs: PhoneGPSPoint(location).timeMs,
                                 distance: distanceMeters - before.distanceMeters,
                                 duration: duration, speed: speedMetersPerSecond,
                                 segment: addedPoint ? segments.count - 1 : nil),
                           ride: before, account: account)
        }
        return true
    }

    /// Rebuild only the tentative portion. The same millisecond rounding is
    /// used for upload, and times increase within each individual segment.
    mutating func reconcile(through cutoff: Int64) -> RideTotals? {
        defer { pending = PendingRideMeasurements() }
        guard pending.steps.contains(where: { $0.timeMs > cutoff }) else { return nil }
        var ride = pending.rideBefore, account = pending.accountBefore
        for step in pending.steps {
            if step.timeMs <= cutoff {
                step.add(to: &ride)
                step.add(to: &account)
            } else if let segment = step.segment, segments.indices.contains(segment), !segments[segment].isEmpty {
                segments[segment].removeLast()
            }
        }
        segments.removeAll(where: \.isEmpty)
        distanceMeters = ride.distanceMeters
        movingSeconds = ride.movingSeconds
        maximumSpeedMetersPerSecond = ride.maximumSpeedMetersPerSecond
        lastFix = nil
        breakContinuity()
        return account
    }

    func currentKilometersPerHour(at now: Date) -> Double? {
        guard let lastFix, Self.isUsable(lastFix, now: now) else { return nil }
        return speedMetersPerSecond.map { $0 * 3.6 }
    }

    var movingTime: String {
        let total = Int(movingSeconds)
        if total >= 3600 {
            return String(format: "%d:%02d:%02d", total / 3600, (total % 3600) / 60, total % 60)
        }
        return String(format: "%02d:%02d", total / 60, total % 60)
    }
}
