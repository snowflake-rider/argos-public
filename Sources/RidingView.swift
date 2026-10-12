import SwiftUI
import MapKit

struct RidingView: View {
    @ObservedObject var tracker: PiRideTracker
    @ObservedObject var team: TeamModel = TeamModel()
    @StateObject private var radar = RearRadarModel()
    @AppStorage("showRearRadar") private var showRearRadar = false
    @StateObject private var voice = VoiceCommandListener()
    @AppStorage("voiceCommands") private var voiceCommands = false
    @State private var camera: MapCameraPosition = .region(MKCoordinateRegion(
        center: CLLocationCoordinate2D(latitude: 37.5397, longitude: 126.8473),
        span: MKCoordinateSpan(latitudeDelta: 0.012, longitudeDelta: 0.012)))
    @Environment(\.scenePhase) private var scenePhase
    @State private var visibleCamera: MapCamera?
    @State private var isVisible = false
    @State private var wantsPhoneTracking = false
    @State private var showLocationSettings = false
    @State private var following = true
    @State private var showFinish = false
    @State private var framedSavedRoute = false

    private var isSimulated: Bool {
        #if DEBUG
        return PiSimulation.configuration != nil
        #else
        return false
        #endif
    }

    var body: some View {
        VStack(spacing: 0) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                // Finish returns the row to zero; the finished route stays on the map.
                RideStatistics(metrics: tracker.state == .finished ? RideMetrics() : tracker.metrics,
                               currentSpeed: tracker.currentSpeed(at: context.date))
            }
            TimelineView(.periodic(from: .now, by: 1)) { mapContext in
            MapReader { proxy in
            let riders = team.members.map {
                TeamMapRider(member: $0, localPi: tracker.currentPoint(at: mapContext.date)?.coordinate,
                             localPhone: tracker.currentPhoneLocation(at: mapContext.date)?.coordinate,
                             receivedAt: team.receivedAt, now: mapContext.date)
            }
            Map(position: $camera) {
                RecordedRouteMapContent(metrics: tracker.metrics, showsEnd: tracker.state != .recording)
                if isSimulated, let location = tracker.currentPhoneLocation(at: mapContext.date) {
                    Annotation("Simulated iPhone", coordinate: location.coordinate) {
                        Image(systemName: "location.north.fill")
                            .font(.title2).foregroundStyle(.cyan)
                            .rotationEffect(.degrees(location.course - (visibleCamera?.heading ?? 0)))
                            .accessibilityIdentifier("simulatedPhoneMarker")
                    }
                    .annotationTitles(.hidden)
                } else if !isSimulated && tracker.phoneAuthorized && isVisible && scenePhase == .active {
                    UserAnnotation()
                }
                ForEach(riders) { rider in
                    if let coordinate = rider.coordinate {
                        Annotation(rider.name, coordinate: coordinate) {
                            TeamMapMarker(rider: rider)
                        }
                        .annotationTitles(.hidden)
                    }
                }
                if let point = tracker.currentPoint(at: mapContext.date), let coordinate = point.coordinate {
                    Annotation("Pi GPS", coordinate: coordinate) {
                        Circle().fill(.purple).frame(width: 16, height: 16)
                            .overlay(Circle().stroke(.white, lineWidth: 3))
                            .padding(12).background(.purple.opacity(0.18), in: Circle())
                            .accessibilityLabel("Raspberry Pi GPS position")
                    }
                }
            }
            .mapStyle(.standard(elevation: .flat, emphasis: .muted, pointsOfInterest: .excludingAll, showsTraffic: false))
            .accessibilityIdentifier("rideMap")
            .mapControls { MapCompass() }
            .onMapCameraChange(frequency: .continuous) { context in
                visibleCamera = context.camera
                if camera.positionedByUser {
                    following = false
                    wantsPhoneTracking = false
                }
            }
            .coordinateSpace(name: "teamMapViewport")
            .overlay {
                TeamMapEdgeOverlay(riders: riders, proxy: proxy, camera: visibleCamera)
            }
            .overlay(alignment: .bottomTrailing) {
                HStack(spacing: 8) {
                    if !tracker.metrics.segments.isEmpty {
                        Button { showRoute() } label: {
                            Label("Route", systemImage: "map")
                                .font(.subheadline.weight(.semibold))
                                .padding(.horizontal, 10).frame(height: 44)
                        }
                        .accessibilityLabel("Show recorded route")
                        .accessibilityValue(String(format: "%.2f km recorded", tracker.metrics.distanceMeters / 1000))
                        .accessibilityIdentifier("showRecordedRoute")
                    }
                    Button { showRearRadar.toggle() } label: {
                        Image(systemName: "dot.radiowaves.left.and.right")
                            .foregroundStyle(showRearRadar ? Color.cyan : .white)
                            .frame(width: 44, height: 44)
                    }
                    .accessibilityLabel(showRearRadar ? "Hide rear radar" : "Show rear radar")
                    .accessibilityValue(showRearRadar ? "On" : "Off")
                    .accessibilityIdentifier("toggleRearRadar")

                    if VoiceCommandListener.isAvailable {
                        Button { voiceCommands.toggle() } label: {
                            Image(systemName: voiceCommands ? "mic.fill" : "mic.slash")
                                .foregroundStyle(voice.listening ? Color.cyan : .white)
                                .frame(width: 44, height: 44)
                        }
                        .accessibilityLabel(voiceCommands ? "Turn off voice commands" : "Turn on voice commands")
                        .accessibilityValue(voice.listening ? "Listening" : "Off")
                        .accessibilityIdentifier("toggleVoiceCommands")
                    }

                    Button {
                        following = false
                        wantsPhoneTracking = true
                        tracker.requestPhoneAccess()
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
            .overlay(alignment: .bottomLeading) {
                // Just above the Apple Maps mark: the UWB range, else the GPS distance.
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(riders) { rider in
                        if let distance = rider.distanceText {
                            Text(distance)
                                .font(.footnote.bold().monospacedDigit()).foregroundStyle(.orange)
                                .padding(.horizontal, 10).padding(.vertical, 6)
                                .background(ArgosStyle.background.opacity(0.95), in: Capsule())
                                .accessibilityLabel("\(rider.name) distance")
                                .accessibilityValue(rider.range == nil ? "From GPS" : "From UWB")
                                .accessibilityIdentifier("teamUWBRange-\(rider.id)")
                        }
                    }
                }
                .padding(.leading, 12)
                .padding(.bottom, 40)
                .allowsHitTesting(false)
            }
            .overlay(alignment: .topLeading) {
                navigationOverlays
            }
            }
            }
        }
        .background(ArgosStyle.background.ignoresSafeArea())
        .foregroundStyle(.white)
        .safeAreaInset(edge: .bottom, spacing: 0) { controls }
        .onAppear {
            isVisible = true
            #if DEBUG
            if isSimulated { showRearRadar = true }
            #endif
            updateRadar()
            voice.onCommand = { perform($0) }
            updateVoice()
            tracker.requestPhoneAccess()
            if !framedSavedRoute && !tracker.metrics.segments.isEmpty && tracker.state != .recording {
                showRoute()
                framedSavedRoute = true
            } else if wantsPhoneTracking { followPhone() }
            else if following { recenter() }
        }
        .onDisappear {
            isVisible = false
            radar.stop()
            voice.stop()
            if let visibleCamera { camera = .camera(visibleCamera) }
        }
        .onChange(of: tracker.authorization) { _, _ in
            if wantsPhoneTracking && isVisible { followPhone() }
        }
        .onChange(of: scenePhase) { _, phase in
            updateRadar()
            updateVoice()
            if phase == .active && isVisible && wantsPhoneTracking { followPhone() }
            else if phase == .background, let visibleCamera { camera = .camera(visibleCamera) }
        }
        .onChange(of: showRearRadar) { _, _ in updateRadar() }
        .onChange(of: voiceCommands) { _, _ in updateVoice() }
        .onChange(of: tracker.address) { _, _ in
            radar.stop()
            updateRadar()
        }
        .alert("Allow iPhone location", isPresented: $showLocationSettings) {
            Button("Open Settings") {
                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
            }
            Button("Cancel", role: .cancel) { wantsPhoneTracking = false }
        } message: {
            Text("Enable location access for Argos to record your ride using iPhone GPS and follow your location and compass heading.")
        }
        .onChange(of: tracker.phoneLocation?.timestamp) { _, _ in
            if following { recenter() }
        }
        .onChange(of: tracker.state) { _, state in
            if state == .finished { showRoute() }
            if state == .recording {
                following = true
                wantsPhoneTracking = false
                recenter()
            }
        }
        .confirmationDialog("Finish this ride?", isPresented: $showFinish, titleVisibility: .visible) {
            Button("Finish ride") { tracker.finish() }
            Button("Cancel", role: .cancel) { }
        }
    }

