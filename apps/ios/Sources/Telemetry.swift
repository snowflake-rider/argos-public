import Foundation
import SwiftUI

enum TelemetrySensor: String, CaseIterable, Identifiable {
    case gps, uwb, lora, radar
    var id: String { rawValue }
    var name: String {
        switch self { case .gps: "GPS"; case .uwb: "UWB"; case .lora: "LoRa"; case .radar: "Rear Radar" }
    }
    var freshnessLimit: TimeInterval {
        switch self { case .gps: 3; case .uwb: 8; case .lora: 15; case .radar: 2 }
    }
}

enum TelemetryTone: Equatable { case ok, waiting, disconnected, unknown }

struct TelemetryRow: Identifiable {
    let sensor: TelemetrySensor
    let device: String
    let deviceTone: TelemetryTone
    let value: String
    let dataState: String
    let dataTone: TelemetryTone
    let receivedAt: Date?
    let age: TimeInterval?
    var id: String { sensor.rawValue }

    var ageText: String? {
        guard let age, age.isFinite, age >= 0 else { return nil }
        if age < 1 { return "Just now" }
        if age < 60 { return "\(Int(age))s ago" }
        if age < 3600 { return "\(Int(age / 60))m ago" }
        if age < 86400 { return "\(Int(age / 3600))h \(Int(age.truncatingRemainder(dividingBy: 3600) / 60))m ago" }
        return "\(Int(age / 86400))d ago"
    }
}

/// One validated reading from the Pi's UDP feed. Its time and age are on the Pi's
/// clock; `arrivedAt` is when the feed's newest datagram reached the phone.
struct TelemetryReading {
    typealias Live = (value: String, state: String, tone: TelemetryTone)
    enum Measurement { case gps, uwb(distance: Double), radar(targets: Int), lora }
    let measurement: Measurement
    let timestampMs: Double
    let ageMs: Double
    let arrivedAt: Date
    let value: String
    /// Shown while the reading is within its freshness limit; nil if it cannot be live.
    let live: Live?

    var date: Date { Date(timeIntervalSince1970: timestampMs / 1000) }
    func age(at now: Date) -> TimeInterval { ageMs / 1000 + max(0, now.timeIntervalSince(arrivedAt)) }

    func liveAge(for sensor: TelemetrySensor, at now: Date) -> TimeInterval? {
        let age = age(at: now)
        return live != nil && age >= 0 && age < sensor.freshnessLimit ? age : nil
    }
}

extension PiFeedState {
    /// The newest datagram's arrival ages every reading, so a silent Pi turns unreachable.
    func reachable(at now: Date) -> Bool {
        guard let newest else { return false }
        return now >= newest.receivedAt && now.timeIntervalSince(newest.receivedAt) < 6
    }

    private struct GPS: Decodable {
        let fixValid: Bool?, satellitesUsed: Int?, receivedAtMs: Double?, latitude: Double?, longitude: Double?
    }
    private struct UWB: Decodable { let receivedAtMs: Double?, distanceM: Double?, peerAddress: String? }
    private struct LoRa: Decodable { let connected: Bool?, receivedAtMs: Double?, transmittedAtMs: Double? }
    private struct Radar: Decodable {
        let status: String?, connected: Bool?, stale: Bool?, radarPresent: Bool?
        let receivedAtMs: Double?, ageSeconds: Double?, targetCount: Int?
        let targets: [RearRadarSnapshot.Target]?
    }

    /// The sensor's latest reading, or nil while it is missing, malformed or invalid.
    func reading(_ sensor: TelemetrySensor) -> TelemetryReading? {
        guard let newest, let datagram = latest[sensor.rawValue] else { return nil }
        let received: Double?, value: String, measurement: TelemetryReading.Measurement
        var live: TelemetryReading.Live?
        var frameAge = 0.0
        switch sensor {
        case .gps:
            measurement = .gps
            guard let body = datagram.decodeBody(GPS.self), let fixed = body.fixValid,
                  (body.satellitesUsed ?? 0) >= 0 else { return nil }
            if fixed {
                guard let latitude = body.latitude, latitude.isFinite, (-90...90).contains(latitude),
                      let longitude = body.longitude, longitude.isFinite, (-180...180).contains(longitude) else { return nil }
            }
            let count = body.satellitesUsed.map { fixed ? " · \($0) satellites" : " · \($0) used" } ?? ""
            received = body.receivedAtMs
            value = (fixed ? "Fix acquired" : "Waiting for satellites") + count
            live = fixed ? (value, "Live", .ok) : (value, "Waiting", .waiting)
        case .uwb:
            guard let body = datagram.decodeBody(UWB.self),
                  let distance = body.distanceM, distance.isFinite, distance >= 0,
                  let peer = Rider.with(device: datagram.device)?.peerUWBAddress,
                  body.peerAddress == peer else { return nil }
            received = body.receivedAtMs
            measurement = .uwb(distance: distance)
            value = String(format: "%.2f m", distance)
            live = (value, "Live", .ok)
        case .radar:
            guard let body = datagram.decodeBody(Radar.self), body.connected == true, body.radarPresent == true,
                  let targets = body.targets, targets.count <= 10, body.targetCount == targets.count,
                  targets.allSatisfy(\.valid) else { return nil }
            received = body.receivedAtMs
            measurement = .radar(targets: targets.count)
            value = "\(targets.count) \(targets.count == 1 ? "target" : "targets")"
            if body.status == "ok", body.stale == false, let seconds = body.ageSeconds, seconds.isFinite, seconds >= 0 {
                frameAge = seconds * 1000
                live = (value, "Live", .ok)
            }
        case .lora:
            measurement = .lora
            // The link is one-way. Rider 2's Pi listens: a fresh packet from the
            // peer is the proof of the link. Rider 1's Pi only sends: the time its
            // radio last accepted a send is the proof instead.
            guard let body = datagram.decodeBody(LoRa.self) else { return nil }
            if let transmitted = body.transmittedAtMs {
                received = transmitted
                value = "Position sent"
                live = ("Sending position", "Live", .ok)
            } else {
                received = body.receivedAtMs
                value = "Packet received"
                if body.connected == true { live = ("Peer connected", "Live", .ok) }
            }
        }
        guard let received, let age = datagram.ageMs(of: received, at: newest, frameAgeMs: frameAge) else { return nil }
        return .init(measurement: measurement, timestampMs: received, ageMs: age,
                     arrivedAt: newest.receivedAt, value: value, live: live)
    }

