import XCTest
import CoreLocation
@testable import Argos

extension RideMetrics {
    /// A synthetic accurate fix whose arrival time equals its GPS timestamp.
    mutating func ingestFix(coordinate: CLLocationCoordinate2D, speedKmh: Double, timestamp: Double) {
        let date = Date(timeIntervalSince1970: timestamp)
        ingest(CLLocation(coordinate: coordinate, altitude: 0, horizontalAccuracy: 5, verticalAccuracy: -1,
                          course: -1, speed: speedKmh / 3.6, timestamp: date), now: date)
    }
}

enum ReferenceBikeRoute {
    private struct Feature: Decodable {
        struct Geometry: Decodable { let coordinates: [[Double]] }
        let geometry: Geometry
    }

    static func coordinates() throws -> [CLLocationCoordinate2D] {
        let url = try XCTUnwrap(Bundle(for: ReferenceBikeRouteTests.self).url(forResource: "ilsan", withExtension: "geojson"))
        return try JSONDecoder().decode(Feature.self, from: Data(contentsOf: url)).geometry.coordinates.map {
            XCTAssertEqual($0.count, 2)
            return CLLocationCoordinate2D(latitude: $0[1], longitude: $0[0])
        }
    }

    static func metrics() throws -> RideMetrics {
        let points = try coordinates()
        var metrics = RideMetrics()
        var timestamp = 1_700_000_000.0
        metrics.ingestFix(coordinate: try XCTUnwrap(points.first), speedKmh: 18, timestamp: timestamp)
        for (from, to) in zip(points, points.dropFirst()) {
            let length = CLLocation(latitude: from.latitude, longitude: from.longitude)
                .distance(from: CLLocation(latitude: to.latitude, longitude: to.longitude))
            let steps = max(1, Int(ceil(length / 5)))
            for step in 1...steps {
                let fraction = Double(step) / Double(steps)
                timestamp += length / 5 / Double(steps)
                metrics.ingestFix(coordinate: .init(
                    latitude: from.latitude + (to.latitude - from.latitude) * fraction,
                    longitude: from.longitude + (to.longitude - from.longitude) * fraction),
                    speedKmh: 18, timestamp: timestamp)
            }
        }
        return metrics
    }
}

final class ReferenceBikeRouteTests: XCTestCase {
    func testFullBikeGeometryRecordsOneOpenWindingRoute() throws {
        let points = try ReferenceBikeRoute.coordinates()
        XCTAssertEqual(points.count, 76)
        let metrics = try ReferenceBikeRoute.metrics()
        XCTAssertEqual(metrics.segments.count, 1)
        XCTAssertEqual(metrics.distanceMeters, 1189.4, accuracy: 3)
        XCTAssertEqual(try XCTUnwrap(metrics.averageKilometersPerHour), 18, accuracy: 0.01)
        let segment = try XCTUnwrap(metrics.segments.first)
        let start = try XCTUnwrap(segment.first)
        let end = try XCTUnwrap(segment.last)
        XCTAssertEqual(start.latitude, 37.650985, accuracy: 0.000001)
        XCTAssertEqual(start.longitude, 126.770791, accuracy: 0.000001)
        XCTAssertEqual(end.latitude, 37.657506, accuracy: 0.000001)
        XCTAssertEqual(end.longitude, 126.766872, accuracy: 0.000001)
        for vertex in points {
            XCTAssertTrue(segment.contains { abs($0.latitude - vertex.latitude) < 1e-8 && abs($0.longitude - vertex.longitude) < 1e-8 })
        }
    }
}
