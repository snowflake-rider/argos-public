import SwiftUI
import MapKit

struct RidingView: View {
    @ObservedObject var tracker: PiRideTracker
    @ObservedObject var team: TeamModel = TeamModel()
    @State private var camera: MapCameraPosition = .region(MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: 37.5397, longitude: 126.8473),
        span: MKCoordinateSpan(latitudeDelta: 0.012, longitudeDelta: 0.012)))
    @StateObject private var phoneLocation = PhoneMapLocation()
    @Environment(\.scenePhase) private var scenePhase
    @State private var visibleCamera: MapCamera?
    @State private var isVisible = false
    @State private var wantsPhoneTracking = false
    @State private var showLocationSettings = false
    @State private var following = true
    @State private var showFinish = false

    var body: some View {
        VStack(spacing: 0) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                RideStatistics(metrics: tracker.metrics,
                               currentSpeed: tracker.currentSpeed(at: context.date))
            }
            TimelineView(.periodic(from: .now, by: 1)) { mapContext in
            Map(position: $camera) {
                if phoneLocation.authorized && isVisible && scenePhase == .active {
                    UserAnnotation()
                }
                if team.sharing {
                    ForEach(team.members) { member in
                        if let coordinate = member.coordinate(receivedAt: team.receivedAt, now: mapContext.date) {
                            Annotation(member.name, coordinate: coordinate) {
                                VStack(spacing: 3) {
                                    Label(member.name, systemImage: "person.fill").font(.caption.bold())
                                    Text(member.distanceText(receivedAt: team.receivedAt, now: mapContext.date))
                                        .font(.caption2.monospacedDigit())
                                }.padding(8)
                                    .background(.cyan, in: Capsule()).foregroundStyle(.black)
                                    .accessibilityLabel("Team member \(member.name), \(member.distanceText(receivedAt: team.receivedAt, now: mapContext.date))")
                            }
                        }
                    }
                }
                if let point = tracker.currentPoint(at: .now), let coordinate = point.coordinate {
                    Annotation("Pi GPS", coordinate: coordinate) {
                        Circle().fill(.blue).frame(width: 16, height: 16)
                            .overlay(Circle().stroke(.white, lineWidth: 3))
                            .padding(12).background(.blue.opacity(0.18), in: Circle())
                            .accessibilityLabel("Raspberry Pi GPS position")
                    }
                }
                ForEach(Array(tracker.metrics.segments.enumerated()), id: \.offset) { _, segment in
                    if segment.count > 1 {
                        MapPolyline(coordinates: segment)
                            .stroke(.cyan, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
                    }
                }
            }
            .mapStyle(.standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll, showsTraffic: false))
            .accessibilityIdentifier("rideMap")
            .mapControls { MapCompass() }
            .onMapCameraChange(frequency: .onEnd) { context in
                visibleCamera = context.camera
                if camera.positionedByUser {
                    following = false
                    wantsPhoneTracking = false
                }
            }
            .overlay(alignment: .topLeading) {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    Text(camera.followsUserLocation ? "iPhone GPS · Compass mode" : tracker.status(at: context.date))
                        .font(.footnote)
                        .padding(12)
                        .background(ArgosStyle.background.opacity(0.95), in: RoundedRectangle(cornerRadius: 10))
                        .padding(12)
                        .padding(.trailing, 48)
                }
            }
            .overlay(alignment: .bottomLeading) {
                if team.sharing {
                    VStack(alignment: .leading, spacing: 8) {
                        if team.members.isEmpty {
                            Text("Waiting for team data…").font(.footnote)
                        }
                        ForEach(team.members) { member in
                            Button {
                                guard let coordinate = member.coordinate(receivedAt: team.receivedAt, now: mapContext.date) else { return }
                                following = false
                                wantsPhoneTracking = false
                                camera = .camera(MapCamera(centerCoordinate: coordinate, distance: 800))
                            } label: {
                                TeamMemberRow(member: member, receivedAt: team.receivedAt, now: mapContext.date)
                            }
                            .buttonStyle(.plain)
                            .accessibilityHint("Shows this teammate on the map when GPS is available")
                        }
                    }
                    .padding(12)
                    .background(ArgosStyle.background.opacity(0.95), in: RoundedRectangle(cornerRadius: 12))
                    .padding(.leading, 12)
                    .padding(.trailing, 76)
                    .padding(.bottom, 28)
                }
            }
            .overlay(alignment: .bottomTrailing) {
                VStack(spacing: 8) {
                    Button {
                        following = false
                        wantsPhoneTracking = true
                        phoneLocation.requestAccess()
                        followPhone()
                    } label: {
                        Image(systemName: camera.followsUserHeading ? "location.north.line.fill" : "location")
                            .frame(width: 44, height: 44)
                    }
                    .accessibilityLabel("Recenter and reorient using iPhone GPS")
                    .accessibilityValue(camera.followsUserHeading ? "Following iPhone heading" : "Not following")
                    .accessibilityIdentifier("reorientMap")
                }
                .font(.system(size: 18))
                .foregroundStyle(.white)
                .background(ArgosStyle.background.opacity(0.95), in: RoundedRectangle(cornerRadius: 12))
                .padding(.trailing, 16)
                .padding(.bottom, 28)
            }
            }
        }
        .background(ArgosStyle.background.ignoresSafeArea())
        .foregroundStyle(.white)
        .safeAreaInset(edge: .bottom, spacing: 0) { controls }
        .onAppear {
            isVisible = true
            if wantsPhoneTracking { followPhone() }
            else if following { recenter() }
        }
        .onDisappear {
            isVisible = false
            if let visibleCamera { camera = .camera(visibleCamera) }
        }
        .onChange(of: phoneLocation.authorization) { _, _ in
            if wantsPhoneTracking && isVisible { followPhone() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isVisible && wantsPhoneTracking { followPhone() }
            else if phase == .background, let visibleCamera { camera = .camera(visibleCamera) }
        }
        .alert("Allow iPhone location", isPresented: $showLocationSettings) {
            Button("Open Settings") {
                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
            }
            Button("Cancel", role: .cancel) { wantsPhoneTracking = false }
        } message: {
            Text("Enable location access for Argos to center Navigation on your iPhone and follow its compass heading.")
        }
        .onChange(of: tracker.source?.position?.timestamp) { _, _ in
            if following { recenter() }
        }
        .confirmationDialog("Finish this ride?", isPresented: $showFinish, titleVisibility: .visible) {
            Button("Finish ride") { tracker.finish() }
            Button("Cancel", role: .cancel) { }
        } message: {
            Text("Your final metrics will stay on this screen until you start another ride. Ride history is not saved.")
        }
    }

    private var controls: some View {
        HStack(spacing: 12) {
            if tracker.state == .recording {
                Button(tracker.catchingUp ? "Syncing…" : "Pause") { tracker.pause() }
                    .buttonStyle(ArgosButtonStyle())
                    .disabled(tracker.catchingUp)
                    .accessibilityIdentifier("pauseRide")
            } else {
                Button(tracker.state == .paused ? "Resume" : "Start") {
                    tracker.start()
                }
                .buttonStyle(ArgosButtonStyle())
                .accessibilityIdentifier("startRide")
            }
            if tracker.state == .paused {
                Button("Finish") { showFinish = true }
                    .buttonStyle(ArgosButtonStyle(secondary: true))
            }
        }
        .padding(.horizontal, 24)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .background(ArgosStyle.background.ignoresSafeArea(edges: .bottom))
    }

    private func followPhone() {
        guard wantsPhoneTracking else { return }
        guard phoneLocation.authorized else {
            if phoneLocation.authorization == .denied || phoneLocation.authorization == .restricted {
                if let visibleCamera { camera = .camera(visibleCamera) }
                showLocationSettings = true
            }
            return
        }
        let fallback = visibleCamera.map { MapCameraPosition.camera($0) } ?? camera
        camera = .userLocation(followsHeading: true, fallback: fallback)
    }

    private func recenter() {
        guard let coordinate = tracker.currentPoint(at: .now)?.coordinate else { return }
        camera = .region(MKCoordinateRegion(center: coordinate,
                          span: MKCoordinateSpan(latitudeDelta: 0.006, longitudeDelta: 0.006)))
    }

}

