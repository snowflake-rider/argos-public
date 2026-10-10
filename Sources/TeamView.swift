import SwiftUI
import CoreLocation

struct TeamUWBRange: Decodable {
    let status: String
    let distanceM: Double?
    let sampleAgeS: Double?

    func distance(receivedAt: Date, now: Date) -> Double? {
        guard status == "live", let distanceM, distanceM.isFinite, distanceM >= 0,
              let sampleAgeS, sampleAgeS.isFinite, sampleAgeS >= 0,
              sampleAgeS + max(0, now.timeIntervalSince(receivedAt)) <= 8 else { return nil }
        return distanceM
    }
}

struct TeamMember: Decodable, Identifiable {
    struct Position: Decodable { let lat: Double; let lon: Double }
    let id: String
    let name: String
    let status: String
    let position: Position?
    let sampleAgeS: Double?
    var uwb: TeamUWBRange? = nil

    func coordinate(receivedAt: Date, now: Date) -> CLLocationCoordinate2D? {
        guard status == "live", let p = position, let age = sampleAgeS,
              age.isFinite, age >= 0, age + max(0, now.timeIntervalSince(receivedAt)) <= 3,
              p.lat.isFinite, p.lon.isFinite, (-90...90).contains(p.lat), (-180...180).contains(p.lon)
        else { return nil }
        return .init(latitude: p.lat, longitude: p.lon)
    }

    func distanceText(receivedAt: Date, now: Date) -> String {
        guard let distance = uwb?.distance(receivedAt: receivedAt, now: now) else { return "No recent UWB data" }
        return String(format: "UWB · %.1f m", distance)
    }

    func locationStatus(receivedAt: Date, now: Date) -> String {
        if coordinate(receivedAt: receivedAt, now: now) != nil { return "GPS on map" }
        switch status {
        case "not_sharing": return "GPS sharing off"
        case "live", "waiting_for_gps": return "Waiting for GPS"
        default: return "GPS unavailable"
        }
    }
}

struct TeamSnapshot: Decodable {
    let configured: Bool
    let enabled: Bool
    let members: [TeamMember]
}

@MainActor
final class TeamModel: ObservableObject {
    @Published private(set) var sharing = false
    @Published private(set) var configured = false
    @Published private(set) var connected = false
    @Published private(set) var members: [TeamMember] = []
    @Published private(set) var receivedAt = Date.distantPast
    @Published private(set) var message = "Connect your Pi in Settings."
    private var configuration: PiConfiguration?
    private var polling: Task<Void, Never>?
    private var generation = UUID()
    private let session = UUID().uuidString
    private var sequence = 0

    func activate() {
        guard polling == nil else { return }
        configuration = PiConfiguration.load()
        poll()
    }

    func setSharing(_ enabled: Bool) {
        sharing = enabled
        connected = false
        message = enabled ? "Starting GPS sharing…" : "Stopping GPS sharing…"
        members = []
        poll()
    }

    func suspend() {
        let config = configuration
        let wasSharing = sharing
        generation = UUID()
        polling?.cancel()
        polling = nil
        sharing = false
        connected = false
        members = []
        if wasSharing, let config {
            let body = sharingBody(false)
            Task { let _: Lease? = try? await PiClient(configuration: config).post("v1/team", body: body) }
        }
    }

    func changedPi() {
        suspend()
        configured = false
        configuration = nil
        activate()
    }

    private struct Lease: Decodable { let enabled: Bool }

    private func sharingBody(_ enabled: Bool) -> Data {
        sequence += 1
        return try! JSONSerialization.data(withJSONObject: ["enabled": enabled, "session": session, "sequence": sequence])
    }

    private func poll() {
        generation = UUID()
        let current = generation
        polling?.cancel()
        guard let configuration else { return }
        let client = PiClient(configuration: configuration)
        // Assign sequence before launching: late network requests cannot undo an off.
        let desired = sharing
        let initialBody = sharingBody(desired)
        polling = Task { [weak self] in
            var first = true
            while !Task.isCancelled {
                guard let self, self.generation == current else { return }
                do {
                    if desired || self.configured {
                        let body = first ? initialBody : self.sharingBody(desired)
                        let lease: Lease = try await client.post("v1/team", body: body)
                        guard lease.enabled == desired else { throw PiConnectionError.response(409) }
                    }
                    let requestStarted = Date()
                    let snapshot: TeamSnapshot = try await client.get("v1/team")
                    try Task.checkCancellation()
                    guard self.generation == current else { return }
                    self.configured = snapshot.configured
                    self.connected = true
                    self.receivedAt = requestStarted
                    self.members = desired && snapshot.enabled ? snapshot.members : []
                    self.message = !snapshot.configured ? "Team pairing is not configured on this Pi." :
                        desired ? "Sharing Pi GPS with your team over Tailscale." : "Your location is not being shared with the team."
                } catch {
                    guard !Task.isCancelled, self.generation == current else { return }
                    self.connected = false
                    self.members = []
                    self.message = desired ? "Connection lost. Sharing expires within 15 seconds unless reconnected." :
                        "Pi unavailable. Any previous sharing expires within 15 seconds."
                }
                first = false
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }
}

struct TeamView: View {
    @ObservedObject var team: TeamModel

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Toggle("Share my GPS", isOn: Binding(get: { team.sharing }, set: team.setSharing))
                        .tint(.green)
                        .disabled(!team.sharing && (!team.connected || !team.configured))
                        .accessibilityIdentifier("shareTeamGPS")
                    Label(team.sharing ? (team.connected ? "Sharing on" : "Reconnecting…") : "Sharing off",
                          systemImage: team.sharing && team.connected ? "location.fill" : "location.slash")
                        .foregroundStyle(team.sharing && team.connected ? .green : .secondary)
                    Text(team.message).font(.footnote).foregroundStyle(.secondary)
                } header: { Text("GPS sharing") } footer: {
                    Text("Both riders must turn sharing on to appear on Navigation. Sharing turns off when Argos leaves the foreground. UWB remains the distance sensor; GPS travels over Tailscale.")
                }
                Section("Team members") {
                    if !team.sharing {
                        Text("Turn on sharing to see your team.").foregroundStyle(.secondary)
                    } else if team.members.isEmpty {
                        Text("Waiting for your Pi…").foregroundStyle(.secondary)
                    } else {
                        TimelineView(.periodic(from: .now, by: 1)) { context in
                            ForEach(team.members) { member in
                                TeamMemberRow(member: member, receivedAt: team.receivedAt, now: context.date)
                            }
                        }
                    }
                }
            }
            .navigationTitle("Team")
            .scrollContentBackground(.hidden)
            .background(ArgosStyle.background)
        }
    }

}

/// Independent GPS and UWB states: a missing fix never hides a valid range.
struct TeamMemberRow: View {
    let member: TeamMember
    let receivedAt: Date
    let now: Date

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Label(member.name, systemImage: "person.circle.fill")
                .font(.subheadline.bold()).foregroundStyle(.cyan)
            Text(member.distanceText(receivedAt: receivedAt, now: now))
                .font(.subheadline.monospacedDigit()).foregroundStyle(.white)
                .accessibilityIdentifier("teamDistance-\(member.id)")
            HStack(spacing: 8) {
                Text(member.locationStatus(receivedAt: receivedAt, now: now))
                if member.uwb?.distance(receivedAt: receivedAt, now: now) != nil,
                   let age = member.uwb?.sampleAgeS {
                    Text("\(Int(age + max(0, now.timeIntervalSince(receivedAt))))s ago")
                }
            }
            .font(.caption).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
