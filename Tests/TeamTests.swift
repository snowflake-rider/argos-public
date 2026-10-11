import XCTest
@testable import Argos

final class TeamTests: XCTestCase {
    func testOnlyFreshValidTeamCoordinatesAppear() {
        let received = Date()
        let live = TeamMember(id: "rider2", name: "Rider 2", status: "live",
                              position: .init(lat: 37.5, lon: 127), sampleAgeS: 1)
        XCTAssertNotNil(live.coordinate(receivedAt: received, now: received))
        XCTAssertNil(live.coordinate(receivedAt: received, now: received.addingTimeInterval(2.1)))
        for status in ["not_sharing", "unavailable", "waiting_for_gps"] {
            let hidden = TeamMember(id: "rider2", name: "Rider 2", status: status,
                                    position: live.position, sampleAgeS: 0)
            XCTAssertNil(hidden.coordinate(receivedAt: received, now: received))
        }
        for (lat, age) in [(91.0, 0.0), (Double.nan, 0), (37, -1), (37, Double.infinity)] {
            let invalid = TeamMember(id: "rider2", name: "Rider 2", status: "live",
                                     position: .init(lat: lat, lon: 127), sampleAgeS: age)
            XCTAssertNil(invalid.coordinate(receivedAt: received, now: received))
        }
    }

    @MainActor
    func testSharingDefaultsOnAndSurvivesSuspension() throws {
        let suite = "TeamTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = TeamModel(defaults: defaults)
        XCTAssertTrue(model.sharing)
        model.activate()
        defer { model.suspend() }
        model.suspend()
        XCTAssertTrue(model.sharing)
        XCTAssertFalse(model.connected)
        XCTAssertTrue(model.members.isEmpty)
        model.activate()
        XCTAssertTrue(model.sharing)
    }

    @MainActor
    func testLegacyOffPreferenceCannotDisableSharingAfterRelaunchOrPiChanges() throws {
        let suite = "TeamTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(false, forKey: "shareTeamGPS")
        let model = TeamModel(defaults: defaults)
        XCTAssertTrue(model.sharing)
        XCTAssertNil(defaults.object(forKey: "shareTeamGPS"))
        model.suspend()
        XCTAssertTrue(model.sharing)

        defaults.set(false, forKey: "shareTeamGPS")
        let relaunched = TeamModel(defaults: defaults)
        XCTAssertTrue(relaunched.sharing)
        XCTAssertNil(defaults.object(forKey: "shareTeamGPS"))
        relaunched.changedPi()
        defer { relaunched.suspend() }
        XCTAssertTrue(relaunched.sharing)
        XCTAssertTrue(TeamModel(defaults: defaults).sharing)
    }
}

final class TeamUWBTests: XCTestCase {
    func testUWBExpiresIndependentlyOfGPSAndPreservesMeasuredZero() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let member = try decoder.decode(TeamMember.self, from: Data("""
        {"id":"rider2","name":"Rider 2","status":"waiting_for_gps","position":null,"sample_age_s":null,
         "uwb":{"status":"live","distance_m":0,"sample_age_s":2}}
        """.utf8))
        let received = Date()
        XCTAssertNil(member.coordinate(receivedAt: received, now: received))
        XCTAssertEqual(member.uwb?.distance(receivedAt: received, now: received), 0)
        XCTAssertNil(member.uwb?.distance(receivedAt: received, now: received.addingTimeInterval(6.1)))
        XCTAssertEqual(member.distanceText(receivedAt: received, now: received.addingTimeInterval(7)), "No recent UWB data")
        for reading in [TeamUWBRange(status: "stale", distanceM: 4, sampleAgeS: 0),
                        TeamUWBRange(status: "live", distanceM: -1, sampleAgeS: 0),
                        TeamUWBRange(status: "live", distanceM: .infinity, sampleAgeS: 0),
                        TeamUWBRange(status: "live", distanceM: 1, sampleAgeS: -1)] {
            XCTAssertNil(reading.distance(receivedAt: received, now: received))
        }
    }
}
