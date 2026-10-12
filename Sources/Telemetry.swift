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

/// The Pi's native inventory and readings: assembled from its UDP feed, or read from
/// /v1/telemetry on the local simulator. Collection success is not sensor health.
struct TelemetrySnapshot: Decodable {
    struct Inventory: Decodable { let state: String }
    struct Sample: Decodable {
        // The C CLI uses 0/1 for GPS fix_valid; LoRa uses a JSON boolean.
        enum Flag: Decodable {
            case value(Bool)
            init(from decoder: Decoder) throws {
                let container = try decoder.singleValueContainer()
                if let value = try? container.decode(Bool.self) { self = .value(value) }
                else {
                    let value = try container.decode(Int.self)
                    guard value == 0 || value == 1 else {
                        throw DecodingError.dataCorruptedError(in: container, debugDescription: "Invalid fix flag")
                    }
                    self = .value(value == 1)
                }
            }
            var isTrue: Bool { switch self { case .value(let value): value } }
        }
        let recordedAtMs: Double?
        let receivedAtMs: Double?
        let fixValid: Flag?
        let latitude: Double?
        let longitude: Double?
        let satellitesUsed: Int?
        let distanceM: Double?
        let peerAddress: String?
        let connected: Bool?
        let stale: Bool?
        let radarPresent: Bool?
        let targetCount: Int?
        let targets: [RearRadarSnapshot.Target]?
        let riderId: Int?
        let peerRiderId: Int?
        let deliveryConfirmed: Bool?
        let lastAckMs: Double?
        let sentCount: Int?
    }
    struct Reading: Decodable {
        let sensor: String
        let source: String
        let state: String
        let freshness: String
        let ageMs: Double?
        let sample: Sample?
    }
    struct Data: Decodable {
        let inventory: [String: Inventory]
        let sensors: [String: Reading]

        private enum CodingKeys: CodingKey { case inventory, sensors }
        private struct SensorKey: CodingKey {
            let stringValue: String
            var intValue: Int? { nil }
            init(stringValue: String) { self.stringValue = stringValue }
            init?(intValue: Int) { return nil }
        }
        init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            let devices = try? container.nestedContainer(keyedBy: SensorKey.self, forKey: .inventory)
            let readings = try container.nestedContainer(keyedBy: SensorKey.self, forKey: .sensors)
            // A malformed sensor must not hide the other three sensors.
            inventory = Dictionary(uniqueKeysWithValues: TelemetrySensor.allCases.compactMap { sensor in
                guard let value = try? devices?.decode(Inventory.self, forKey: .init(stringValue: sensor.rawValue)) else { return nil }
                return (sensor.rawValue, value)
            })
            sensors = Dictionary(uniqueKeysWithValues: TelemetrySensor.allCases.compactMap { sensor in
                guard let value = try? readings.decode(Reading.self, forKey: .init(stringValue: sensor.rawValue)),
                      value.sensor == sensor.rawValue else { return nil }
                return (sensor.rawValue, value)
            })
        }
    }
    let schemaVersion: Int
    let device: String
    let observedAtMs: Double
    let data: Data

    var valid: Bool {
        schemaVersion == 1 && ["pi0805", "pi2304"].contains(device)
            && observedAtMs.isFinite && observedAtMs > 0 && observedAtMs < 253_402_300_800_000
    }

    func validPair(_ sample: Sample) -> Bool {
        (device == "pi0805" && sample.riderId == 1 && sample.peerRiderId == 2)
            || (device == "pi2304" && sample.riderId == 2 && sample.peerRiderId == 1)
    }
}

struct TelemetryFrame {
    let reading: TelemetrySnapshot.Reading
    let observedAtMs: Double
    let requestStartedAt: Date
    let timestampMs: Double
    let value: String

