import SwiftUI
import CoreLocation
import OSLog

/// Owns the iPhone ride and an independent, supplementary Pi position feed.
@MainActor
final class PiRideTracker: ObservableObject {
    private static let logger = Logger(subsystem: "com.argos.ride", category: "PiConnection")
    enum State { case ready, recording, paused, finished }
    @Published private(set) var state: State = .ready
    @Published private(set) var metrics = RideMetrics()
    @Published private(set) var allRides: RideTotals
    @Published private(set) var phoneLocation: CLLocation?
    @Published private(set) var authorization: CLAuthorizationStatus
    @Published private(set) var phoneNotice: String?
    @Published private(set) var routeNotice: String?
    @Published private(set) var source: PiState?
    @Published private(set) var receivedAt: Date?
    @Published private(set) var connected = false
    @Published private(set) var notice: String?
    @Published private(set) var address = PiConfiguration.load().address
    @Published private(set) var sessionBusy = false
    @Published private(set) var sessionNotice: String?
    @Published private(set) var serverSession: ServerRideSession?
    private let sessionService: (any RideSessionService)?
    private let sessionStore: RideSessionStore?
    private let phoneGPS: PhoneGPSUploader?
    private let commentary: RideCommentator?
    private var sessionTask: Task<Void, Never>?
    private var startRequestID: String?
    private var recordedSessionID: String?
    private let phone: any PhoneLocationSource
    private let now: () -> Date
    private let totalsStore: RideTotalsStore?
    private let routeStore: RideRouteStore?
    private var lastRouteSave: Date?
    private let fetchPiState: (PiConfiguration) async throws -> PiState
    private var polling: Task<Void, Never>?
    private var connectionGeneration = UUID()
    private var recordingSince: Date?
    private var foreground = true
    private var phoneRequested = false
    private var running = true

    init(phone: (any PhoneLocationSource)? = nil, now: @escaping () -> Date = Date.init,
         totalsStore: RideTotalsStore? = nil, routeStore: RideRouteStore? = nil,
         fetchPiState: ((PiConfiguration) async throws -> PiState)? = nil,
         sessionService: (any RideSessionService)? = nil, sessionStore: RideSessionStore? = nil,
         phoneGPS: PhoneGPSUploader? = nil, commentary: RideCommentator? = nil) {
        self.sessionService = sessionService
        self.phoneGPS = phoneGPS
        self.commentary = commentary
        self.sessionStore = sessionStore
        startRequestID = sessionStore?.pendingStartID
        let locationSource = phone ?? PhoneMapLocation()
        self.phone = locationSource
        self.now = now
        self.totalsStore = totalsStore
        self.routeStore = routeStore
        allRides = totalsStore?.load() ?? RideTotals()
        if let ride = routeStore?.load(), !ride.segments.isEmpty {
            metrics = RideMetrics(recordedRide: ride)
            state = ride.finished ? .finished : .paused
            recordedSessionID = ride.sessionID
        }
        self.fetchPiState = fetchPiState ?? { @MainActor configuration in
            guard PiConfiguration.usesFeed else { return try await PiClient(configuration: configuration).get("v1/state") }
            // The Pi pushes its position; wait briefly for the first datagram after the listener starts.
            let listening = PiFeed.shared.subscribe { _ in }
            defer { PiFeed.shared.unsubscribe(listening) }
            let device = PiFeed.device(for: configuration.address)
            for attempt in 0..<4 {
                if let state = PiFeed.shared.state(device: device)?.position(now: .now), !state.stale { return state }
                if attempt < 3 { try await Task.sleep(for: .milliseconds(500)) }
            }
            throw PiFeedError.silent
        }
        authorization = locationSource.authorization
        locationSource.onLocations = { [weak self] in self?.receivePhoneLocations($0) }
        locationSource.onAuthorization = { [weak self] status in
            guard let self else { return }
            self.authorization = status
            if !self.phoneAuthorized {
                self.phoneLocation = nil
                self.metrics.breakContinuity()
            }
            self.updatePhoneCapture()
        }
        locationSource.onFailure = { [weak self] in
            guard let self, self.running else { return }
            self.phoneLocation = nil
            self.metrics.breakContinuity()
            self.phoneNotice = "iPhone GPS unavailable · waiting for a fresh location"
        }
        commentary?.start(isRecording: { [weak self] in self?.state == .recording },
                          uwb: { [weak self] in
                              RideCommentator.uwbDistance(PiFeed.shared.state(device: PiFeed.device(for: self?.address ?? "")))
                          })
    }

    var phoneAuthorized: Bool {
        authorization == .authorizedWhenInUse || authorization == .authorizedAlways
    }

    func requestPhoneAccess() {
        phoneRequested = true
        authorization = phone.authorization
        phone.requestAccess()
        updatePhoneCapture()
    }

