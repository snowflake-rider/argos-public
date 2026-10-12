import XCTest
@testable import Argos

final class PiSelectionTests: XCTestCase {
    func testMagicDNSAndBothIPVersions() throws {
        for input in ["pi2305", " pi2305.example-tailnet.ts.net. ", "PI2305.example-tailnet.TS.NET"] {
            XCTAssertEqual(try PiSelection.address(magicDNS: input), "http://pi2305.example-tailnet.ts.net:8766")
        }
        XCTAssertEqual(try PiSelection.address(magicDNS: "100.64.10.3"), "http://100.64.10.3:8766")
        for input in ["fd7a:115c:a1e0::a02", "[fd7a:115c:a1e0::a02]"] {
            let address = try PiSelection.address(magicDNS: input)
            XCTAssertEqual(try PiConfiguration.baseURL(address).absoluteString, "http://[fd7a:115c:a1e0::a02]:8766")
        }
    }

    func testRejectsCredentialsURLsPortsPathsAndInvalidHosts() {
        for input in ["", "http://pi2305", "user@pi2305", "pi2305:8766", "pi2305/path",
                      "pi2305?token=x", "999.1.1.1", "pi other", "-pi2305", "pi2305-",
                      "pi..ts.net", "[fd7a::1]:8766", "example.com"] {
            XCTAssertThrowsError(try PiSelection.address(magicDNS: input), input)
        }
    }

    func testGoogleAccountChoicesDoNotFollowPreviousUser() {
        let suite = "PiSelectionTests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set("http://wrong.local:8766", forKey: "piAddress")
        XCTAssertEqual(PiSelection.address(email: "rider1@example.com", defaults: defaults), "http://pi0805.example-tailnet.ts.net:8766")
        XCTAssertEqual(PiSelection.address(email: "rider2@example.com", defaults: defaults), "http://pi2305.example-tailnet.ts.net:8766")
        defaults.set("http://100.64.10.1:8766", forKey: PiSelection.preferenceKey(email: "rider1@example.com")!)
        XCTAssertEqual(PiSelection.address(email: "rider1@example.com", defaults: defaults), "http://100.64.10.1:8766")
        XCTAssertEqual(PiSelection.address(email: "rider2@example.com", defaults: defaults), "http://pi2305.example-tailnet.ts.net:8766")
        XCTAssertEqual(PiSelection.address(email: "unknown@gmail.com", defaults: defaults), "")
        XCTAssertEqual(PiSelection.address(email: nil, defaults: defaults), "")
    }

    func testCredentialsFollowKnownAliasesOnly() {
        let first = Set(PiSelection.credentialAddresses("http://100.64.10.1:8766"))
        let second = Set(PiSelection.credentialAddresses("http://pi2305.example-tailnet.ts.net:8766"))
        XCTAssertTrue(first.isDisjoint(with: second))
        XCTAssertFalse(second.contains("http://pi2304.example-tailnet.ts.net:8766"))
        XCTAssertFalse(second.contains("http://100.64.10.2:8766"))
        XCTAssertTrue(first.contains("http://pi0805.example-tailnet.ts.net:8766"))
        XCTAssertEqual(PiSelection.canonicalAddress("http://[fd7a:115c:a1e0::a02]:8889/camera/whep"),
                       "http://pi2305.example-tailnet.ts.net:8889/camera/whep")
        XCTAssertEqual(PiSelection.credentialAddresses("http://different.example-tailnet.ts.net:8766"),
                       ["http://different.example-tailnet.ts.net:8766"])
    }
}
