import SwiftUI

/// Owns the ride for the entire signed-in session, including while changing tabs.
struct MainTabView: View {
    @StateObject private var tracker: PiRideTracker
    @StateObject private var team = TeamModel()
    @Environment(\.scenePhase) private var phase
    @State private var selectedTab = initialTab
    let onSignOut: () -> Void

    init(userID: String? = nil, onSignOut: @escaping () -> Void) {
        _tracker = StateObject(wrappedValue: Self.makeTracker(userID: userID))
        self.onSignOut = onSignOut
    }

    private static func makeTracker(userID: String?) -> PiRideTracker {
        #if DEBUG
        if let configuration = PiSimulation.configuration {
            if ProcessInfo.processInfo.arguments.contains("--reset-simulated-ride") {
                PiSimulation.preferences.removePersistentDomain(forName: "com.argos.ride.simulation")
                try? PiSimulation.routeStore(userID: userID).clear()
            }
            return PiRideTracker(phone: SimulatedPhoneLocation(configuration: configuration),
                totalsStore: RideTotalsStore(userID: userID, defaults: PiSimulation.preferences),
                routeStore: PiSimulation.routeStore(userID: userID))
        }
        #endif
        return PiRideTracker(totalsStore: RideTotalsStore(userID: userID), routeStore: RideRouteStore(userID: userID))
    }

    private var preferences: UserDefaults {
        #if DEBUG
        if PiSimulation.configuration != nil { return PiSimulation.preferences }
        #endif
        return .standard
    }

    private static var initialTab: Int {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--pi-settings") { return 3 }
        if ProcessInfo.processInfo.arguments.contains("--metrics") { return 1 }
        return ProcessInfo.processInfo.arguments.contains("--telemetry") ? 2 : 0
        #else
        return 0
        #endif
    }

    var body: some View {
        TabView(selection: $selectedTab) {
            RidingView(tracker: tracker, team: team)
                .modifier(SimulationBanner())
                .tabItem { Label("Navigation", systemImage: "location.fill") }
                .tag(0)

            MetricsView(currentRide: RideTotals(metrics: tracker.metrics), allRides: tracker.allRides)
                .modifier(SimulationBanner())
                .tabItem { Label("Metrics", systemImage: "chart.bar.fill") }
                .tag(1)

            TelemetryView(tracker: tracker, team: team)
                .modifier(SimulationBanner())
                .tabItem { Label("Telemetry", systemImage: "waveform.path.ecg") }
                .tag(2)

            SettingsView(tracker: tracker, team: team, onSignOut: onSignOut)
                .modifier(SimulationBanner())
                .tabItem { Label("Settings", systemImage: "gearshape.fill") }
                .tag(3)
        }
        .defaultAppStorage(preferences)
        .tint(.white)
        .task { tracker.activateMap(); team.activate() }
        .onChange(of: tracker.address) { _, _ in team.changedPi() }
        .onChange(of: phase) { _, phase in
            if phase == .active { tracker.activateMap(); team.activate() }
            else if phase == .background { tracker.suspendMap(); team.suspend() }
        }
        .onDisappear { tracker.shutDown(); team.suspend() }
    }
}

private struct SimulationBanner: ViewModifier {
    @ViewBuilder
    func body(content: Content) -> some View {
        #if DEBUG
        if PiSimulation.configuration != nil {
            VStack(spacing: 0) {
                VStack(spacing: 2) {
                    Text("SIMULATED DATA · Ilsan Lake Park")
                        .font(.caption.bold())
                        .accessibilityIdentifier("simulationBanner")
                    HStack(spacing: 12) {
                        Link("© OpenStreetMap", destination: URL(string: "https://www.openstreetmap.org/copyright")!)
                        Link("OSRM / FOSSGIS", destination: URL(string: "https://map.project-osrm.org/about.html")!)
                        Link("Fix map", destination: URL(string: "https://www.openstreetmap.org/fixthemap")!)
                    }
                    .font(.caption2).tint(.black)
                }
                .frame(maxWidth: .infinity).padding(6)
                .foregroundStyle(.black).background(.orange)
                content
            }
        } else { content }
        #else
        content
        #endif
    }
}

#Preview("Signed-in tabs") {
    MainTabView(onSignOut: {}).preferredColorScheme(.dark)
}