    private var navigationOverlays: some View {
        GeometryReader { geometry in
            let shortMap = geometry.size.height < 240
            let availableHeight = shortMap ? geometry.size.height - 24 : max(96, geometry.size.height - 156)
            let side = min(176, geometry.size.width * 0.45, max(44, availableHeight))
            let layout = shortMap
                ? AnyLayout(HStackLayout(alignment: .top, spacing: 8))
                : AnyLayout(VStackLayout(alignment: .trailing, spacing: 8))
            layout {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    Text(tracker.status(at: context.date))
                        .font(.footnote)
                        .lineLimit(2)
                        .padding(8)
                        .background(ArgosStyle.background.opacity(0.95), in: RoundedRectangle(cornerRadius: 10))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.trailing, shortMap ? 0 : 48)
                }
                .frame(width: shortMap ? min(280, geometry.size.width * 0.4) : nil, alignment: .leading)
                if let notice = voice.notice {
                    Text(notice)
                        .font(.footnote)
                        .padding(8)
                        .background(ArgosStyle.background.opacity(0.95), in: RoundedRectangle(cornerRadius: 10))
                        .accessibilityIdentifier("voiceCommandNotice")
                }
                FloatingRearRadar(radar: radar, isVisible: showRearRadar, preferredSide: side)
            }
            .padding(12)
            .padding(.bottom, shortMap ? 0 : 72)
            .padding(.trailing, shortMap ? 116 : 0)
        }
    }

    private func updateVoice() {
        if voiceCommands && isVisible && scenePhase == .active { voice.start() }
        else { voice.stop() }
    }

    /// Spoken commands follow the same paths as the buttons; Finish still asks for confirmation.
    private func perform(_ command: VoiceCommand) {
        if command == .weather {
            Task {
                do {
                    let reading = try await RoomEnvironmentClient.latest()
                    voice.announce(reading?.summary ?? "No STM32 reading in the last day.")
                } catch {
                    voice.announce(error.localizedDescription)
                }
            }
            return
        }
        guard !tracker.sessionBusy else { return }
        switch command {
        case .start: startRide()
        case .pause: tracker.pause()
        case .finish:
            if tracker.state == .recording || tracker.state == .paused { showFinish = true }
        case .weather: break
        }
    }

    private func startRide() {
        tracker.start()
        if tracker.authorization == .denied || tracker.authorization == .restricted {
            showLocationSettings = true
        }
    }

    private func updateRadar() {
        if showRearRadar && isVisible && scenePhase == .active { radar.start() }
        else { radar.stop() }
    }

    private var controls: some View {
        HStack(spacing: 12) {
            if tracker.state == .recording {
                Button("Pause") { tracker.pause() }
                    .buttonStyle(ArgosButtonStyle())
                    .accessibilityIdentifier("pauseRide")
            } else {
                Button(tracker.state == .paused ? "Resume" : "Start") { startRide() }
                .buttonStyle(ArgosButtonStyle())
                .accessibilityIdentifier("startRide")
            }
            if tracker.state == .paused || tracker.state == .recording {
                Button("Finish") { showFinish = true }
                    .buttonStyle(ArgosButtonStyle(secondary: true))
            }
        }
        .disabled(tracker.sessionBusy)
        .padding(.horizontal, 24)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .background(ArgosStyle.background.ignoresSafeArea(edges: .bottom))
    }

    private func followPhone() {
        guard wantsPhoneTracking else { return }
        if isSimulated, let location = tracker.currentPhoneLocation(at: .now) {
            following = true
            camera = .camera(MapCamera(centerCoordinate: location.coordinate, distance: 700,
                                       heading: location.course, pitch: 0))
            return
        }
        guard tracker.phoneAuthorized else {
            if tracker.authorization == .denied || tracker.authorization == .restricted {
                if let visibleCamera { camera = .camera(visibleCamera) }
                showLocationSettings = true
            }
            return
        }
        let fallback = visibleCamera.map { MapCameraPosition.camera($0) } ?? camera
        camera = .userLocation(followsHeading: true, fallback: fallback)
    }

    private func recenter() {
        if isSimulated && wantsPhoneTracking { followPhone(); return }
        guard let coordinate = tracker.currentPhoneLocation(at: .now)?.coordinate else { return }
        camera = .region(MKCoordinateRegion(center: coordinate,
                          span: MKCoordinateSpan(latitudeDelta: 0.006, longitudeDelta: 0.006)))
    }

    private func showRoute() {
        guard let bounds = RideRouteGeometry.bounds(for: tracker.metrics.segments) else { return }
        following = false
        wantsPhoneTracking = false
        camera = .rect(bounds)
    }
}

