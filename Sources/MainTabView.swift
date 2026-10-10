import SwiftUI

/// Owns the ride for the entire signed-in session, including while changing tabs.
struct MainTabView: View {
    @StateObject private var tracker = PiRideTracker()
    @StateObject private var team = TeamModel()
    @Environment(\.scenePhase) private var phase
    @State private var selectedTab = initialTab
    let onSignOut: () -> Void

    private static var initialTab: Int {
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("--pi-settings") { return 4 }
        return ProcessInfo.processInfo.arguments.contains("--camera-stream") ? 2 : 0
        #else
        return 0
        #endif
    }

    var body: some View {
        TabView(selection: $selectedTab) {
            TeamView(team: team)
                .tabItem { Label("Team", systemImage: "person.2.fill") }
                .tag(0)

            RidingView(tracker: tracker, team: team)
                .tabItem { Label("Navigation", systemImage: "location.fill") }
                .tag(1)

            OpticsView()
                .tabItem { Label("Optics", systemImage: "eye.fill") }
                .tag(2)

            MetricsView()
                .tabItem { Label("Metrics", systemImage: "chart.bar.fill") }
                .tag(3)

            SettingsView(tracker: tracker, onSignOut: onSignOut)
                .tabItem { Label("Settings", systemImage: "gearshape.fill") }
                .tag(4)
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
