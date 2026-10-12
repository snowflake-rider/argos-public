import XCTest
import MapKit
@testable import Argos

final class TeamMapTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_000)
    private let origin = CLLocationCoordinate2D(latitude: 37.5, longitude: 127)

    private func member(status: String = "live", gpsAge: Double = 0, rangeAge: Double = 0,
                        range: Double? = 40) -> TeamMember {
        TeamMember(id: "rider2", name: "Rider 2", status: status,
                   position: .init(lat: 37.501, lon: 127), sampleAgeS: gpsAge,
                   uwb: .init(status: "live", distanceM: range, sampleAgeS: rangeAge))
    }

    func testGPSBearingAndUWBRangeProduceApproximatePosition() throws {
        let rider = TeamMapRider(member: member(), localPi: origin, receivedAt: now, now: now)
        let coordinate = try XCTUnwrap(rider.coordinate)
        XCTAssertTrue(rider.usesUWBPosition)
        XCTAssertGreaterThan(coordinate.latitude, origin.latitude)
        XCTAssertEqual(coordinate.longitude, origin.longitude, accuracy: 0.000001)
        XCTAssertEqual(CLLocation(latitude: origin.latitude, longitude: origin.longitude)
            .distance(from: CLLocation(latitude: coordinate.latitude, longitude: coordinate.longitude)), 40, accuracy: 0.2)
        XCTAssertTrue(rider.accessibilityStatus.contains("Approximate"))
    }

    func testGPSRemainsAvailableWithoutFreshUWBOrLocalPiFix() throws {
        for (sample, local) in [(member(range: nil), Optional(origin)),
                                (member(rangeAge: 9), Optional(origin)),
                                (member(), nil),
                                (member(), Optional(CLLocationCoordinate2D(latitude: 91, longitude: 127)))] {
            let rider = TeamMapRider(member: sample, localPi: local, receivedAt: now, now: now)
            XCTAssertFalse(rider.usesUWBPosition)
            XCTAssertEqual(try XCTUnwrap(rider.coordinate).latitude, 37.501, accuracy: 0.000001)
        }
    }

    func testRangeAloneNeverInventsABearingOrRevivesExpiredGPS() {
        for sample in [member(status: "waiting_for_gps"), member(status: "not_sharing"), member(gpsAge: 4)] {
            let rider = TeamMapRider(member: sample, localPi: origin, receivedAt: now, now: now)
            XCTAssertNil(rider.coordinate)
            XCTAssertEqual(rider.range, 40)
            XCTAssertFalse(rider.usesUWBPosition)
        }
        let expired = TeamMapRider(member: member(), localPi: origin,
                                   receivedAt: now, now: now.addingTimeInterval(9))
        XCTAssertNil(expired.coordinate)
        XCTAssertNil(expired.range)
    }

    func testDistanceUsesUWBThenGPSFromPiThenPhone() throws {
        XCTAssertEqual(TeamMapRider(member: member(), localPi: origin, receivedAt: now, now: now).distanceText, "40.0 m")
        let gpsOnly = TeamMapRider(member: member(range: nil), localPi: origin, receivedAt: now, now: now)
        XCTAssertEqual(try XCTUnwrap(gpsOnly.distance), 111, accuracy: 1)
        let phone = TeamMapRider(member: member(range: nil), localPi: nil,
                                 localPhone: .init(latitude: 37.6, longitude: 127), receivedAt: now, now: now)
        XCTAssertEqual(phone.distanceText, "11.0 km")
        XCTAssertNil(TeamMapRider(member: member(range: nil), localPi: nil, receivedAt: now, now: now).distanceText)
    }

    func testPhoneFeedSuppliesTheTeamUWBRange() throws {
        func feed(peer: String, receivedAgo: Double) throws -> PiFeedState {
            let json: [String: Any] = ["v": 1, "kind": "uwb", "device": "pi0805", "rider_id": 1, "session": "s",
                "seq": 1, "sent_at_ms": 2_000_000.0,
                "body": ["peer_address": peer, "distance_m": 12.5, "received_at_ms": 2_000_000.0 - receivedAgo]]
            var state = PiFeedState()
            state.accept(try XCTUnwrap(PiDatagram.decode(JSONSerialization.data(withJSONObject: json), receivedAt: now)))
            return state
        }
        let later = now.addingTimeInterval(2)
        let range = try XCTUnwrap(feed(peer: "AA02", receivedAgo: 1000).teamUWB(at: later))
        XCTAssertEqual(range.distance(receivedAt: later, now: later), 12.5)
        XCTAssertEqual(try XCTUnwrap(range.sampleAgeS), 3, accuracy: 0.001)
        XCTAssertNil(range.distance(receivedAt: later, now: later.addingTimeInterval(6)))
        XCTAssertNil(try feed(peer: "AA09", receivedAgo: 0).teamUWB(at: now))
    }

    func testMeasuredZeroIsRetainedAndNearCoincidentGPSDoesNotSupplyBearing() throws {
        let zero = TeamMapRider(member: member(range: 0), localPi: origin, receivedAt: now, now: now)
        XCTAssertTrue(zero.usesUWBPosition)
        XCTAssertEqual(try XCTUnwrap(zero.coordinate).latitude, origin.latitude)
        XCTAssertEqual(zero.range, 0)
        XCTAssertNil(TeamMapGeometry.position(from: origin, toward: origin, distance: 20))
        XCTAssertNil(TeamMapGeometry.position(from: origin,
            toward: .init(latitude: 37.500001, longitude: 127), distance: 20))
    }

    func testBearingAndRangeCrossAntimeridianInTheShortDirection() throws {
        let start = CLLocationCoordinate2D(latitude: 0, longitude: 179.9999)
        let target = CLLocationCoordinate2D(latitude: 0, longitude: -179.999)
        let estimate = try XCTUnwrap(TeamMapGeometry.position(from: start, toward: target, distance: 40))
        XCTAssertLessThan(estimate.longitude, -179.999)
        XCTAssertEqual(estimate.latitude, 0, accuracy: 0.000001)
        XCTAssertEqual(try XCTUnwrap(TeamMapGeometry.bearing(from: start, to: target)), 90, accuracy: 0.001)
    }

    func testVisibleRiderHasNoEdgeGlowAndOffscreenRiderUsesCorrespondingEdge() {
        let size = CGSize(width: 400, height: 600)
        XCTAssertNil(TeamMapEdgeCue.resolve(projected: CGPoint(x: 200, y: 300), bearing: nil, heading: 0, size: size))
        for (point, edge) in [
            (CGPoint(x: 200, y: -500), CGPoint(x: 200, y: 0)),
            (CGPoint(x: 200, y: 900), CGPoint(x: 200, y: 600)),
            (CGPoint(x: -500, y: 300), CGPoint(x: 0, y: 300)),
            (CGPoint(x: 900, y: 300), CGPoint(x: 400, y: 300)),
            (CGPoint(x: 1000, y: -900), CGPoint(x: 400, y: 0))
        ] {
            XCTAssertEqual(TeamMapEdgeCue.resolve(projected: point, bearing: nil, heading: 0, size: size), .edge(edge))
        }
    }

    func testUnknownPositionHasNoGlowAndUnprojectableGPSUsesHeading() throws {
        let size = CGSize(width: 400, height: 600)
        XCTAssertNil(TeamMapEdgeCue.resolve(projected: nil, bearing: nil, heading: 0, size: size))
        let cue = try XCTUnwrap(TeamMapEdgeCue.resolve(projected: nil, bearing: 0, heading: 90, size: size))
        guard case .edge(let point) = cue else { return XCTFail("Expected a direction") }
        XCTAssertEqual(point.x, 0, accuracy: 0.0001)
        XCTAssertEqual(point.y, 300, accuracy: 0.0001)
        XCTAssertNil(TeamMapEdgeCue.resolve(projected: CGPoint(x: CGFloat.infinity, y: 0),
                                           bearing: nil, heading: 0, size: size))
        XCTAssertNil(TeamMapEdgeCue.resolve(projected: nil, bearing: nil, heading: 0, size: .zero))
    }
}
