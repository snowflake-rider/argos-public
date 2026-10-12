import XCTest

final class WelcomeUITests: XCTestCase {
    @MainActor
    func testWelcomeButtonAndMissingConfiguration() throws {
        let app = XCUIApplication()
        app.launch()
        let button = app.buttons["googleSignIn"]
        XCTAssertTrue(button.waitForExistence(timeout: 10))
        XCTAssertEqual(button.frame.height, 56, accuracy: 1)
        XCTAssertGreaterThanOrEqual(button.frame.minX, 31)
        XCTAssertLessThan(button.frame.maxY, app.frame.maxY - 20)
        XCTAssertTrue(app.staticTexts["Smart Riding Experience"].exists)
        button.tap()
        if app.alerts["Google sign-in"].waitForExistence(timeout: 5) {
            XCTAssertTrue(app.alerts.staticTexts.containing(NSPredicate(format: "label CONTAINS 'client ID'")).firstMatch.exists)
            app.alerts.buttons["OK"].tap()
            XCTAssertTrue(button.exists)
            XCTAssertFalse(app.buttons["startRide"].exists)
        } else {
            throw XCTSkip("Google credentials are configured; complete actual OAuth manually.")
        }
    }
}
