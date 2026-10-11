import SwiftUI

struct SettingsView: View {
    @ObservedObject var tracker: PiRideTracker
    @ObservedObject var team: TeamModel
    let onSignOut: () -> Void

    private var rideInProgress: Bool {
        tracker.state == .recording || tracker.state == .paused
    }

    var body: some View {
        NavigationStack {
            Form {
                GPSSharingSettings(team: team)

                PiConnectionControls(tracker: tracker)
                    #if DEBUG
                    .disabled(PiSimulation.configuration != nil)
                    #endif

                Section {
                    Button("Sign out", role: .destructive) {
                        tracker.shutDown()
                        onSignOut()
                    }
                    .disabled(rideInProgress)
                    .accessibilityIdentifier("signOut")
                } header: {
                    Text("Account")
                } footer: {
                    if rideInProgress {
                        Text("Finish your ride in Navigation before changing the Pi connection or signing out.")
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .background(ArgosStyle.background)
            .navigationTitle("Settings")
        }
    }
}
