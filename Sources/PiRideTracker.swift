import SwiftUI
import CoreLocation
import OSLog

/// Uses the Pi's persistent sequence cursor, so readings missed while the phone
/// sleeps can be replayed once, in order, when the app returns to the foreground.
struct PiRideAccumulator {
    private(set) var metrics = RideMetrics()
    private(set) var storeID: String?
    private(set) var rideID: String?
    private(set) var cursor = 0
    private var afterTimestamp = 0.0
    private var previousSegment: Int?

    mutating func begin(_ state: PiState, reset: Bool, cutoff: Double? = nil) {
        if reset { metrics = RideMetrics() }
        metrics.breakContinuity()
        storeID = state.storeId
        rideID = state.ride?.id
        cursor = state.position?.seq ?? 0
        afterTimestamp = cutoff ?? state.timestamp
        previousSegment = nil
    }

    mutating func switchLoggerRide(to id: String) {
        rideID = id
        cursor = 0
        previousSegment = nil
        metrics.breakContinuity()
    }

    mutating func append(_ page: PiTrackPage) throws {
        guard page.storeId == storeID, page.rideId == rideID,
              page.nextSeq >= cursor,
              !page.more || page.nextSeq > cursor else { throw PiConnectionError.invalidTrack }
        var last = cursor
        for point in page.points {
            guard point.seq > last, point.seq <= page.nextSeq, point.timestamp.isFinite else {
                throw PiConnectionError.invalidTrack
            }
            last = point.seq
        }
        if let lastPoint = page.points.last, lastPoint.seq != page.nextSeq { throw PiConnectionError.invalidTrack }
        if page.points.isEmpty, page.nextSeq != cursor { throw PiConnectionError.invalidTrack }
        for point in page.points {
            guard point.timestamp >= afterTimestamp else { continue }
            if previousSegment != point.segment { metrics.breakContinuity() }
            previousSegment = point.segment
            guard let coordinate = point.coordinate else { metrics.breakContinuity(); continue }
            metrics.ingestPi(coordinate: coordinate, speedKmh: point.speedKmh, timestamp: point.timestamp)
        }
        cursor = page.nextSeq
    }
}

@MainActor
final class PiRideTracker: ObservableObject {
    private static let logger = Logger(subsystem: "com.argos.ride", category: "PiConnection")
    enum State { case ready, recording, paused, finished }
    @Published private(set) var state: State = .ready
    @Published private(set) var source: PiState?
    @Published private(set) var receivedAt: Date?
    @Published private(set) var connected = false
    @Published private(set) var accumulator = PiRideAccumulator()
    @Published private(set) var notice: String?
    @Published private(set) var catchingUp = false
    @Published private(set) var address = PiConfiguration.load().address
    private var polling: Task<Void, Never>?
    private var connectionGeneration = UUID()
    private var recordingGeneration = UUID()
    var metrics: RideMetrics { accumulator.metrics }

    func currentPoint(at now: Date) -> PiPoint? {
        guard connected, let source, let receivedAt else { return nil }
        return source.livePoint(receivedAt: receivedAt, now: now)
    }

    func currentSpeed(at now: Date) -> Double? {
        guard state == .recording, let speed = currentPoint(at: now)?.speedKmh,
              speed.isFinite, (0...162).contains(speed) else { return nil }
        return speed
    }

