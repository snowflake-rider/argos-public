import Foundation
import Network

/// One sensor reading pushed by the Pi's `argos-sensor-stream` as a UDP datagram.
/// The Pi only sends; a lost datagram is superseded by the next one.
struct PiDatagram {
    let kind: String
    let device: String
    let riderId: Int
    let session: String
    let seq: Int
    let sentAtMs: Double
    let body: [String: Any]
    let receivedAt: Date

    static let kinds = ["gps", "uwb", "radar", "lora"]

    static func decode(_ data: Data, receivedAt: Date) -> PiDatagram? {
        guard data.count <= 4096,
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              json["v"] as? Int == 1,
              let kind = json["kind"] as? String, kinds.contains(kind),
              let device = json["device"] as? String,
              let rider = json["rider_id"] as? Int,
              Rider.with(device: device)?.id == rider,
              let session = json["session"] as? String, !session.isEmpty, session.count <= 64,
              let seq = json["seq"] as? Int, seq > 0,
              let sent = json["sent_at_ms"] as? Double, sent.isFinite, sent > 0, sent < 253_402_300_800_000,
              let body = json["body"] as? [String: Any] else { return nil }
        return .init(kind: kind, device: device, riderId: rider, session: session, seq: seq,
                     sentAtMs: sent, body: body, receivedAt: receivedAt)
    }

    func decodeBody<T: Decodable>(_ type: T.Type) -> T? {
        guard let data = try? JSONSerialization.data(withJSONObject: body) else { return nil }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try? decoder.decode(type, from: data)
    }
}

/// Latest reading per sensor from one Pi. Readings keep the Pi's own clock, so
/// ages never mix the Pi's and the iPhone's wall clocks.
struct PiFeedState {
    private(set) var session = ""
    private(set) var latest: [String: PiDatagram] = [:]

    /// Reordered or repeated datagrams never replace a newer reading. A new
    /// session is a restarted stream whose sequence starts again.
    @discardableResult
    mutating func accept(_ datagram: PiDatagram) -> Bool {
        if datagram.session != session {
            session = datagram.session
            latest = [:]
        } else if let previous = latest[datagram.kind], datagram.seq <= previous.seq { return false }
        latest[datagram.kind] = datagram
        return true
    }

    var newest: PiDatagram? { latest.values.max { $0.sentAtMs < $1.sentAtMs } }

    /// The supplementary map position, in the shape the ride tracker already uses.
    func position(now: Date) -> PiState? {
        guard let gps = latest["gps"],
              let received = gps.body["received_at_ms"] as? Double, received.isFinite,
              received <= gps.sentAtMs, now >= gps.receivedAt else { return nil }
        let fixed = gps.body["fix_valid"] as? Bool == true
        let point = PiPoint(lat: gps.body["latitude"] as? Double, lon: gps.body["longitude"] as? Double,
                            speedKmh: gps.body["speed_kmh"] as? Double, fixValid: fixed)
        let age = (gps.sentAtMs - received) / 1000 + now.timeIntervalSince(gps.receivedAt)
        return PiState(sampleAgeS: age, stale: age > 3, fixValid: fixed, position: point)
    }
}

enum PiFeedError: LocalizedError {
    case silent
    var errorDescription: String? {
        "No data from this Pi yet. Check that Tailscale is on and that the Pi is set to send to this iPhone."
    }
}

/// Receives the selected Pi's datagrams over Tailscale. A small outbound packet
/// opens the UDP return path when the Pi is shared from another tailnet.
@MainActor
final class PiFeed {
    static let shared = PiFeed()
    static let port: UInt16 = 8770
    static let piPort: UInt16 = 8771

    private var listener: NWListener?
    private var returnPath: NWConnection?
    private var returnPathDevice: String?
    private var keepalive: Task<Void, Never>?
    private var states: [String: PiFeedState] = [:]
    private var handlers: [UUID: (PiDatagram) -> Void] = [:]

    nonisolated static func device(for address: String) -> String? {
        guard let host = URLComponents(string: PiSelection.canonicalAddress(address))?.host?.lowercased(),
              let name = host.split(separator: ".").first.map(String.init),
              Rider.with(device: name) != nil else { return nil }
        return name
    }

