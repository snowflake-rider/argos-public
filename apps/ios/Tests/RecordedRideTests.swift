import XCTest
import CoreLocation
import MapKit
@testable import Argos

final class RecordedRideTests: XCTestCase {
    private func route() -> RideMetrics {
        var metrics = RideMetrics()
        for (time, longitude) in [(0.0, 126.7691), (1, 126.76915), (20, 126.771), (21, 126.77105)] {
            metrics.ingestFix(coordinate: .init(latitude: 37.6558, longitude: longitude),
                              speedKmh: 18, timestamp: 1_700_000_000 + time)
        }
        return metrics
    }

    func testSavedRideRoundTripPreservesStatisticsAndGPSGaps() throws {
        let original = route()
        let data = try JSONEncoder().encode(RecordedRide(metrics: original, finished: true))
        let saved = try JSONDecoder().decode(RecordedRide.self, from: data)
        XCTAssertTrue(saved.isValid)
        XCTAssertTrue(saved.finished)
        let restored = RideMetrics(recordedRide: saved)
        XCTAssertEqual(RideTotals(metrics: restored), RideTotals(metrics: original))
        XCTAssertEqual(restored.segments.map(\.count), [2, 2])
        XCTAssertEqual(restored.segments.flatMap { $0.map(\.longitude) },
                       original.segments.flatMap { $0.map(\.longitude) })
        XCTAssertNil(restored.lastFix)
        XCTAssertNil(restored.currentKilometersPerHour(at: .now))
    }

    func testStoreIsolatesAccountsAndRejectsCorruptedOrInvalidCoordinates() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = RideRouteStore(userID: "rider-a", directory: directory)
        try store.save(RecordedRide(metrics: route(), finished: false))
        XCTAssertEqual(store.load()?.segments.count, 2)
        XCTAssertNil(RideRouteStore(userID: "rider-b", directory: directory).load())
        XCTAssertNil(RideRouteStore(userID: nil, directory: directory).load())
        let file = try XCTUnwrap(FileManager.default.contentsOfDirectory(at: directory,
                                                   includingPropertiesForKeys: nil).first)
        XCTAssertFalse(file.lastPathComponent.contains("rider-a"))
        var object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: file)) as? [String: Any])
        object["segments"] = [[ ["latitude": 91, "longitude": 0] ]]
        try JSONSerialization.data(withJSONObject: object).write(to: file)
        XCTAssertNil(store.load())
        try Data("unfinished JSON".utf8).write(to: file)
        XCTAssertNil(store.load())
        try store.clear()
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
    }

    func testRouteBoundsContainEverySegmentAndHaveSpaceAroundASingleFix() throws {
        XCTAssertNil(RideRouteGeometry.bounds(for: []))
        let segments = route().segments
        let bounds = try XCTUnwrap(RideRouteGeometry.bounds(for: segments))
        for point in segments.flatMap({ $0 }) { XCTAssertTrue(bounds.contains(MKMapPoint(point))) }
        let onePoint = try XCTUnwrap(RideRouteGeometry.bounds(for: [[segments[0][0]]]))
        XCTAssertGreaterThan(onePoint.width, 0)
        XCTAssertGreaterThan(onePoint.height, 0)
        XCTAssertTrue(onePoint.contains(MKMapPoint(segments[0][0])))
    }

    func testFirstServerSessionPreservesTheEarlierLocalRoute() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let store = RideRouteStore(userID: "rider", directory: directory)
        try store.save(RecordedRide(metrics: route(), finished: true))
        let id = UUID().uuidString.lowercased()
        try store.save(RecordedRide(metrics: RideMetrics(), finished: false, sessionID: id))
        XCTAssertEqual(store.load()?.sessionID, id)
        let files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        let archive = try XCTUnwrap(files.first { $0.lastPathComponent.hasSuffix("before-session-sync.json") })
        let original = try JSONDecoder().decode(RecordedRide.self, from: Data(contentsOf: archive))
        XCTAssertEqual(original.segments.count, 2)
        XCTAssertTrue(original.finished)
        XCTAssertNil(original.sessionID)
    }
}