struct RecordedRouteMapContent: MapContent {
    let metrics: RideMetrics
    let showsEnd: Bool

    var body: some MapContent {
        ForEach(Array(metrics.segments.enumerated()), id: \.offset) { _, segment in
            if segment.count > 1 {
                MapPolyline(coordinates: segment)
                    .stroke(.black.opacity(0.8), style: StrokeStyle(lineWidth: 10, lineCap: .round, lineJoin: .round))
                MapPolyline(coordinates: segment)
                    .stroke(.cyan, style: StrokeStyle(lineWidth: 6, lineCap: .round, lineJoin: .round))
            }
        }
        if let start = metrics.segments.first?.first {
            Annotation("Ride start", coordinate: start, anchor: .bottomTrailing) {
                Image(systemName: "flag.fill")
                    .font(.caption.bold()).foregroundStyle(.white)
                    .padding(8).background(.green, in: Circle())
                    .overlay(Circle().stroke(.white, lineWidth: 2))
                    .shadow(radius: 3)
                    .accessibilityLabel("Recorded route start")
                    .accessibilityIdentifier("recordedRouteStart")
            }
            .annotationTitles(.hidden)
        }
        if showsEnd, let end = metrics.segments.last?.last {
            Annotation("Ride end", coordinate: end, anchor: .bottomLeading) {
                Image(systemName: "flag.checkered")
                    .font(.caption.bold()).foregroundStyle(.white)
                    .padding(8).background(.black, in: Circle())
                    .overlay(Circle().stroke(.white, lineWidth: 2))
                    .shadow(radius: 3)
                    .accessibilityLabel("Recorded route end")
                    .accessibilityIdentifier("recordedRouteEnd")
            }
            .annotationTitles(.hidden)
        }
    }
}

struct RideStatistics: View {
    let metrics: RideMetrics
    let currentSpeed: Double?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        HStack(spacing: 12) {
            metric("SPEED", value: currentSpeed.map { String(format: "%.1f", $0) } ?? "—", unit: "km/h")
            metric("DISTANCE", value: String(format: "%.2f", metrics.distanceMeters / 1000), unit: "km")
            metric("MOVING TIME", value: metrics.movingTime)
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 10)
        .background(ArgosStyle.background)
        .accessibilityIdentifier("rideStatistics")
    }

    private func metric(_ label: String, value: String, unit: String? = nil) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label)
                .font(.custom("JetBrainsMono-Regular", size: 10, relativeTo: .caption2))
                .foregroundStyle(ArgosStyle.secondary)
                .frame(minHeight: 14, alignment: .leading)
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(value).font(.system(size: typeSize.isAccessibilitySize ? 34 : 26, weight: .medium))
                    .monospacedDigit()
                    .minimumScaleFactor(0.55)
                    .lineLimit(1)
                if let unit {
                    Text(unit).font(.system(size: 12))
                        .foregroundStyle(ArgosStyle.secondary)
                        .fixedSize()
                }
            }
            .frame(minHeight: 32, alignment: .leading)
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