    nonisolated static func trusted(_ endpoint: NWEndpoint) -> Bool {
        guard case .hostPort(let host, _) = endpoint else { return false }
        switch host {
        case .ipv4(let address):
            let bytes = [UInt8](address.rawValue)
            #if DEBUG
            if bytes.first == 127 { return true }
            #endif
            return bytes.count == 4 && bytes[0] == 100 && (64...127).contains(bytes[1])
        case .ipv6(let address):
            return [UInt8](address.rawValue).starts(with: [0xfd, 0x7a, 0x11, 0x5c, 0xa1, 0xe0])
        default: return false
        }
    }

    func state(device: String?) -> PiFeedState? { device.flatMap { states[$0] } }

    func subscribe(address: String? = nil, _ handler: @escaping (PiDatagram) -> Void) -> UUID {
        let id = UUID()
        handlers[id] = handler
        start()
        if PiConfiguration.usesFeed {
            openReturnPath(address: address ?? PiConfiguration.load().address)
        }
        return id
    }

    func unsubscribe(_ id: UUID) { handlers[id] = nil }

    private func openReturnPath(address: String) {
        guard let device = Self.device(for: address), let rider = Rider.with(device: device) else { return }
        guard returnPathDevice != device || returnPath == nil else { return }
        keepalive?.cancel()
        returnPath?.cancel()
        returnPathDevice = device
        let connection = Self.returnConnection(host: NWEndpoint.Host(rider.piIPv4))
        returnPath = connection
        connection.stateUpdateHandler = { [weak self, weak connection] state in
            guard case .failed = state else { return }
            connection?.cancel()
            Task { @MainActor in
                guard self?.returnPath === connection else { return }
                self?.returnPath = nil
                self?.keepalive?.cancel()
            }
        }
        connection.start(queue: .main)
        Self.read(connection)
        keepalive = Task { [weak self, weak connection] in
            while !Task.isCancelled {
                guard let self, let connection, self.returnPath === connection else { return }
                // Keep the return path open between the position poller's short
                // subscriptions. The Pi accepts the port only from its configured phone IP.
                connection.send(content: Data([0]), completion: .contentProcessed { _ in })
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }

    nonisolated static func returnConnection(host: NWEndpoint.Host) -> NWConnection {
        let parameters = NWParameters.udp
        return NWConnection(host: host, port: NWEndpoint.Port(rawValue: Self.piPort)!, using: parameters)
    }

    func receive(_ data: Data, at date: Date = .now) {
        guard let datagram = PiDatagram.decode(data, receivedAt: date),
              states[datagram.device, default: .init()].accept(datagram) else { return }
        for handler in handlers.values { handler(datagram) }
        writeDiagnostics(datagram)
    }

    #if DEBUG
    private var counts: [String: Int] = [:]
    private var diagnosticsAt = Date.distantPast
    #endif

    /// Development evidence that datagrams arrive; counts only, no readings.
    private func writeDiagnostics(_ datagram: PiDatagram) {
        #if DEBUG
        counts[datagram.kind, default: 0] += 1
        guard datagram.receivedAt.timeIntervalSince(diagnosticsAt) >= 2 else { return }
        diagnosticsAt = datagram.receivedAt
        let report: [String: Any] = ["timestamp": datagram.receivedAt.timeIntervalSince1970,
            "device": datagram.device, "session": datagram.session, "seq": datagram.seq, "received": counts]
        let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("PiFeedDiagnostics.json")
        if let data = try? JSONSerialization.data(withJSONObject: report, options: .prettyPrinted) {
            try? data.write(to: file, options: .atomic)
        }
        #endif
    }

    func start() {
        guard listener == nil else { return }
        let parameters = NWParameters.udp
        parameters.allowLocalEndpointReuse = true
        guard let listener = try? NWListener(using: parameters, on: NWEndpoint.Port(rawValue: Self.port)!) else { return }
        listener.newConnectionHandler = { connection in
            guard PiFeed.trusted(connection.endpoint) else { connection.cancel(); return }
            connection.start(queue: .main)
            PiFeed.read(connection)
        }
        listener.stateUpdateHandler = { [weak self, weak listener] state in
            guard case .failed = state else { return }
            listener?.cancel()
            Task { @MainActor in if self?.listener === listener { self?.listener = nil } }
        }
        listener.start(queue: .main)
        self.listener = listener
    }

    private nonisolated static func read(_ connection: NWConnection) {
        connection.receiveMessage { data, _, _, error in
            if let data { Task { @MainActor in PiFeed.shared.receive(data) } }
            if error == nil { read(connection) } else { connection.cancel() }
        }
    }
}