    /// What the feed proves about the device itself. `fresh` is whether its reading is live now.
    func device(_ sensor: TelemetrySensor, fresh: Bool) -> (String, TelemetryTone) {
        guard let newest, let datagram = latest[sensor.rawValue] else { return ("Unknown", .unknown) }
        switch sensor {
        case .gps:
            // A no-fix report alone does not show a receiver; a fix, satellites in
            // use or the Pi's own fresh reports from the receiver do.
            let body = datagram.body
            if body["fix_valid"] as? Bool == true || (body["satellites_used"] as? Int ?? 0) > 0
                || body["receiver_reporting"] as? Bool == true { return ("Receiver detected", .ok) }
        case .uwb:
            if let received = datagram.body["received_at_ms"] as? Double,
               let age = datagram.ageMs(of: received, at: newest), age <= 15000 { return ("USB connected", .ok) }
        case .radar:
            let body = datagram.decodeBody(Radar.self)
            if body?.connected == false { return ("BLE disconnected", .disconnected) }
            if body?.connected == true {
                return body?.radarPresent == true ? ("BLE connected", .ok) : ("BLE connected · awaiting radar", .waiting)
            }
        case .lora:
            if fresh { return ("Responding", .ok) }
        }
        return ("Unknown", .unknown)
    }
}

@MainActor
final class TelemetryModel: ObservableObject {
    @Published private(set) var feed: PiFeedState?
    @Published private(set) var lastReadings: [TelemetrySensor: TelemetryReading] = [:]
    @Published private(set) var message = "Connecting to Pi…"
    private var task: Task<Void, Never>?
    private var generation = UUID()
    private var configuration: PiConfiguration?
    private var subscription: UUID?
    private var stream: PiFeedState.Stream?

    deinit { task?.cancel() }

    func start(configuration: PiConfiguration = .load()) {
        if self.configuration?.address != configuration.address || self.configuration?.token != configuration.token {
            stop()
            lastReadings = [:]
            stream = nil
            self.configuration = configuration
        }
        guard task == nil else { return }
        let id = UUID()
        generation = id
        message = "Connecting to Pi…"
        let expected = configuration.feedDevice
        subscription = PiFeed.shared.subscribe(address: configuration.address) { _ in }
        task = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, self.generation == id else { return }
                self.receive(PiFeed.shared.state(device: expected))
                if expected == nil { self.message = "Choose pi0805 or pi2305 in Settings to receive its data." }
                do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
            }
        }
    }

    func receive(_ value: PiFeedState?) {
        guard let value, let stream = value.stream else {
            feed = nil
            message = "Pi status unavailable. Last readings are kept below."
            return
        }
        if self.stream != stream { lastReadings = [:]; self.stream = stream }
        feed = value
        message = ""
        for sensor in TelemetrySensor.allCases {
            if let reading = value.reading(sensor), reading.timestampMs >= (lastReadings[sensor]?.timestampMs ?? 0) {
                lastReadings[sensor] = reading
            }
        }
    }

    func rows(at now: Date) -> [TelemetryRow] { TelemetrySensor.allCases.map { row(for: $0, at: now) } }

    func row(for sensor: TelemetrySensor, at now: Date) -> TelemetryRow {
        let latest = lastReadings[sensor]
        let reachable = feed?.reachable(at: now) == true
        let current = reachable ? feed?.reading(sensor) : nil
        let fresh = current?.liveAge(for: sensor, at: now) != nil
        var state = latest == nil ? "Waiting" : "Stale"
        var tone: TelemetryTone = .waiting
        var text = latest?.value ?? "No readings yet"
        if fresh, current?.timestampMs == latest?.timestampMs, let live = current?.live {
            (text, state, tone) = live
        }
        if !reachable { state = "Unavailable"; tone = .unknown }
        let (deviceText, deviceTone) = reachable ? feed!.device(sensor, fresh: fresh) : ("Unknown", .unknown)
        return TelemetryRow(sensor: sensor, device: deviceText, deviceTone: deviceTone,
            value: text, dataState: state, dataTone: tone, receivedAt: latest?.date, age: latest?.age(at: now))
    }

    func stop() {
        generation = UUID()
        task?.cancel()
        task = nil
        subscription.map(PiFeed.shared.unsubscribe)
        subscription = nil
        feed = nil
    }
}
