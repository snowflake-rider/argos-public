import SwiftUI

/// Owns the ride for the entire signed-in session, including while changing tabs.
struct MainTabView: View {
    @StateObject private var tracker: PiRideTracker
    @StateObject private var team = TeamModel()
    @Environment(\.scenePhase) private var phase
    @State private var selectedTab = initialTab
    let onSignOut: () -> Void

    init(userID: String? = nil, onSignOut: @escaping () -> Void) {
        _tracker = StateObject(wrappedValue: PiRideTracker(totalsStore: RideTotalsStore(userID: userID)))
        self.onSignOut = onSignOut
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
                .tabItem { Label("Navigation", systemImage: "location.fill") }
                .tag(0)

            MetricsView(currentRide: RideTotals(metrics: tracker.metrics), allRides: tracker.allRides)
                .tabItem { Label("Metrics", systemImage: "chart.bar.fill") }
                .tag(1)

            TelemetryView(tracker: tracker, team: team)
                .tabItem { Label("Telemetry", systemImage: "waveform.path.ecg") }
                .tag(2)

            SettingsView(tracker: tracker, team: team, onSignOut: onSignOut)
                .tabItem { Label("Settings", systemImage: "gearshape.fill") }
                .tag(3)
        }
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

#Preview("Signed-in tabs") {
    MainTabView(onSignOut: {}).preferredColorScheme(.dark)
}
