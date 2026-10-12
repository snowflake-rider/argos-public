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

extension PiFeedState {
    /// The range to the paired Pi from this Pi's phone feed, the only place UWB is sent.
    func teamUWB(at date: Date) -> TeamUWBRange? {
        guard let newest, let datagram = latest["uwb"],
              datagram.body["peer_address"] as? String == (datagram.device == "pi0805" ? "AA02" : "AA01"),
              let distance = datagram.body["distance_m"] as? Double,
              let received = datagram.body["received_at_ms"] as? Double, received.isFinite,
              received > 0, received <= newest.sentAtMs else { return nil }
        let age = (newest.sentAtMs - received) / 1000 + max(0, date.timeIntervalSince(newest.receivedAt))
        return TeamUWBRange(status: "live", distanceM: distance, sampleAgeS: age)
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
    let sharing = true
    @Published private(set) var configured = false
    @Published private(set) var connected = false
    @Published private(set) var members: [TeamMember] = []
    @Published private(set) var receivedAt = Date.distantPast
    @Published private(set) var message = "Connect your Pi."
    private var configuration: PiConfiguration?
    private var polling: Task<Void, Never>?
    private var generation = UUID()
    private let session = UUID().uuidString
    private var sequence = 0

    init(defaults: UserDefaults = .standard) {
        defaults.removeObject(forKey: "shareTeamGPS")
    }

    func activate() {
        guard polling == nil else { return }
        configuration = PiConfiguration.load()
        poll()
    }

    func suspend() {
        let config = configuration
        configuration = nil
        generation = UUID()
        polling?.cancel()
        polling = nil
        connected = false
        members = []
        if let config {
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
        // Assign sequence before launching so a late request cannot undo suspension.
        let initialBody = sharingBody(sharing)
        polling = Task { [weak self] in
            var first = true
            while !Task.isCancelled {
                guard let self, self.generation == current else { return }
                do {
                    let body = first ? initialBody : self.sharingBody(self.sharing)
                    let lease: Lease = try await client.post("v1/team", body: body)
                    guard lease.enabled else { throw PiConnectionError.response(409) }
                    let requestStarted = Date()
                    let snapshot: TeamSnapshot = try await client.get("v1/team")
                    try Task.checkCancellation()
                    guard self.generation == current else { return }
                    self.configured = snapshot.configured
                    self.connected = true
                    self.receivedAt = requestStarted
                    let feed = PiFeed.shared.state(device: PiFeed.device(for: configuration.address))?
                        .teamUWB(at: requestStarted)
                    self.members = !snapshot.enabled ? [] : snapshot.members.map { member in
                        var member = member
                        if member.uwb?.distance(receivedAt: requestStarted, now: requestStarted) == nil, let feed {
                            member.uwb = feed
                        }
                        return member
                    }
                    self.message = !snapshot.configured ? "GPS sharing unavailable on this Pi." :
                        snapshot.enabled ? "Sharing on" : "Starting GPS sharing…"
                } catch {
                    guard !Task.isCancelled, self.generation == current else { return }
                    self.connected = false
                    self.members = []
                    self.message = "Pi disconnected"
                }
                first = false
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }
}

struct GPSSharingSettings: View {
    @ObservedObject var team: TeamModel

    var body: some View {
        Group {
            Section("GPS sharing") {
                Label(team.message,
                      systemImage: team.connected && team.configured ? "location.fill" : "location.slash")
                    .foregroundStyle(team.connected && team.configured ? .green : .secondary)
            }
            Section("Team members") {
                if team.members.isEmpty {
                    Text("No riders connected").foregroundStyle(.secondary)
                } else {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        ForEach(team.members) { member in
                            TeamMemberRow(member: member, receivedAt: team.receivedAt, now: context.date)
                        }
                    }
                }
            }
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
