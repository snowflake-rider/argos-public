import XCTest
@testable import Argos

final class GoogleConfigurationTests: XCTestCase {
    func testPermissionExplainsWhenPhoneLocationIsShared() throws {
        let purpose = try XCTUnwrap(Bundle.main.object(forInfoDictionaryKey: "NSLocationWhenInUseUsageDescription") as? String)
        XCTAssertTrue(purpose.contains("teammate"))
        XCTAssertTrue(purpose.contains("outside a ride"))
        XCTAssertTrue(purpose.contains("locked"))
    }

    func testRejectsMissingAndPlaceholderCredentials() {
        for id in ["", "YOUR_IOS_CLIENT_ID.apps.googleusercontent.com", "$(GOOGLE_CLIENT_ID)", "invalid"] {
            XCTAssertThrowsError(try GoogleConfiguration.read(info: ["GIDClientID": id]))
        }
    }

    func testRequiresMatchingCallbackScheme() {
        let id = "123-test.apps.googleusercontent.com"
        XCTAssertThrowsError(try GoogleConfiguration.read(info: ["GIDClientID": id]))
        XCTAssertNoThrow(try GoogleConfiguration.read(info: [
            "GIDClientID": id,
            "CFBundleURLTypes": [["CFBundleURLSchemes": ["com.googleusercontent.apps.123-test"]]]
        ]))
    }

    @MainActor
    func testUnconfiguredAppCannotAuthenticate() async throws {
        guard (try? GoogleConfiguration.read(info: Bundle.main.infoDictionary ?? [:])) == nil else {
            throw XCTSkip("Real credentials configured; this test applies only to unconfigured builds.")
        }
        let session = GoogleSession()
        await session.restore()
        XCTAssertNil(session.user)
        await session.signIn()
        XCTAssertNil(session.user)
        XCTAssertNotNil(session.error)
        XCTAssertFalse(session.busy)
    }
}