    private func updatePhoneCapture() {
        guard running, phoneRequested, phoneAuthorized, foreground || state == .recording else {
            phone.stop()
            return
        }
        phone.start(background: state == .recording)
    }

    func currentPhoneLocation(at date: Date) -> CLLocation? {
        guard phoneAuthorized, let phoneLocation, RideMetrics.isUsable(phoneLocation, now: date) else { return nil }
        return phoneLocation
    }

    private func receivePhoneLocations(_ locations: [CLLocation]) {
        guard running, phoneRequested, phoneAuthorized, foreground || state == .recording else { return }
        let date = now()
        for location in locations.sorted(by: { $0.timestamp < $1.timestamp }) {
            // Delayed callbacks must never include travel before Start or Resume.
            if state == .recording, let recordingSince, location.timestamp < recordingSince { continue }
            if let previous = phoneLocation, location.timestamp <= previous.timestamp { continue }
            guard RideMetrics.isUsable(location, now: date) else {
                phoneLocation = nil
                metrics.breakContinuity()
                continue
            }
            if state == .recording {
                let previousDistance = metrics.distanceMeters
                let previousMovingTime = metrics.movingSeconds
                guard metrics.ingest(location, now: date) else {
                    phoneLocation = nil
                    continue
                }
                // The same points that count toward the ride are stored on the server.
                if let session = serverSession, session.status == "recording" {
                    phoneGPS?.add(location, sessionID: session.id)
                }
                var updated = allRides
                updated.add(distance: metrics.distanceMeters - previousDistance,
                            movingTime: metrics.movingSeconds - previousMovingTime,
                            maximumSpeed: metrics.maximumSpeedMetersPerSecond)
                if updated != allRides {
                    allRides = updated
                    totalsStore?.save(updated)
                }
            }
            phoneLocation = location
            phoneNotice = nil
        }
        if state == .recording { saveRoute() }
    }

    private func saveRoute(force: Bool = false) {
        guard let routeStore else { return }
        let date = now()
        guard force || lastRouteSave == nil || date.timeIntervalSince(lastRouteSave!) >= 5 else { return }
        do {
            try routeStore.save(RecordedRide(metrics: metrics, finished: state == .finished, sessionID: recordedSessionID))
            lastRouteSave = date
            routeNotice = nil
        } catch {
            routeNotice = "Could not save this route on your iPhone."
            Self.logger.error("Route save failed: \(error.localizedDescription, privacy: .public)")
        }
    }

    /// Optional Pi marker only. Never contributes to the iPhone ride totals.
    func currentPoint(at date: Date) -> PiPoint? {
        guard connected, let source, let receivedAt else { return nil }
        return source.livePoint(receivedAt: receivedAt, now: date)
    }

    func currentSpeed(at date: Date) -> Double? {
        guard state == .recording, currentPhoneLocation(at: date) != nil else { return nil }
        return metrics.currentKilometersPerHour(at: date)
    }

