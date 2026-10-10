import SwiftUI

struct PiConnectionView: View {
    @ObservedObject var tracker: PiRideTracker
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form { PiConnectionControls(tracker: tracker) }
                .navigationTitle("Pi connection")
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                }
        }
    }
}

struct PiConnectionControls: View {
    @ObservedObject var tracker: PiRideTracker
    @State private var host = ""
    @State private var token = ""
    @State private var checking = false
    @State private var error: String?
    @State private var attempt = UUID()
    @State private var connectionTask: Task<Void, Never>?

    private var address: String? { try? PiSelection.address(magicDNS: host) }
    private var rideInProgress: Bool { tracker.state == .recording || tracker.state == .paused }
    private var connected: Bool {
        tracker.connected && address == tracker.address && error == nil && !checking
            && token.trimmingCharacters(in: .whitespacesAndNewlines) == address.map { PiConfiguration.token(for: $0) }
    }

    var body: some View {
        Section {
            TextField("MagicDNS, IPv4 or IPv6", text: $host)
                .keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                .accessibilityIdentifier("piAddress")
                .disabled(rideInProgress)
            SecureField("Pi API token", text: $token)
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .accessibilityIdentifier("piToken")
                .disabled(rideInProgress)
            Button {
                connectionTask?.cancel()
                let candidateHost = host
                let candidateToken = token
                let currentAttempt = UUID()
                attempt = currentAttempt
                checking = true
                error = nil
                connectionTask = Task { @MainActor in
                    defer { if attempt == currentAttempt { checking = false } }
                    do {
                        try Task.checkCancellation()
                        let address = try PiSelection.address(magicDNS: candidateHost)
                        try await tracker.connect(address: address, token: candidateToken)
                    } catch is CancellationError {
                    } catch { if attempt == currentAttempt { self.error = error.localizedDescription } }
                }
            } label: {
                HStack {
                    if checking { ProgressView() }
                    Text(checking ? "Connecting…" : "Connect Pi")
                }
            }
            .disabled(checking || rideInProgress || host.isEmpty || token.isEmpty)
            .accessibilityIdentifier("connectPi")

            HStack(spacing: 8) {
                Circle().fill(connected ? Color.green : checking ? Color.orange : Color.gray)
                    .frame(width: 10, height: 10)
                    .accessibilityHidden(true)
                Text(connected ? "Pi connected" : checking ? "Checking connection…" : "Pi not connected")
            }
            .accessibilityIdentifier("piConnectionStatus")
            if let error { Text(error).font(.footnote).foregroundStyle(.red) }
            if connected {
                Text(tracker.status(at: .now)).font(.footnote).foregroundStyle(.secondary)
            }
        } header: { Text("Raspberry Pi") }
        footer: {
            Text("Enter a name such as pi2304.example-tailnet.ts.net, or copy the Pi’s Tailscale IP address. Keep Tailscale connected. Green confirms access to the Pi; GPS and camera feeds may still be unavailable. This Pi is used for GPS, rear radar and camera, and saved for your Google account.")
        }
        .onAppear {
            let config = PiConfiguration.load()
            host = URLComponents(string: config.address)?.host ?? ""
            token = config.token
        }
        .onChange(of: host) { _, _ in
            attempt = UUID()
            connectionTask?.cancel()
            checking = false
            error = nil
            token = address.map { PiConfiguration.token(for: $0) } ?? ""
        }
        .onChange(of: token) { _, _ in
            attempt = UUID()
            connectionTask?.cancel()
            checking = false
            error = nil
        }
        .onDisappear { connectionTask?.cancel() }
    }
}
