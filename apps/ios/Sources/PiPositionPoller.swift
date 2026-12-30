import Foundation
import OSLog

/// Reads the selected Pi's position once a second, for the purple map marker and the
/// connection status in Settings. It never contributes to the iPhone ride.
@MainActor
final class PiPositionPoller: ObservableObject {
    private static let logger = Logger(subsystem: "com.argos.ride", category: "PiConnection")
    @Published private(set) var source: PiState?
    @Published private(set) var receivedAt: Date?
    @Published private(set) var connected = false
    @Published private(set) var notice: String?
    @Published private(set) var address = PiConfiguration.load().address
    /// One reading from a Pi; throws when the Pi cannot be reached or has sent nothing.
    let fetch: (PiConfiguration) async throws -> PiState
    private let now: () -> Date
    private var polling: Task<Void, Never>?
    private var generation = UUID()

    init(now: @escaping () -> Date = Date.init, fetch: ((PiConfiguration) async throws -> PiState)? = nil) {
        self.now = now
        self.fetch = fetch ?? { @MainActor configuration in
            guard PiConfiguration.usesFeed else { return try await PiClient(configuration: configuration).get("v1/state") }
            // The Pi pushes its position; wait briefly for the first datagram after the listener starts.
            let listening = PiFeed.shared.subscribe(address: configuration.address) { _ in }
            defer { PiFeed.shared.unsubscribe(listening) }
            let device = PiFeed.device(for: configuration.address)
            for attempt in 0..<4 {
                if let state = PiFeed.shared.state(device: device)?.position(now: .now), !state.stale { return state }
                if attempt < 3 { try await Task.sleep(for: .milliseconds(500)) }
            }
            throw PiFeedError.silent
        }
    }

    /// Starts polling the saved Pi; does nothing while already polling.
    func start(configuration: PiConfiguration? = nil) {
        guard polling == nil else { return }
        if configuration == nil {
            do { try PiConfiguration.importProvisioningFile() }
            catch { notice = error.localizedDescription }
        }
        let config = configuration ?? PiConfiguration.load()
        address = config.address
        let generation = UUID()
        self.generation = generation
        polling = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh(configuration: config, generation: generation)
                do { try await Task.sleep(for: .seconds(1)) } catch { break }
            }
        }
    }

    /// Stops polling. The last position stays, but no longer counts as connected.
    func stop() {
        generation = UUID()
        polling?.cancel()
        polling = nil
        connected = false
    }

    /// Drops what the previous Pi reported, before polling another one.
    func forget() {
        source = nil
        receivedAt = nil
        notice = nil
    }

    /// A reading that just arrived from the selected Pi.
    func accept(_ state: PiState, receivedAt: Date? = nil) {
        source = state
        self.receivedAt = receivedAt ?? now()
        connected = true
    }

    private func refresh(configuration: PiConfiguration, generation: UUID) async {
        do {
            let value = try await fetch(configuration)
            try Task.checkCancellation()
            guard self.generation == generation else { return }
            accept(value)
            notice = nil
        } catch {
            guard !Task.isCancelled, self.generation == generation else { return }
            Self.logger.error("Pi request failed: \(error.localizedDescription, privacy: .public)")
            connected = false
            notice = error is PiConnectionError || error is PiFeedError ? error.localizedDescription
                : "Optional Pi unavailable. Check its address and network connection. iPhone ride tracking is independent."
        }
    }

    /// The position for the map marker, or nil when it is missing or older than three seconds.
    func currentPoint(at date: Date) -> PiPoint? {
        guard connected, let source, let receivedAt else { return nil }
        return source.livePoint(receivedAt: receivedAt, now: date)
    }

    func status(at date: Date) -> String {
        if let notice { return notice }
        guard connected, source != nil else { return "Optional Pi not connected" }
        guard currentPoint(at: date) != nil else { return "Pi connected · waiting for a fresh GPS fix" }
        return "Supplementary Pi GPS available"
    }
}
