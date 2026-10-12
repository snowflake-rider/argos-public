import Foundation

struct RideTotals: Codable, Equatable {
    private(set) var distanceMeters = 0.0
    private(set) var movingSeconds = 0.0
    private(set) var maximumSpeedMetersPerSecond: Double?

    init() {}

    init(metrics: RideMetrics) {
        distanceMeters = metrics.distanceMeters
        movingSeconds = metrics.movingSeconds
        maximumSpeedMetersPerSecond = metrics.maximumSpeedMetersPerSecond
    }

    var averageKilometersPerHour: Double? {
        movingSeconds > 0 ? distanceMeters / movingSeconds * 3.6 : nil
    }

    var maximumKilometersPerHour: Double? {
        maximumSpeedMetersPerSecond.map { $0 * 3.6 }
    }

    mutating func add(distance: Double, movingTime: Double, maximumSpeed: Double?) {
        distanceMeters += distance
        movingSeconds += movingTime
        if let maximumSpeed {
            maximumSpeedMetersPerSecond = max(maximumSpeedMetersPerSecond ?? 0, maximumSpeed)
        }
    }

    var isValid: Bool {
        distanceMeters.isFinite && distanceMeters >= 0
            && movingSeconds.isFinite && movingSeconds >= 0
            && (maximumSpeedMetersPerSecond.map { $0.isFinite && (0...45).contains($0) } ?? true)
    }
}

/// Stores only aggregate measurements, isolated by the signed-in Google user ID.
struct RideTotalsStore {
    private let defaults: UserDefaults
    private let key: String?

    init(userID: String?, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        key = userID.flatMap { $0.isEmpty ? nil : "rideTotals.v1.account." + $0 }
    }

    func load() -> RideTotals {
        guard let key, let data = defaults.data(forKey: key),
              let totals = try? JSONDecoder().decode(RideTotals.self, from: data),
              totals.isValid else { return RideTotals() }
        return totals
    }

    func save(_ totals: RideTotals) {
        guard let key, totals.isValid, let data = try? JSONEncoder().encode(totals) else { return }
        defaults.set(data, forKey: key)
    }
}
