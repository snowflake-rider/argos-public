import XCTest
@testable import Argos

final class UserKeyTests: XCTestCase {
    /// `printf one | shasum -a 256`. Files and settings saved by earlier builds are found by this exact text.
    private let one = "7692c3ad3540bb803c020b3aee66cd8887123234ea0c6e7143c0add73ff431ed"

    func testHashIsLowercaseSHA256Hex() {
        XCTAssertEqual(UserKey.hash("one"), one)
    }

    func testSessionStoreKeepsItsSavedSettingName() {
        let suite = "argos.userkey.tests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        RideSessionStore(userID: "one", defaults: defaults).saveStart("retry")
        XCTAssertEqual(defaults.string(forKey: "argos.session." + one + ".start"), "retry")
    }
}
