import Foundation
import SwiftUI

struct RearRadarSnapshot: Decodable {
    struct Target: Decodable {
        let angleDeg: Double
        let distanceM: Double
        let direction: Int
        let speedKmh: Double
        let snr: Int
        let ttcSeconds: Double?

        var valid: Bool {
            angleDeg.isFinite && (-128...127).contains(angleDeg)
                && distanceM.isFinite && (0...255).contains(distanceM)
                && speedKmh.isFinite && (0...255).contains(speedKmh)
                && (direction == 0 || direction == 1) && (0...255).contains(snr)
                && (ttcSeconds.map { $0.isFinite && $0 >= 0 } ?? true)
        }
        var approaching: Bool { direction == 1 && speedKmh > 0 }
    }
    let schemaVersion: Int
    let source: String
    let status: String
    let connected: Bool
    let stale: Bool
    let radarPresent: Bool?
    var ageSeconds: Double?
    let sequence: UInt32?
    let warning: String
    let targetCount: Int?
    let targets: [Target]

    func isFresh(requestStartedAt: Date, now: Date) -> Bool {
        guard schemaVersion == 1, source == "rear-radar", status == "ok",
              connected, !stale, radarPresent == true,
              let ageSeconds, ageSeconds.isFinite, ageSeconds >= 0,
              now >= requestStartedAt, ageSeconds + now.timeIntervalSince(requestStartedAt) < 2,
              sequence != nil, targetCount == targets.count, targets.count <= 10,
              targets.allSatisfy(\.valid),
              ["SAFE", "CAUTION", "WARNING", "DANGER"].contains(warning) else { return false }
        return true
    }
}

@MainActor
final class RearRadarModel: ObservableObject {
    @Published private(set) var snapshot: RearRadarSnapshot?
    @Published private(set) var requestStartedAt: Date?
    @Published private(set) var isReceiving = false
    private var task: Task<Void, Never>?
    private var generation = UUID()
    private var subscription: UUID?

    func start() {
        guard task == nil else { return }
        let id = UUID()
        generation = id
        if PiConfiguration.usesFeed {
            let device = PiFeed.device(for: PiConfiguration.load().address)
            subscription = PiFeed.shared.subscribe { [weak self] datagram in
                guard let self, self.generation == id, datagram.kind == "radar", datagram.device == device,
                      let feed = PiFeed.shared.state(device: device) else { return }
                self.receive(feed)
            }
            // A silent feed is a dropout: the last frame stays, marked as not receiving.
            task = Task { [weak self] in
                while !Task.isCancelled {
                    do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
                    guard let self, self.generation == id else { return }
                    if !self.hasFreshReading(at: .now) { self.isReceiving = false }
                }
            }
            return
        }
        let client = PiClient(configuration: PiConfiguration.load())
        task = Task { [weak self] in
            while !Task.isCancelled {
                let started = Date()
                do {
                    let value: RearRadarSnapshot = try await client.get("v1/rear-radar")
                    try Task.checkCancellation()
                    guard let self, self.generation == id else { return }
                    self.receive(value, requestStartedAt: started)
                    self.writeDiagnostics(value, started: started)
                } catch {
                    guard !Task.isCancelled, let self, self.generation == id else { return }
                    self.receive(nil, requestStartedAt: started)
                }
                do { try await Task.sleep(for: .milliseconds(500)) } catch { return }
            }
        }
    }

    /// A late UDP packet may be older than GPS already on the phone. Use the
    /// same age and reference instant as Telemetry before replacing a warning.
    func receive(_ feed: PiFeedState, now: Date = .now) {
        guard let packet = feed.latest["radar"], now >= packet.receivedAt,
              let reading = feed.reading(.radar), reading.liveAge(for: .radar, at: now) != nil,
              var frame = packet.decodeBody(RearRadarSnapshot.self) else {
            isReceiving = false
            return
        }
        frame.ageSeconds = reading.ageMs / 1000
        receive(frame, requestStartedAt: reading.arrivedAt, now: now)
    }

    func receive(_ value: RearRadarSnapshot?, requestStartedAt started: Date, now: Date = .now) {
        guard let value, value.isFresh(requestStartedAt: started, now: now) else {
            // Keep the last validated frame and its original age during a dropout.
            isReceiving = false
            return
        }
        snapshot = value
        requestStartedAt = started
        isReceiving = true
    }

    func hasFreshReading(at now: Date) -> Bool {
        guard isReceiving, let snapshot, let requestStartedAt else { return false }
        return snapshot.isFresh(requestStartedAt: requestStartedAt, now: now)
    }

    func stop() {
        generation = UUID()
        task?.cancel()
        task = nil
        subscription.map(PiFeed.shared.unsubscribe)
        subscription = nil
        snapshot = nil
        requestStartedAt = nil
        isReceiving = false
    }

    private func writeDiagnostics(_ value: RearRadarSnapshot, started: Date) {
        #if DEBUG
        let report: [String: Any] = ["timestamp": Date().timeIntervalSince1970,
            "status": value.status, "fresh": value.isFresh(requestStartedAt: started, now: .now),
            "sequence": value.sequence.map { Int64($0) } ?? -1,
            "targetCount": value.targetCount ?? -1, "warning": value.warning]
        let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("RearRadarDiagnostics.json")
        if let data = try? JSONSerialization.data(withJSONObject: report, options: .prettyPrinted) {
            try? data.write(to: file, options: .atomic)
        }
        #endif
    }
}
