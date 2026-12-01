import XCTest

final class PhoneMapUITests: XCTestCase {
    @MainActor
    func testArrowEnablesPhoneLocationAndHeading() throws {
        #if targetEnvironment(simulator)
        throw XCTSkip("Requires a signed-in physical iPhone.")
        #else
        let app = XCUIApplication()
        app.launch()
        let navigation = app.tabBars.buttons["Navigation"]
        guard navigation.waitForExistence(timeout: 15) else {
            throw XCTSkip("Requires an existing Google session.")
        }
        navigation.tap()
        let arrow = app.buttons["reorientMap"]
        XCTAssertTrue(arrow.waitForExistence(timeout: 5))
        arrow.tap()
        let permission = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow While Using App"]
        if permission.waitForExistence(timeout: 4) { permission.tap() }
        expectation(for: NSPredicate(format: "value == %@", "Following iPhone heading"), evaluatedWith: arrow)
        waitForExpectations(timeout: 15)
        app.otherElements["rideMap"].firstMatch.swipeLeft()
        expectation(for: NSPredicate(format: "value == %@", "Not following"), evaluatedWith: arrow)
        waitForExpectations(timeout: 5)
        arrow.tap()
        expectation(for: NSPredicate(format: "value == %@", "Following iPhone heading"), evaluatedWith: arrow)
        waitForExpectations(timeout: 5)
        let screenshot = XCTAttachment(screenshot: app.screenshot())
        screenshot.name = "Navigation follows iPhone GPS and heading"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        #endif
    }
}