    func activateMap() {
        guard polling == nil else { return }
        catchingUp = state == .recording
        do { try PiConfiguration.importProvisioningFile() }
        catch { notice = error.localizedDescription }
        let config = PiConfiguration.load()
        address = config.address
        let client = PiClient(configuration: config)
        let generation = UUID()
        connectionGeneration = generation
        polling = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh(client: client, generation: generation)
                do { try await Task.sleep(for: .seconds(1)) } catch { break }
            }
        }
    }

    func suspendMap() {
        connectionGeneration = UUID()
        polling?.cancel()
        polling = nil
        connected = false
        catchingUp = state == .recording
        // Retain the Pi track cursor. The logger continues without the phone.
    }

    func shutDown() {
        suspendMap()
        UIApplication.shared.isIdleTimerDisabled = false
    }

    func configure(address: String, token: String) throws {
        guard state != .recording, state != .paused else { return }
        try PiConfiguration(address: address, token: token).save()
        suspendMap()
        source = nil
        receivedAt = nil
        notice = nil
        activateMap()
    }

    /// Persist only after the selected Pi authenticates and returns valid state.
    func connect(address: String, token: String) async throws {
        let config = PiConfiguration(address: address, token: token.trimmingCharacters(in: .whitespacesAndNewlines))
        let state: PiState = try await PiClient(configuration: config).get("v1/state")
        try Task.checkCancellation()
        guard self.state != .recording, self.state != .paused else { return }
        try configure(address: address, token: config.token)
        source = state
        receivedAt = .now
        connected = true
    }

    func start() {
        guard state != .recording else { return }
        guard let source, currentPoint(at: .now) != nil, source.ride != nil else {
            notice = "Start needs a fresh Pi GPS fix. Check the connection and move the receiver outdoors."
            return
        }
        recordingGeneration = UUID()
        let cutoff = source.timestamp + max(0, Date().timeIntervalSince(receivedAt ?? .now))
        accumulator.begin(source, reset: state != .paused, cutoff: cutoff)
        state = .recording
        notice = nil
        UIApplication.shared.isIdleTimerDisabled = true
    }

    func pause() {
        guard state == .recording else { return }
        recordingGeneration = UUID()
        state = .paused
        catchingUp = false
        UIApplication.shared.isIdleTimerDisabled = false
    }

    func finish() {
        recordingGeneration = UUID()
        state = .finished
        notice = nil
        catchingUp = false
        UIApplication.shared.isIdleTimerDisabled = false
    }

    private func refresh(client: PiClient, generation: UUID) async {
        do {
            let value: PiState = try await client.get("v1/state")
            try Task.checkCancellation()
            guard connectionGeneration == generation else { return }
            source = value
            receivedAt = .now
            connected = true
            notice = nil
            guard state == .recording else { return }
            guard value.mode == "GPS" else {
                pause()
                notice = "The Pi is serving replay data. Ride recording has been paused."
                return
            }
            guard value.storeId == accumulator.storeID else {
                pause()
                notice = "The Pi GPS database changed. Check the receiver, then resume."
                return
            }
            let recording = recordingGeneration
            // Limit each cycle to keep the UI responsive on a large catch-up.
            for _ in 0..<4 {
                guard let id = accumulator.rideID else { break }
                let page: PiTrackPage = try await client.get("v1/rides/\(id)/track", query: [
                    .init(name: "after", value: String(accumulator.cursor)), .init(name: "limit", value: "500")
                ])
                try Task.checkCancellation()
                guard connectionGeneration == generation, recordingGeneration == recording, state == .recording else { return }
                try accumulator.append(page)
                catchingUp = page.more
                if page.more { continue }
                if let nextID = value.ride?.id, nextID != id {
                    accumulator.switchLoggerRide(to: nextID)
                    catchingUp = true
                    continue
                }
                break
            }
        } catch {
            guard !Task.isCancelled, connectionGeneration == generation else { return }
            Self.logger.error("Pi request failed: \(error.localizedDescription, privacy: .public)")
            connected = false
            catchingUp = false
            notice = error is PiConnectionError ? error.localizedDescription
                : "Cannot reach the Pi. Check its GPS API and the address in Pi connection. For Tailscale, connect both devices; for local Wi-Fi, allow Argos’s Local Network access."
        }
    }

    func status(at now: Date) -> String {
        if let notice { return notice }
        guard connected, let source else { return "Connecting to Raspberry Pi…" }
        if source.mode != "GPS" { return "Pi replay data · live GPS required" }
        if source.importError != nil { return "Pi GPS logger needs attention" }
        guard currentPoint(at: now) != nil else { return "Pi connected · waiting for a fresh GPS fix" }
        if catchingUp { return "Pi GPS · syncing recorded ride points…" }
        switch state {
        case .recording: return "Pi GPS · recording ride"
        case .paused: return "Pi GPS · ride paused"
        case .finished: return "Pi GPS · ride complete"
        case .ready: return "Pi GPS · live position"
        }
    }
}
