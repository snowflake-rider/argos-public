import SwiftUI
import CoreLocation
import GoogleSignIn

struct TeamUWBRange: Decodable {
    let status: String
    let distanceM: Double?
    let sampleAgeS: Double?

    func distance(receivedAt: Date, now: Date) -> Double? {
        guard status == "live", let distanceM, distanceM.isFinite, distanceM >= 0,
              let sampleAgeS, sampleAgeS.isFinite, sampleAgeS >= 0,
              now >= receivedAt, sampleAgeS + now.timeIntervalSince(receivedAt) <= 8 else { return nil }
        return distanceM
    }
}

extension PiFeedState {
    /// The range to the paired Pi from this Pi's phone feed, the only place UWB is sent.
    func teamUWB(at date: Date) -> TeamUWBRange? {
        // The newest packet can belong to another sensor on the corrected clock.
        guard let datagram = latest["uwb"], date >= datagram.receivedAt,
              let reading = reading(.uwb), date >= reading.arrivedAt,
              case let .uwb(distance) = reading.measurement else { return nil }
        return TeamUWBRange(status: "live", distanceM: distance, sampleAgeS: reading.age(at: date))
    }

    /// The other rider's position as this Pi heard it over LoRa. The link is
    /// one-way, so only rider 2's Pi has one. It needs no internet, unlike the
    /// Pi-to-Pi and Mac API positions.
    func teamLoRa(at date: Date) -> TeamMember? {
        guard let newest, date >= newest.receivedAt,
              let datagram = latest["lora"], date >= datagram.receivedAt,
              let rider = Rider.with(device: datagram.device),
              datagram.body["connected"] as? Bool == true, datagram.body["fix_valid"] as? Bool == true,
              let lat = datagram.body["latitude"] as? Double, let lon = datagram.body["longitude"] as? Double,
              let fix = datagram.body["fix_at_ms"] as? Double, let ageMs = datagram.ageMs(of: fix, at: newest)
        else { return nil }
        let peer = Rider.all.first { $0.id != rider.id }?.id ?? 0
        let age = ageMs / 1000 + date.timeIntervalSince(newest.receivedAt)
        return TeamMember(id: "rider\(peer)", name: "Rider \(peer)", status: "live",
                          position: .init(lat: lat, lon: lon), sampleAgeS: age, positionLimit: 15)
    }
}

struct TeamMember: Decodable, Identifiable {
    struct Position: Decodable { let lat: Double; let lon: Double }
    let id: String
    let name: String
    var status: String
    var position: Position?
    var sampleAgeS: Double?
    var uwb: TeamUWBRange? = nil
    /// Oldest position shown: 3 s from the paired Pi, 15 s from the Mac API.
    var positionLimit = 3.0

    enum CodingKeys: String, CodingKey { case id, name, status, position, sampleAgeS, uwb }

