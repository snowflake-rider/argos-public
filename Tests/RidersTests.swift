import XCTest
@testable import Argos

final class RidersTests: XCTestCase {
    func testTableHoldsBothRidersAndTheirHardware() {
        XCTAssertEqual(Rider.all.map(\.id), [1, 2])
        XCTAssertEqual(Rider.all.map(\.pi), ["pi0805", "pi2304"])
        XCTAssertEqual(Rider.all.map(\.emails), [["rider1@example.com"], ["rider2@example.com"]])
        XCTAssertEqual(Rider.all.map(\.piIPv4), ["100.64.10.1", "100.64.10.2"])
        XCTAssertEqual(Rider.all.map(\.piIPv6), ["fd7a:115c:a1e0::a01", "fd7a:115c:a1e0::a03"])
        XCTAssertEqual(Rider.all.map(\.piAddress),
                       ["http://pi0805.example-tailnet.ts.net:8766", "http://pi2304.example-tailnet.ts.net:8766"])
        XCTAssertEqual(Rider.simulated.pi, "pi0805")
    }

    func testEachRiderRangesAgainstTheOther() {
        XCTAssertEqual(Rider.with(device: "pi0805")?.peerUWBAddress, "AA02")
        XCTAssertEqual(Rider.with(device: "pi2304")?.peerUWBAddress, "AA01")
        XCTAssertEqual(Rider.all[0].peerUWBAddress, Rider.all[1].uwbAddress)
        XCTAssertEqual(Rider.all[1].peerUWBAddress, Rider.all[0].uwbAddress)
        XCTAssertNil(Rider.with(device: "pi2305"))
        XCTAssertNil(Rider.with(email: ""))
    }
}