struct RideStatistics: View {
    let metrics: RideMetrics
    let currentSpeed: Double?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        VStack(spacing: 10) {
            HStack(spacing: 36) {
                metric("CURRENT SPEED", value: currentSpeed.map { String(format: "%.1f", $0) } ?? "—", unit: "km/h")
                metric("AVERAGE SPEED", value: metrics.averageKilometersPerHour.map { String(format: "%.1f", $0) } ?? "—", unit: "km/h")
            }
            Rectangle().fill(ArgosStyle.divider).frame(height: 1)
            HStack(spacing: 36) {
                metric("MOVING TIME", value: metrics.movingTime)
                metric("DISTANCE", value: String(format: "%.2f", metrics.distanceMeters / 1000), unit: "km")
            }
        }
        .overlay {
            Rectangle().fill(ArgosStyle.divider).frame(width: 1)
                .padding(.bottom, 7)
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 5)
        .background(ArgosStyle.background)
        .accessibilityIdentifier("rideStatistics")
    }

    private func metric(_ label: String, value: String, unit: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label)
                .font(.custom("JetBrainsMono-Regular", size: 10, relativeTo: .caption2))
                .foregroundStyle(ArgosStyle.secondary)
                .frame(minHeight: 14, alignment: .leading)
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(value).font(.system(size: typeSize.isAccessibilitySize ? 40 : 35, weight: .light))
                    .monospacedDigit()
                    .minimumScaleFactor(0.55)
                    .lineLimit(1)
                if let unit {
                    Text(unit).font(.system(size: 12))
                        .foregroundStyle(ArgosStyle.secondary)
                        .fixedSize()
                }
            }
            .frame(minHeight: 40, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label.localizedCapitalized)
        .accessibilityValue("\(value) \(unit ?? "")")
    }
}

#Preview("Riding layout · no authenticated session") {
    RidingView(tracker: PiRideTracker()).preferredColorScheme(.dark)
}