    func activateMap() {
        refreshSession()
        foreground = true
        running = true
        updatePhoneCapture()
        guard polling == nil else { return }
        do { try PiConfiguration.importProvisioningFile() }
        catch { notice = error.localizedDescription }
        let config = PiConfiguration.load()
        address = config.address
        let generation = UUID()
        connectionGeneration = generation
        polling = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh(configuration: config, generation: generation)
                do { try await Task.sleep(for: .seconds(1)) } catch { break }
            }
        }
    }

    func suspendMap() {
        saveRoute(force: true)
        foreground = false
        connectionGeneration = UUID()
        polling?.cancel()
        polling = nil
        connected = false
        // An active iPhone ride continues with background location updates.
        updatePhoneCapture()
    }

    func shutDown() {
        sessionTask?.cancel()
        commentary?.stop()
        running = false
        suspendMap()
        phoneLocation = nil
        metrics.breakContinuity()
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
        let state = try await fetchPiState(config)
        try Task.checkCancellation()
        guard self.state != .recording, self.state != .paused else { return }
        try configure(address: address, token: config.token)
        source = state
        receivedAt = now()
        connected = true
    }

    func start() {
        guard running, foreground, state != .recording, !sessionBusy else { return }
        requestPhoneAccess()
        guard phoneAuthorized else {
            phoneNotice = "Allow iPhone location access to record a ride."
            return
        }
        let date = now()
        guard currentPhoneLocation(at: date) != nil else {
            phoneNotice = "Start needs a fresh iPhone GPS fix. Wait for a location, then tap Start or Resume."
            return
        }
        if sessionService != nil {
            changeSession(serverSession?.status == "paused" ? "resume" : "start")
            return
        }
        if state != .paused { metrics = RideMetrics() }
        metrics.breakContinuity()
        recordingSince = date
        state = .recording
        lastRouteSave = nil
        saveRoute(force: true)
        lastRouteSave = nil
        phoneNotice = nil
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = true
    }

    func pause() {
        guard state == .recording, !sessionBusy else { return }
        if sessionService != nil { changeSession("pause"); return }
        state = .paused
        recordingSince = nil
        metrics.breakContinuity()
        saveRoute(force: true)
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = false
    }

    func finish() {
        guard !sessionBusy else { return }
        if sessionService != nil { changeSession("finish"); return }
        state = .finished
        recordingSince = nil
        phoneNotice = nil
        metrics.breakContinuity()
        saveRoute(force: true)
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = false
    }

    func refreshSession() {
        guard let service = sessionService, !sessionBusy else { return }
        sessionBusy = true
        sessionTask = Task { [weak self] in
            guard let self else { return }
            defer { self.sessionBusy = false }
            do {
                if let session = try await service.current() {
                    try Task.checkCancellation()
                    self.acceptSession(session)
                }
                self.sessionNotice = nil
            } catch {
                guard !Task.isCancelled else { return }
                self.sessionNotice = "Could not confirm the saved session. Try again when connected."
            }
        }
    }

    private func changeSession(_ action: String) {
        guard let service = sessionService, !sessionBusy else { return }
        let command: RideSessionCommand
        if action == "start" {
            if startRequestID == nil { startRequestID = UUID().uuidString.lowercased() }
            sessionStore?.saveStart(startRequestID)
            command = RideSessionCommand(action: action, requestID: startRequestID)
        } else {
            guard let current = serverSession else {
                sessionNotice = "No saved session is available. Connect and try again."
                refreshSession()
                return
            }
            command = RideSessionCommand(action: action, sessionID: current.id, revision: current.revision)
        }
        sessionBusy = true
        sessionNotice = nil
        sessionTask = Task { [weak self] in
            guard let self else { return }
            defer { self.sessionBusy = false }
            do {
                let session = try await service.send(command)
                try Task.checkCancellation()
                self.acceptSession(session)
                self.startRequestID = nil
                self.sessionStore?.saveStart(nil)
            } catch {
                guard !Task.isCancelled else { return }
                self.sessionNotice = error.localizedDescription
                if case RideSessionError.conflict = error,
                   let latest = try? await service.current() {
                    self.acceptSession(latest)
                }
            }
        }
    }

    private func acceptSession(_ session: ServerRideSession) {
        let next: State
        switch session.status {
        case "recording": next = .recording
        case "paused": next = .paused
        case "finished": next = .finished
        default: sessionNotice = "The server returned an unknown session state."; return
        }
        let changedRide = recordedSessionID != session.id
        if changedRide { metrics = RideMetrics() }
        if changedRide || state != next {
            metrics.breakContinuity()
            recordingSince = next == .recording ? now() : nil
        }
        recordedSessionID = session.id
        startRequestID = nil
        sessionStore?.saveStart(nil)
        if next == .recording { requestPhoneAccess() }
        serverSession = session
        state = next
        phoneGPS?.flush(force: true)
        phoneNotice = nil
        saveRoute(force: true)
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = state == .recording
    }

    private func refresh(configuration: PiConfiguration, generation: UUID) async {
        do {
            let value = try await fetchPiState(configuration)
            try Task.checkCancellation()
            guard connectionGeneration == generation else { return }
            source = value
            receivedAt = now()
            connected = true
            notice = nil
        } catch {
            guard !Task.isCancelled, connectionGeneration == generation else { return }
            Self.logger.error("Pi request failed: \(error.localizedDescription, privacy: .public)")
            connected = false
            notice = error is PiConnectionError || error is PiFeedError ? error.localizedDescription
                : "Optional Pi unavailable. Check its address and network connection. iPhone ride tracking is independent."
        }
    }

    func piStatus(at date: Date) -> String {
        if let notice { return notice }
        guard connected, let source else { return "Optional Pi not connected" }
        if source.mode != "GPS" { return "Pi replay data · supplementary position unavailable" }
        if source.importError != nil { return "Pi GPS logger needs attention" }
        guard currentPoint(at: date) != nil else { return "Pi connected · waiting for a fresh GPS fix" }
        return "Supplementary Pi GPS available"
    }

    func status(at date: Date) -> String {
        if sessionBusy { return "Saving session…" }
        if let sessionNotice { return sessionNotice }
        if let routeNotice { return routeNotice }
        if authorization == .denied || authorization == .restricted {
            return "iPhone location access is off · enable it in Settings"
        }
        if state == .paused { return "iPhone GPS · ride paused" }
        if state == .finished { return "iPhone GPS · ride complete" }
        if let phoneNotice { return phoneNotice }
        guard currentPhoneLocation(at: date) != nil else { return "iPhone GPS · waiting for a fresh location" }
        return state == .recording ? "iPhone GPS · recording ride" : "iPhone GPS · ready to start"
    }
}