    var date: Date { Date(timeIntervalSince1970: timestampMs / 1000) }
    func age(at now: Date) -> TimeInterval {
        max(max(0, reading.ageMs ?? 0), observedAtMs - timestampMs) / 1000
            + max(0, now.timeIntervalSince(requestStartedAt))
    }
    func fresh(for sensor: TelemetrySensor, at now: Date) -> Bool {
        let states: [String]
        switch sensor {
        case .gps: states = ["fix", "no_fix"]
        case .radar: states = ["ok"]
        case .uwb, .lora: states = ["available"]
        }
        guard now >= requestStartedAt, reading.freshness == "fresh",
              states.contains(reading.state),
              let age = reading.ageMs, age.isFinite, age >= 0 else { return false }
        return self.age(at: now) < sensor.freshnessLimit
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

@MainActor
final class TelemetryModel: ObservableObject {
    @Published private(set) var snapshot: TelemetrySnapshot?
    @Published private(set) var requestStartedAt: Date?
    @Published private(set) var lastReadings: [TelemetrySensor: TelemetryFrame] = [:]
    @Published private(set) var message = "Connecting to Pi…"
    private var task: Task<Void, Never>?
    private var generation = UUID()
    private var configuration: PiConfiguration?
    private var subscription: UUID?
    private var device: String?
    private var previousSendCount: Int?
    private var previousCountAt: Date?
    private var moduleRespondedAt: Date?

    deinit { task?.cancel() }

    func start(configuration: PiConfiguration = .load()) {
        if self.configuration?.address != configuration.address || self.configuration?.token != configuration.token {
            stop()
            resetHistory()
            self.configuration = configuration
        }
        guard task == nil else { return }
        let id = UUID()
        generation = id
        message = "Connecting to Pi…"
        if PiConfiguration.usesFeed {
            let expected = PiFeed.device(for: configuration.address)
            subscription = PiFeed.shared.subscribe { _ in }
            task = Task { [weak self] in
                while !Task.isCancelled {
                    guard let self, self.generation == id else { return }
                    let latest = PiFeed.shared.state(device: expected)?.telemetry()
                    // The last datagram's arrival ages the readings, so a silent Pi turns unreachable.
                    if let latest { self.receive(latest.snapshot, requestStartedAt: latest.receivedAt) }
                    else {
                        self.receive(nil, requestStartedAt: .now)
                        if expected == nil { self.message = "Choose pi0805 or pi2304 in Settings to receive its data." }
                    }
                    do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
                }
            }
            return
        }
        let client = PiClient(configuration: configuration)
        task = Task { [weak self] in
            while !Task.isCancelled {
                let started = Date()
                do {
                    let value: TelemetrySnapshot = try await client.get("v1/telemetry")
                    try Task.checkCancellation()
                    guard let self, self.generation == id else { return }
                    self.receive(value, requestStartedAt: started)
                } catch {
                    guard !Task.isCancelled, let self, self.generation == id else { return }
                    self.receive(nil, requestStartedAt: started)
                    if case PiConnectionError.unauthorized = error {
                        self.message = "Pi access denied. Check Pi connection in Settings."
                    }
                }
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }

    func receive(_ value: TelemetrySnapshot?, requestStartedAt started: Date) {
        guard let value, value.valid else {
            snapshot = nil
            requestStartedAt = nil
            previousSendCount = nil
            previousCountAt = nil
            moduleRespondedAt = nil
            message = "Pi status unavailable. Last readings are kept below."
            return
        }
        if device != value.device { resetHistory(); device = value.device }
        snapshot = value
        requestStartedAt = started
        message = ""
        if let radio = value.data.sensors["lora"], radio.source == "lora:runtime-memory",
           let sample = radio.sample, value.validPair(sample), let count = sample.sentCount, count >= 0 {
            // sent_count increases only after the radio answers +OK. A running process or
            // configured UART alone cannot establish that the module is responding.
            if let previous = previousSendCount, let previousAt = previousCountAt,
               started > previousAt, started.timeIntervalSince(previousAt) < 6, count > previous {
                moduleRespondedAt = previousAt
            } else if let previous = previousSendCount, count < previous { moduleRespondedAt = nil }
            previousSendCount = count
            previousCountAt = started
        } else { previousSendCount = nil; previousCountAt = nil; moduleRespondedAt = nil }
        for sensor in TelemetrySensor.allCases {
            if let frame = frame(for: sensor, snapshot: value, started: started),
               frame.timestampMs >= (lastReadings[sensor]?.timestampMs ?? 0) {
                lastReadings[sensor] = frame
            }
        }
    }

    func rows(at now: Date) -> [TelemetryRow] { TelemetrySensor.allCases.map { row(for: $0, at: now) } }

    func row(for sensor: TelemetrySensor, at now: Date) -> TelemetryRow {
        let current = snapshot.flatMap { snapshot in
            requestStartedAt.flatMap { frame(for: sensor, snapshot: snapshot, started: $0) }
        }
        let latest = lastReadings[sensor]
        let reachable = requestStartedAt.map { now >= $0 && now.timeIntervalSince($0) < 6 } == true && snapshot != nil
        let fresh = reachable && current?.timestampMs == latest?.timestampMs && current?.fresh(for: sensor, at: now) == true
        let sample = snapshot?.data.sensors[sensor.rawValue]?.sample
        let (deviceText, deviceTone) = deviceStatus(sensor, reachable: reachable, current: current, now: now)
        var state = latest == nil ? "Waiting" : "Stale"
        var tone: TelemetryTone = .waiting
        var text = latest?.value ?? "No readings yet"
        if fresh {
            switch sensor {
            case .gps:
                let fixed = sample?.fixValid?.isTrue == true
                state = fixed ? "Live" : "Waiting"
                tone = fixed ? .ok : .waiting
            case .lora:
                // The Pi's phone feed carries no acknowledgment fields; there a
                // fresh packet from the peer is the proof of the link.
                let pushed = sample?.deliveryConfirmed == nil && sample?.connected == true
                let confirmed = pushed || freshAcknowledgment(at: now)
                state = confirmed ? "Live" : "Waiting"
                tone = confirmed ? .ok : .waiting
                text = pushed ? "Peer connected" : confirmed ? "Peer confirmed" : "Packet received · awaiting ACK"
            case .radar:
                if sample?.connected == true && sample?.radarPresent == true && sample?.stale == false {
                    state = "Live"; tone = .ok
                }
            case .uwb: state = "Live"; tone = .ok
            }
        }
        if !reachable { state = "Unavailable"; tone = .unknown }
        return TelemetryRow(sensor: sensor, device: deviceText, deviceTone: deviceTone,
            value: text, dataState: state, dataTone: tone, receivedAt: latest?.date, age: latest?.age(at: now))
    }

    private func deviceStatus(_ sensor: TelemetrySensor, reachable: Bool, current: TelemetryFrame?, now: Date) -> (String, TelemetryTone) {
        guard reachable, let snapshot else { return ("Unknown", .unknown) }
        let inventory = snapshot.data.inventory[sensor.rawValue]?.state
        let sample = snapshot.data.sensors[sensor.rawValue]?.sample
        switch sensor {
        case .gps:
            // The recorder also emits no-fix reports during GPSD outages. A recent
            // database row alone therefore does not prove a receiver is present.
            if inventory == "found" { return ("Receiver detected", .ok) }
            if inventory == "missing" { return ("Not detected", .disconnected) }
        case .uwb:
            if inventory == "found" { return ("USB connected", .ok) }
            if inventory == "missing" { return ("USB disconnected", .disconnected) }
        case .radar:
            if sample?.connected == false { return ("BLE disconnected", .disconnected) }
            if sample?.connected == true {
                return sample?.radarPresent == true ? ("BLE connected", .ok) : ("BLE connected · awaiting radar", .waiting)
            }
        case .lora:
            if let sample, snapshot.validPair(sample), snapshot.data.sensors["lora"]?.source == "lora:runtime-memory" {
                let recentSend = moduleRespondedAt.map { now >= $0 && now.timeIntervalSince($0) < 15 } == true
                if (sample.connected == true && current?.fresh(for: .lora, at: now) == true) || freshAcknowledgment(at: now) || recentSend {
                    return ("Responding", .ok)
                }
            }
            if inventory == "configured" || inventory == "found" { return ("UART configured · awaiting response", .waiting) }
            if inventory == "missing" { return ("Not detected", .disconnected) }
        }
        return ("Unknown", .unknown)
    }

    private func freshAcknowledgment(at now: Date) -> Bool {
        guard let snapshot, let started = requestStartedAt, now >= started,
              let reading = snapshot.data.sensors["lora"], reading.source == "lora:runtime-memory",
              let sample = reading.sample, snapshot.validPair(sample), sample.deliveryConfirmed == true,
              let ack = sample.lastAckMs, ack.isFinite, ack > 0, ack <= snapshot.observedAtMs else { return false }
        return (snapshot.observedAtMs - ack) / 1000 + now.timeIntervalSince(started) < 15
    }

    private func frame(for sensor: TelemetrySensor, snapshot: TelemetrySnapshot, started: Date) -> TelemetryFrame? {
        guard let reading = snapshot.data.sensors[sensor.rawValue], let sample = reading.sample else { return nil }
        if let age = reading.ageMs, !age.isFinite || age < 0 || age >= 253_402_300_800_000 { return nil }
        let timestamp = sensor == .gps ? (sample.receivedAtMs ?? sample.recordedAtMs) : sample.receivedAtMs
        guard let timestamp, timestamp.isFinite, timestamp > 0, timestamp <= snapshot.observedAtMs else { return nil }
        let text: String
        switch sensor {
        case .gps:
            guard let fixed = sample.fixValid?.isTrue else { return nil }
            if let satellites = sample.satellitesUsed, satellites < 0 { return nil }
            if fixed {
                guard let latitude = sample.latitude, latitude.isFinite, (-90...90).contains(latitude),
                      let longitude = sample.longitude, longitude.isFinite, (-180...180).contains(longitude) else { return nil }
            }
            let count = sample.satellitesUsed.map { fixed ? " · \($0) satellites" : " · \($0) used" } ?? ""
            text = (fixed ? "Fix acquired" : "Waiting for satellites") + count
        case .uwb:
            guard let distance = sample.distanceM, distance.isFinite, distance >= 0,
                  sample.peerAddress == (snapshot.device == "pi0805" ? "AA02" : "AA01") else { return nil }
            text = String(format: "%.2f m", distance)
        case .radar:
            guard sample.connected == true, sample.radarPresent == true,
                  let targets = sample.targets, targets.count <= 10, sample.targetCount == targets.count,
                  targets.allSatisfy(\.valid) else { return nil }
            text = "\(targets.count) \(targets.count == 1 ? "target" : "targets")"
        case .lora:
            guard reading.source == "lora:runtime-memory", snapshot.validPair(sample) else { return nil }
            text = "Packet received"
        }
        return TelemetryFrame(reading: reading, observedAtMs: snapshot.observedAtMs,
                              requestStartedAt: started, timestampMs: timestamp, value: text)
    }

    func stop() {
        generation = UUID()
        task?.cancel()
        task = nil
        subscription.map(PiFeed.shared.unsubscribe)
        subscription = nil
        snapshot = nil
        requestStartedAt = nil
        previousSendCount = nil
        previousCountAt = nil
        moduleRespondedAt = nil
    }

    private func resetHistory() {
        lastReadings = [:]
        device = nil
        previousSendCount = nil
        previousCountAt = nil
        moduleRespondedAt = nil
    }
}
