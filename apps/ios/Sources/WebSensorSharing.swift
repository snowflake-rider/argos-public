import Foundation
import GoogleSignIn
import SwiftUI

/// Only these fields can leave the phone. In particular, LoRa carries no position
/// and radar carries no target data beyond the validated count.
struct WebSensorSnapshot: Encodable {
    struct UWB: Encodable {
        let ageMs: Int, distanceM: Double
        enum CodingKeys: String, CodingKey { case ageMs = "age_ms", distanceM = "distance_m" }
    }
    struct Radar: Encodable {
        let ageMs: Int, targets: Int
        enum CodingKeys: String, CodingKey { case ageMs = "age_ms", targets }
    }
    struct LoRa: Encodable {
        let ageMs: Int
        enum CodingKeys: String, CodingKey { case ageMs = "age_ms" }
    }
    let device: String
    let sentAtMs: Int64
    private(set) var uwb: UWB?
    private(set) var radar: Radar?
    private(set) var lora: LoRa?
    enum CodingKeys: String, CodingKey { case device, sentAtMs = "sent_at_ms", uwb, radar, lora }

    var isEmpty: Bool { uwb == nil && radar == nil && lora == nil }

    init(device: String, feed: PiFeedState?, at now: Date) {
        self.device = device
        sentAtMs = Int64(now.timeIntervalSince1970 * 1000)
        // Every age uses the newest datagram's clock, even if it was a GPS packet.
        guard let feed, feed.reachable(at: now),
              feed.latest.values.allSatisfy({ $0.fromPairedPi && $0.device == device }) else { return }
        for sensor in [TelemetrySensor.uwb, .radar, .lora] {
            guard let reading = feed.reading(sensor), let age = reading.liveAge(for: sensor, at: now) else { continue }
            let ms = Int(age * 1000)
            switch reading.measurement {
            case .uwb(let distance) where distance <= 500: uwb = UWB(ageMs: ms, distanceM: distance)
            case .radar(let targets): radar = Radar(ageMs: ms, targets: targets)
            case .lora: lora = LoRa(ageMs: ms)
            default: break
            }
        }
    }
}

/// One optional foreground publisher per signed-in session. It observes the existing
/// feed, independent of ride recording, the Telemetry tab and local radar alerts.
@MainActor
final class WebSensorSharing: ObservableObject {
    typealias Account = (id: String?, email: String?)
    private let userID: String?
    private let preferenceKey: String?
    private let defaults: UserDefaults
    private let realPi: Bool
    private let account: () -> Account
    private let feed: (String) -> PiFeedState?
    private let api: MacAPI
    private var activeAddress: String?
    private var task: Task<Void, Never>?

    @Published var isEnabled: Bool {
        didSet {
            guard let preferenceKey, oldValue != isEnabled else { return }
            defaults.set(isEnabled, forKey: preferenceKey)
            updatePublisher()
        }
    }

    nonisolated static var supportsSharing: Bool {
        #if targetEnvironment(simulator)
        return false
        #else
        return PiConfiguration.usesFeed
        #endif
    }

    init(userID: String?, defaults: UserDefaults = .standard, realPi: Bool = WebSensorSharing.supportsSharing,
         account: @escaping @MainActor () -> Account = {
             let user = GIDSignIn.sharedInstance.currentUser
             return (user?.userID, user?.profile?.email)
         },
         feed: @escaping @MainActor (String) -> PiFeedState? = { PiFeed.shared.state(device: $0) },
         api: MacAPI? = nil) {
        self.userID = userID
        self.defaults = defaults
        self.realPi = realPi
        self.account = account
        self.feed = feed
        self.api = api ?? MacAPI(userID: userID)
        preferenceKey = userID.map { "argos.webSensors." + UserKey.hash($0) }
        isEnabled = preferenceKey.map { defaults.bool(forKey: $0) } ?? false
    }

    deinit { task?.cancel() }

    func device(for address: String) -> String? {
        guard realPi, let userID, !userID.isEmpty else { return nil }
        let current = account()
        guard current.id == userID,
              let email = current.email?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(),
              let rider = Rider.with(email: email),
              PiSelection.canonicalAddress(address) == rider.piAddress else { return nil }
        return rider.pi
    }

    func update(active: Bool, address: String) {
        let next = active ? address : nil
        guard next != activeAddress else { return }
        activeAddress = next
        updatePublisher()
    }

    func stop() {
        activeAddress = nil
        updatePublisher()
    }

    private func updatePublisher() {
        task?.cancel()
        task = nil
        guard isEnabled, let address = activeAddress, let device = device(for: address) else { return }
        task = Task { [weak self, api, feed] in
            var hadReadings = false
            while !Task.isCancelled, self?.device(for: address) == device {
                let snapshot = WebSensorSnapshot(device: device, feed: feed(device), at: .now)
                // Clear once on loss. Never queue a failed snapshot or overlap uploads.
                if !snapshot.isEmpty || hadReadings {
                    hadReadings = !snapshot.isEmpty
                    _ = try? await api.post("v1/session/sensors", snapshot, timeout: 2)
                }
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }
}
