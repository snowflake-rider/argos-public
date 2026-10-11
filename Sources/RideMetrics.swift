import CoreLocation

/// A deterministic accumulator, independent of permissions and the UI.
struct RideMetrics {
    private(set) var distanceMeters = 0.0
    private(set) var movingSeconds = 0.0
    private(set) var speedMetersPerSecond: Double?
    private(set) var maximumSpeedMetersPerSecond: Double?
    private(set) var lastFix: CLLocation?
    private(set) var segments: [[CLLocationCoordinate2D]] = []
    private var previous: CLLocation?

    init() {}

    init(recordedRide: RecordedRide) {
        guard recordedRide.isValid else { return }
        distanceMeters = recordedRide.totals.distanceMeters
        movingSeconds = recordedRide.totals.movingSeconds
        maximumSpeedMetersPerSecond = recordedRide.totals.maximumSpeedMetersPerSecond
        segments = recordedRide.segments.map { $0.map(\.coordinate) }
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
            && (-2...10).contains(now.timeIntervalSince(location.timestamp))
    }

    /// Returns false for stale, inaccurate, out-of-order or implausible fixes.
    @discardableResult
    mutating func ingest(_ location: CLLocation, now: Date) -> Bool {
        ingest(location, now: now, requiresAccuracy: true)
    }

    /// The Pi API reports validity and speed, but no horizontal accuracy.
    /// Do not invent an accuracy measurement or infer speed from GPS jitter.
    mutating func ingestPi(coordinate: CLLocationCoordinate2D, speedKmh: Double?, timestamp: Double) {
        guard timestamp.isFinite, let speedKmh, speedKmh.isFinite, (0...162).contains(speedKmh) else {
            breakContinuity()
            return
        }
        let date = Date(timeIntervalSince1970: timestamp)
        let location = CLLocation(coordinate: coordinate, altitude: 0, horizontalAccuracy: -1,
                                  verticalAccuracy: -1, course: -1, speed: speedKmh / 3.6, timestamp: date)
        // Archive catch-up uses GPS sample timestamps, not phone arrival time.
        _ = ingest(location, now: date, requiresAccuracy: false)
    }

    private mutating func ingest(_ location: CLLocation, now: Date, requiresAccuracy: Bool) -> Bool {
        guard CLLocationCoordinate2DIsValid(location.coordinate),
              !requiresAccuracy || Self.isUsable(location, now: now),
              now.timeIntervalSince(location.timestamp) >= -2,
              now.timeIntervalSince(location.timestamp) <= 10,
              location.speed <= 45 else {
            breakContinuity()
            return false
        }
        if let lastFix, location.timestamp <= lastFix.timestamp { return false }

        let reportedSpeed: Double? = location.speed >= 0 ? location.speed : nil
        if let previous {
            let duration = location.timestamp.timeIntervalSince(previous.timestamp)
            let distance = location.distance(from: previous)
            guard duration > 0 else { return false }
            guard duration <= 10 else {
                breakContinuity()
                return ingest(location, now: now, requiresAccuracy: requiresAccuracy)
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
        return true
    }

    func currentKilometersPerHour(at now: Date) -> Double? {
        guard let lastFix, now.timeIntervalSince(lastFix.timestamp) <= 10 else { return nil }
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
