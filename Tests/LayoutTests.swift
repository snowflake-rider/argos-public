import XCTest
import SwiftUI
@testable import Argos

/// Hosts views directly in the test process. This does not sign in or add an
/// authentication bypass to the app. The riding map is still a real MapKit view.
@MainActor
final class LayoutTests: XCTestCase {
    func testWelcomeAndRidingLayouts() async throws {
        XCTAssertNotNil(UIImage(named: "WelcomeBackground"))
        XCTAssertNotNil(UIFont(name: "JetBrainsMono-Regular", size: 10))
        // XCTest can start before SwiftUI has connected its first window scene.
        let deadline = Date().addingTimeInterval(10)
        while UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).isEmpty,
              Date() < deadline {
            try await Task.sleep(for: .milliseconds(100))
        }
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.frame = scene.coordinateSpace.bounds
        window.overrideUserInterfaceStyle = .dark
        defer { window.isHidden = true }

        for (name, view) in [
            ("welcome", AnyView(WelcomeView(session: GoogleSession()).preferredColorScheme(.dark))),
            ("navigation-tabs", AnyView(MainTabView(onSignOut: {}).preferredColorScheme(.dark))),
            ("optics", AnyView(OpticsView().preferredColorScheme(.dark))),
            ("rear-lane-sample", AnyView(VStack(alignment: .leading, spacing: 16) {
                Text("SIMULATED LAYOUT CHECK").font(.caption.monospaced()).foregroundStyle(.secondary)
                Text("Rear radar").font(.title2.bold())
                RearRadarLaneView(targets: [
                    .init(angleDeg: -42, distanceM: 8, direction: 1, speedKmh: 22, snr: 15, ttcSeconds: 1.3),
                    .init(angleDeg: 48, distanceM: 21, direction: 1, speedKmh: 14, snr: 18, ttcSeconds: 5.4),
                    .init(angleDeg: 0, distanceM: 32, direction: 1, speedKmh: 9, snr: 14, ttcSeconds: 12.8),
                    .init(angleDeg: 18, distanceM: 45, direction: 0, speedKmh: 8, snr: 12, ttcSeconds: nil)
                ], warning: "DANGER")
            }.padding(24).background(ArgosStyle.background).preferredColorScheme(.dark))),
            ("metrics", AnyView(MetricsView().preferredColorScheme(.dark))),
            ("settings", AnyView(SettingsView(tracker: PiRideTracker(), team: TeamModel(), onSignOut: {}).preferredColorScheme(.dark)))
        ] {
            let host = UIHostingController(rootView: view)
            window.rootViewController = host
            window.makeKeyAndVisible()
            host.view.setNeedsLayout()
            host.view.layoutIfNeeded()
            try await Task.sleep(for: .seconds(3))
            XCTAssertGreaterThan(host.view.safeAreaInsets.top, 0)
            let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in
                window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            }
            let attachment = XCTAttachment(image: image)
            attachment.name = name
            attachment.lifetime = .keepAlways
            add(attachment)
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("argos-\(name).png")
            try image.pngData()?.write(to: url)
        }
    }
}
