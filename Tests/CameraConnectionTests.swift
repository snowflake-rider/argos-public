import XCTest
@testable import Argos

final class CameraConnectionTests: XCTestCase {
    func testViewerEndpointValidation() throws {
        XCTAssertEqual(try CameraConnection.endpoint(" http://pi0805.local:8889/camera/whep \n").absoluteString,
                       "http://pi0805.local:8889/camera/whep")
        for address in ["rtsp://pi0805.local/camera/whep", "http://pi0805.local:8889/camera",
                        "http://argos:secret@pi0805.local/camera/whep", "http://pi0805.local/camera/whep?token=secret",
                        "http://pi0805.local/camera/whep#fragment"] {
            XCTAssertThrowsError(try CameraConnection.endpoint(address), address)
        }
    }

    func testSessionCleanupCannotSendCredentialsToAnotherOrigin() {
        let base = URL(string: "http://pi0805.local:8889/camera/whep")!
        XCTAssertTrue(CameraReceiver.sameOrigin(URL(string: "http://pi0805.local:8889/camera/whep/session")!, base))
        for address in ["http://other.local:8889/session", "https://pi0805.local:8889/session",
                        "http://pi0805.local:9999/session", "http://someone@pi0805.local:8889/session"] {
            XCTAssertFalse(CameraReceiver.sameOrigin(URL(string: address)!, base))
        }
        XCTAssertTrue(CameraReceiver.sameOrigin(URL(string: "https://pi.local:443/session")!,
                                                URL(string: "https://pi.local/camera/whep")!))
    }
}
