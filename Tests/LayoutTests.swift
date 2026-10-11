import XCTest
import SwiftUI
import MapKit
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

        let originalRadarPreference = UserDefaults.standard.object(forKey: "showRearRadar")
        UserDefaults.standard.set(true, forKey: "showRearRadar")
        defer {
            if let originalRadarPreference {
                UserDefaults.standard.set(originalRadarPreference, forKey: "showRearRadar")
            } else { UserDefaults.standard.removeObject(forKey: "showRearRadar") }
        }
        let radarTime = Date()
        let sampleRadar = RearRadarSnapshot(schemaVersion: 1, source: "rear-radar", status: "ok",
            connected: true, stale: false, radarPresent: true, ageSeconds: 0.1, sequence: 1,
            warning: "DANGER", targetCount: 2, targets: [
                .init(angleDeg: -42, distanceM: 8, direction: 1, speedKmh: 22, snr: 15, ttcSeconds: 1.3),
                .init(angleDeg: 48, distanceM: 32, direction: 0, speedKmh: 14, snr: 18, ttcSeconds: nil)
            ])
        let emptyRadar = RearRadarSnapshot(schemaVersion: 1, source: "rear-radar", status: "ok",
            connected: true, stale: false, radarPresent: true, ageSeconds: 0.1, sequence: 2,
            warning: "SAFE", targetCount: 0, targets: [])
        var currentRide = RideTotals()
        currentRide.add(distance: 12_345, movingTime: 1_500, maximumSpeed: 12.5)
        var allRides = RideTotals()
        allRides.add(distance: 234_567, movingTime: 30_000, maximumSpeed: 15)

        for (name, view) in [
            ("welcome", AnyView(WelcomeView(session: GoogleSession()).preferredColorScheme(.dark))),
            ("navigation-tabs", AnyView(MainTabView(onSignOut: {}).preferredColorScheme(.dark))),
            ("recorded-ilsan-route", AnyView(RecordedRouteFixture())),
            ("radar-pip-states", AnyView(VStack(spacing: 24) {
                Text("SIMULATED LAYOUT CHECK").font(.caption.monospaced())
                HStack {
                    RearRadarPictureInPicture(snapshot: sampleRadar, requestStartedAt: radarTime, now: radarTime)
                        .frame(width: 176, height: 176)
                    RearRadarPictureInPicture(snapshot: sampleRadar, requestStartedAt: radarTime,
                                              now: radarTime.addingTimeInterval(3))
                        .frame(width: 176, height: 176)
                }
                HStack(spacing: 24) {
                    RearRadarPictureInPicture(snapshot: sampleRadar, requestStartedAt: radarTime,
                                              now: radarTime, isCollapsed: true)
                        .frame(width: 44, height: 44)
                    RearRadarPictureInPicture(snapshot: sampleRadar, requestStartedAt: radarTime,
                                              now: radarTime.addingTimeInterval(3), isCollapsed: true)
                        .frame(width: 44, height: 44)
                }
            }.frame(maxWidth: .infinity, maxHeight: .infinity).background(ArgosStyle.background)
                .preferredColorScheme(.dark))),
            ("radar-pip-empty", AnyView(VStack(spacing: 24) {
                Text("SIMULATED LAYOUT CHECK").font(.caption.monospaced())
                HStack {
                    RearRadarPictureInPicture(snapshot: emptyRadar, requestStartedAt: radarTime, now: radarTime)
                        .frame(width: 176, height: 176)
                    RearRadarPictureInPicture(snapshot: nil, requestStartedAt: nil, now: radarTime)
                        .frame(width: 176, height: 176)
                }
            }.frame(maxWidth: .infinity, maxHeight: .infinity).background(ArgosStyle.background)
                .preferredColorScheme(.dark))),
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
            ("team-map-gps-uwb", AnyView(TeamMapFixture(rider: TeamMapRider(
                member: TeamMember(id: "rider2", name: "Rider 2", status: "live",
                    position: .init(lat: 37.5407, lon: 126.8473), sampleAgeS: 0,
                    uwb: .init(status: "live", distanceM: 40, sampleAgeS: 0)),
                localPi: .init(latitude: 37.5397, longitude: 126.8473), receivedAt: radarTime, now: radarTime)))),
            ("team-map-offscreen", AnyView(TeamMapFixture(rider: TeamMapRider(
                member: TeamMember(id: "rider2", name: "Rider 2", status: "live",
                    position: .init(lat: 37.57, lon: 126.8473), sampleAgeS: 0),
                localPi: nil, receivedAt: radarTime, now: radarTime)))),
            ("team-map-unavailable", AnyView(TeamMapFixture(rider: TeamMapRider(
                member: TeamMember(id: "rider2", name: "Rider 2", status: "waiting_for_gps",
                    position: nil, sampleAgeS: nil,
                    uwb: .init(status: "live", distanceM: 14, sampleAgeS: 0)),
                localPi: nil, receivedAt: radarTime, now: radarTime)))),
            ("metrics-empty", AnyView(MetricsView(currentRide: RideTotals(), allRides: RideTotals()).preferredColorScheme(.dark))),
            ("metrics-sample", AnyView(VStack(spacing: 0) {
                Text("SIMULATED LAYOUT CHECK").font(.caption.monospaced()).padding(8)
                MetricsView(currentRide: currentRide, allRides: allRides)
            }.preferredColorScheme(.dark))),
            ("telemetry", AnyView(NavigationStack {
                VStack(spacing: 0) {
                    Text("SIMULATED LAYOUT CHECK").font(.caption.monospaced()).padding()
                    TelemetrySensorList(gps: true, uwb: false, rearRadar: true)
                }
                .background(ArgosStyle.background)
            }.preferredColorScheme(.dark))),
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

private struct RecordedRouteFixture: View {
    private let metrics: RideMetrics = {
        let pins: [(Double, Double)] = [(37.6558, 126.7691), (37.6534, 126.7694),
            (37.6495, 126.7725), (37.6521, 126.7645), (37.6550, 126.7635),
            (37.6582, 126.7610), (37.6620, 126.7565), (37.6645, 126.7540),
            (37.6612, 126.7615), (37.6575, 126.7670), (37.6558, 126.7691)]
        var result = RideMetrics()
        var timestamp = 1_700_000_000.0
        for (from, to) in zip(pins, pins.dropFirst()) {
            for step in 0..<100 {
                let fraction = Double(step) / 100
                result.ingestPi(coordinate: .init(latitude: from.0 + (to.0 - from.0) * fraction,
                    longitude: from.1 + (to.1 - from.1) * fraction), speedKmh: 18, timestamp: timestamp)
                timestamp += 1
            }
        }
        result.ingestPi(coordinate: .init(latitude: pins[0].0, longitude: pins[0].1),
                        speedKmh: 18, timestamp: timestamp)
        return result
    }()

    var body: some View {
        VStack(spacing: 0) {
            Text("SIMULATED ROUTE · Ilsan Lake Park").font(.caption.bold()).padding(8)
                .frame(maxWidth: .infinity).foregroundStyle(.black).background(.orange)
            RideStatistics(metrics: metrics, currentSpeed: nil)
            Map(initialPosition: .rect(RideRouteGeometry.bounds(for: metrics.segments)!)) {
                RecordedRouteMapContent(metrics: metrics, showsEnd: true)
            }
            .mapStyle(.standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll))
        }
        .background(ArgosStyle.background).preferredColorScheme(.dark)
    }
}

private struct TeamMapFixture: View {
    let rider: TeamMapRider
    @State private var camera: MapCameraPosition = .region(.init(
        center: .init(latitude: 37.5397, longitude: 126.8473),
        span: .init(latitudeDelta: 0.003, longitudeDelta: 0.003)))
    @State private var visibleCamera: MapCamera?

    var body: some View {
        VStack(spacing: 0) {
            Text("SIMULATED LAYOUT CHECK").font(.caption.monospaced()).padding()
            MapReader { proxy in
                Map(position: $camera) {
                    if let coordinate = rider.coordinate {
                        Annotation(rider.name, coordinate: coordinate) { TeamMapMarker(rider: rider) }
                            .annotationTitles(.hidden)
                    }
                }
                .mapStyle(.standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll))
                .onMapCameraChange(frequency: .continuous) { visibleCamera = $0.camera }
                .coordinateSpace(name: "teamMapViewport")
                .overlay { TeamMapEdgeOverlay(riders: [rider], proxy: proxy, camera: visibleCamera) }
            }
        }
        .background(ArgosStyle.background)
        .preferredColorScheme(.dark)
    }
}
