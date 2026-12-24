import SwiftUI

struct SettingsView: View {
    @ObservedObject var tracker: PiRideTracker
    @ObservedObject var team: TeamModel
    @ObservedObject var webSensors: WebSensorSharing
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
                    Toggle("Share live sensors", isOn: $webSensors.isEnabled)
                        .disabled(!webSensors.isEnabled && webSensors.device(for: tracker.address) == nil)
                        .accessibilityIdentifier("shareWebSensors")
                } header: {
                    Text("Web dashboard")
                } footer: {
                    if webSensors.device(for: tracker.address) == nil {
                        Text("Sharing requires this account’s own Pi and a real iPhone.")
                    } else {
                        Text("Share UWB distance, rear radar target count and LoRa status while Argos is active, even outside a ride. This setting is saved for your Google account on this iPhone.")
                    }
                }

                RiderVoiceSettings()

                Section {
                    Button("Sign out", role: .destructive) {
                        webSensors.stop()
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

/// Spoken updates about the other rider during a ride.
private struct RiderVoiceSettings: View {
    @AppStorage(RideCommentator.enabledKey) private var enabled = false
    @AppStorage(RideCommentator.voiceKey) private var voice = RideCommentaryVoice.normal.rawValue

    var body: some View {
        Section {
            Toggle("Announce the other rider", isOn: $enabled)
                .accessibilityIdentifier("riderVoiceEnabled")
            Picker("Voice", selection: $voice) {
                ForEach(RideCommentaryVoice.allCases) { Text($0.title).tag($0.rawValue) }
            }
            .disabled(!enabled)
        } header: {
            Text("Rider voice")
        } footer: {
            Text("While recording, Argos says where the other rider is, how far and how fast, about every 30 seconds.")
        }
    }
}
