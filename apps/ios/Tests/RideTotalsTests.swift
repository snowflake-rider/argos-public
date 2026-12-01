import XCTest
@testable import Argos

final class RideTotalsTests: XCTestCase {
    func testAccountsKeepSeparateTotalsAndAnonymousDataIsNotSaved() throws {
        let suite = "RideTotalsTests." + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let first = RideTotalsStore(userID: "rider-a", defaults: defaults)
        let second = RideTotalsStore(userID: "rider-b", defaults: defaults)
        let anonymous = RideTotalsStore(userID: nil, defaults: defaults)
        var firstRide = RideTotals()
        firstRide.add(distance: 1_000, movingTime: 200, maximumSpeed: 8)
        first.save(firstRide)
        XCTAssertEqual(second.load(), RideTotals())
        var secondRide = RideTotals()
        secondRide.add(distance: 2_000, movingTime: 250, maximumSpeed: 10)
        second.save(secondRide)
        anonymous.save(secondRide)
        XCTAssertEqual(RideTotalsStore(userID: "rider-a", defaults: defaults).load(), firstRide)
        XCTAssertEqual(RideTotalsStore(userID: "rider-b", defaults: defaults).load(), secondRide)
        XCTAssertEqual(anonymous.load(), RideTotals())
        XCTAssertEqual(RideTotalsStore(userID: "", defaults: defaults).load(), RideTotals())
    }

    func testDamagedSavedTotalsDoNotProduceInvalidMetrics() throws {
        let suite = "RideTotalsTests." + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let key = "rideTotals.v1.account.rider-a"
        let store = RideTotalsStore(userID: "rider-a", defaults: defaults)
        for json in ["invalid", "{}",
                     #"{"distanceMeters":-1,"movingSeconds":10,"maximumSpeedMetersPerSecond":5}"#,
                     #"{"distanceMeters":100,"movingSeconds":-10,"maximumSpeedMetersPerSecond":5}"#,
                     #"{"distanceMeters":100,"movingSeconds":10,"maximumSpeedMetersPerSecond":500}"#] {
            defaults.set(Data(json.utf8), forKey: key)
            XCTAssertEqual(store.load(), RideTotals())
        }
    }
}