    func coordinate(receivedAt: Date, now: Date) -> CLLocationCoordinate2D? {
        guard status == "live", let p = position, let age = sampleAgeS,
              age.isFinite, age >= 0, now >= receivedAt, age + now.timeIntervalSince(receivedAt) <= positionLimit,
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

/// The other riders' newest fix from the Mac API (`GET /v1/team`): the Pi or the
/// paired iPhone, whichever is newer. It fills in when the Pi-to-Pi position is missing.
@MainActor
struct CentralTeamClient {
    var api: MacAPI

    init(session: RideSessionClient) { api = session.api }

    private struct Reply: Decodable {
        struct Member: Decodable { let id: String, name: String, position: TeamMember.Position?, sampleAgeS: Double? }
        let members: [Member]
    }

    /// nil on any failure: the last answer simply ages out.
    func members() async -> [TeamMember]? {
        guard let data = try? await api.get("v1/team", timeout: 8) else { return nil }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return (try? decoder.decode(Reply.self, from: data))?.members.map {
            TeamMember(id: $0.id, name: $0.name, status: $0.position == nil ? "waiting_for_gps" : "live",
                       position: $0.position, sampleAgeS: $0.sampleAgeS, positionLimit: 15)
        }
    }
}

@MainActor
final class TeamModel: ObservableObject {
    @Published private(set) var configured = false
    @Published private(set) var connected = false
    @Published private(set) var members: [TeamMember] = []
    @Published private(set) var receivedAt = Date.distantPast
    @Published private(set) var message = "Connect your Pi."
    private var piClient: PiClient?
    private var polling: Task<Void, Never>?
    private var centralPolling: Task<Void, Never>?
    private var piMembers: [TeamMember] = []
    private var piAt = Date.distantPast
    private var centralMembers: [TeamMember] = []
    private var centralAt = Date.distantPast
    private var generation = UUID()
    private let session = UUID().uuidString
    private var sequence = 0

    func activate(client: PiClient = PiClient(configuration: .load())) {
        pollCentral()
        guard polling == nil else { return }
        piClient = client
        poll()
    }

    /// Pi members keep their name and UWB; a Mac API position fills in only where the Pi has none.
    static func merge(pi: [TeamMember], piAt: Date, central: [TeamMember], centralAt: Date,
                      now: Date) -> [TeamMember] {
        func rebased(_ member: TeamMember, _ receivedAt: Date) -> TeamMember {
            var member = member
            let waited = now.timeIntervalSince(receivedAt)
            guard waited >= 0 else {
                member.sampleAgeS = nil
                member.uwb = nil
                return member
            }
            member.sampleAgeS = member.sampleAgeS.map { $0 + waited }
            if let uwb = member.uwb {
                member.uwb = TeamUWBRange(status: uwb.status, distanceM: uwb.distanceM,
                                          sampleAgeS: uwb.sampleAgeS.map { $0 + waited })
            }
            return member
        }
        var members = pi.map { rebased($0, piAt) }
        for other in central.map({ rebased($0, centralAt) }) where other.coordinate(receivedAt: now, now: now) != nil {
            guard let index = members.firstIndex(where: { $0.id == other.id }) else {
                members.append(other)
                continue
            }
            if members[index].coordinate(receivedAt: now, now: now) == nil {
                members[index].status = other.status
                members[index].position = other.position
                members[index].sampleAgeS = other.sampleAgeS
                members[index].positionLimit = other.positionLimit
            }
        }
        return members
    }

    /// The LoRa position fills in last: only where neither the Pi nor the Mac API
    /// has a position, and as the only member when neither answers at all.
    static func withLoRa(_ members: [TeamMember], lora: TeamMember?, now: Date) -> [TeamMember] {
        guard let lora, lora.coordinate(receivedAt: now, now: now) != nil else { return members }
        if members.isEmpty { return [lora] }
        guard members.count == 1, members[0].coordinate(receivedAt: now, now: now) == nil else { return members }
        var members = members
        members[0].status = lora.status
        members[0].position = lora.position
        members[0].sampleAgeS = lora.sampleAgeS
        members[0].positionLimit = lora.positionLimit
        return members
    }

    private func publish() {
        let now = Date()
        let state = PiFeed.shared.state(device: PiFeed.device(for: piClient?.configuration.address ?? ""))
        let feed = state?.teamUWB(at: now)
        let merged = Self.merge(pi: piMembers, piAt: piAt, central: centralMembers, centralAt: centralAt, now: now)
        members = Self.withLoRa(merged, lora: state?.teamLoRa(at: now), now: now)
            .map { member in
                var member = member
                if member.uwb?.distance(receivedAt: now, now: now) == nil, let feed { member.uwb = feed }
                return member
            }
        receivedAt = now
    }

    private func pollCentral() {
        guard centralPolling == nil else { return }
        let client = CentralTeamClient(session: RideSessionClient(userID: GIDSignIn.sharedInstance.currentUser?.userID))
        centralPolling = Task { [weak self] in
            while !Task.isCancelled {
                let started = Date()
                let found = await client.members()
                guard let self, !Task.isCancelled else { return }
                if let found {
                    self.centralMembers = found
                    self.centralAt = started
                }
                // Also without an answer: the LoRa position arrives over the Pi's
                // feed and must show while the Mac API and the Pi API are unreachable.
                self.publish()
                do { try await Task.sleep(for: .seconds(3)) } catch { return }
            }
        }
    }

    /// Stop locally now. Owners of a short-lived transport can wait for the lease release.
    @discardableResult
    func suspend() -> Task<Void, Never>? {
        let client = piClient
        piClient = nil
        generation = UUID()
        polling?.cancel()
        polling = nil
        centralPolling?.cancel()
        centralPolling = nil
        piMembers = []
        centralMembers = []
        connected = false
        members = []
        guard let client else { return nil }
        let body = sharingBody(false)
        return Task { let _: Lease? = try? await client.post("v1/team", body: body) }
    }

    func changedPi(client: PiClient = PiClient(configuration: .load())) {
        suspend()
        configured = false
        activate(client: client)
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
        guard let client = piClient else { return }
        // Assign sequence before launching so a late request cannot undo suspension.
        let initialBody = sharingBody(true)
        polling = Task { [weak self] in
            var first = true
            while !Task.isCancelled {
                guard let self, self.generation == current else { return }
                do {
                    let body = first ? initialBody : self.sharingBody(true)
                    let lease: Lease = try await client.post("v1/team", body: body)
                    try Task.checkCancellation()
                    guard lease.enabled else { throw PiConnectionError.response(409) }
                    let requestStarted = Date()
                    let snapshot: TeamSnapshot = try await client.get("v1/team")
                    try Task.checkCancellation()
                    guard self.generation == current else { return }
                    self.configured = snapshot.configured
                    self.connected = true
                    self.piMembers = snapshot.enabled ? snapshot.members : []
                    self.piAt = requestStarted
                    self.publish()
                    self.message = !snapshot.configured ? "GPS sharing unavailable on this Pi." :
                        snapshot.enabled ? "Sharing on" : "Starting GPS sharing…"
                } catch {
                    guard !Task.isCancelled, self.generation == current else { return }
                    self.connected = false
                    self.piMembers = []
                    self.publish()
                    if case PiConnectionError.unauthorized = error {
                        self.message = "Team access denied. Check the Pi API token."
                    } else {
                        self.message = "Pi team service unavailable"
                    }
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
            Section {
                Label(team.message,
                      systemImage: team.connected && team.configured ? "location.fill" : "location.slash")
                    .foregroundStyle(team.connected && team.configured ? .green : .secondary)
            } header: {
                Text("Pi team access")
            } footer: {
                Text("With location access, this iPhone shares your position with your teammate through the Argos server. Outside a ride, including while paused, it sends a fresh position up to once every three seconds while Argos is open. This works independently of the Pi and the web sensor switch.")
                    .accessibilityIdentifier("phoneLocationSharingNotice")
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
