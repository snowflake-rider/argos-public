import CoreLocation
import Foundation
import MapKit

struct RecordedRide: Codable {
    struct Point: Codable {
        let latitude: Double
        let longitude: Double

        init(_ coordinate: CLLocationCoordinate2D) {
            latitude = coordinate.latitude
            longitude = coordinate.longitude
        }

        var coordinate: CLLocationCoordinate2D {
            .init(latitude: latitude, longitude: longitude)
        }

        var isValid: Bool {
            latitude.isFinite && longitude.isFinite && CLLocationCoordinate2DIsValid(coordinate)
        }
    }

    let version: Int
    let totals: RideTotals
    let segments: [[Point]]
    let finished: Bool
    let sessionID: String?
    let pending: PendingRideMeasurements?

    init(metrics: RideMetrics, finished: Bool, sessionID: String? = nil) {
        version = 1
        totals = RideTotals(metrics: metrics)
        segments = metrics.segments.map { $0.map(Point.init) }
        self.finished = finished
        self.sessionID = sessionID
        pending = !finished && sessionID != nil && !metrics.pending.steps.isEmpty ? metrics.pending : nil
    }

    var isValid: Bool {
        version == 1 && totals.isValid
            && segments.allSatisfy { !$0.isEmpty && $0.allSatisfy(\.isValid) }
    }
}

/// The latest ride is local to this iPhone and isolated by account. Atomic
/// snapshots preserve separate segments instead of drawing across GPS gaps.
struct RideRouteStore {
    private let file: URL?

    init(userID: String?, directory: URL = FileManager.default.urls(
        for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Argos/RecordedRoutes", isDirectory: true)) {
        if let userID, !userID.isEmpty {
            let key = UserKey.hash(userID)
            file = directory.appendingPathComponent(key + ".json")
        } else {
            file = nil
        }
    }

    func load() -> RecordedRide? {
        guard let file, let data = try? Data(contentsOf: file),
              let ride = try? JSONDecoder().decode(RecordedRide.self, from: data),
              ride.isValid else { return nil }
        return ride
    }

    func save(_ ride: RecordedRide) throws {
        guard let file, ride.isValid else { return }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        // The first server-linked ride must not erase a route from the earlier
        // local-only app. Keep that snapshot once, under the same account key.
        if ride.sessionID != nil, let previous = load(), previous.sessionID == nil,
           !previous.segments.isEmpty {
            let archive = file.deletingPathExtension().appendingPathExtension("before-session-sync.json")
            if !FileManager.default.fileExists(atPath: archive.path) {
                try FileManager.default.copyItem(at: file, to: archive)
            }
        }
        let data = try JSONEncoder().encode(ride)
        try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    func clear() throws {
        guard let file, FileManager.default.fileExists(atPath: file.path) else { return }
        try FileManager.default.removeItem(at: file)
    }
}

enum RideRouteGeometry {
    static func bounds(for segments: [[CLLocationCoordinate2D]]) -> MKMapRect? {
        let points = segments.flatMap { $0 }.filter { CLLocationCoordinate2DIsValid($0) }
        guard let first = points.first else { return nil }
        var bounds = MKMapRect.null
        for coordinate in points {
            let point = MKMapPoint(coordinate)
            bounds = bounds.union(MKMapRect(x: point.x, y: point.y, width: 0, height: 0))
        }
        let minimumPadding = 60 * MKMapPointsPerMeterAtLatitude(first.latitude)
        let padding = max(minimumPadding, max(bounds.width, bounds.height) * 0.25)
        return bounds.insetBy(dx: -padding, dy: -padding)
    }
}
