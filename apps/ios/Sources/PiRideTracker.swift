import SwiftUI
import Combine
import CoreLocation
import OSLog

/// Owns the iPhone ride: its state and server session, the phone's GPS, and the saved route.
/// The supplementary Pi position is `PiPositionPoller`'s; the views reach it through this type.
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
    @Published private(set) var sessionBusy = false
    @Published private(set) var sessionNotice: String?
    @Published private(set) var serverSession: ServerRideSession?
    /// Reconnecting with a new token can leave the Pi address unchanged.
    @Published private(set) var piConfigurationRevision = 0
    private let sessionService: (any RideSessionService)?
    private let sessionStore: RideSessionStore?
    private let phoneGPS: PhoneGPSUploader?
    private let commentary: RideCommentator?
    private let narrationService: (any RideNarrationService)?
    private var sessionTask: Task<Void, Never>?
    private var recordingCheck: Task<Void, Never>?
    private var lastRecordingCheck: Date?
    private var startRequestID: String?
    private var recordedSessionID: String?
    private let phone: any PhoneLocationSource
    private let now: () -> Date
    private let totalsStore: RideTotalsStore?
    private let routeStore: RideRouteStore?
    private var lastRouteSave: Date?
    private let pi: PiPositionPoller
    private var piChanges: AnyCancellable?
    private var recordingSince: Date?
    private var foreground = true
    private var phoneRequested = false
    private var running = true

    init(phone: (any PhoneLocationSource)? = nil, now: @escaping () -> Date = Date.init,
         totalsStore: RideTotalsStore? = nil, routeStore: RideRouteStore? = nil,
         fetchPiState: ((PiConfiguration) async throws -> PiState)? = nil,
         sessionService: (any RideSessionService)? = nil, sessionStore: RideSessionStore? = nil,
         phoneGPS: PhoneGPSUploader? = nil, commentary: RideCommentator? = nil,
         narrationService: (any RideNarrationService)? = nil) {
        self.sessionService = sessionService
        self.phoneGPS = phoneGPS
        self.commentary = commentary
        self.narrationService = narrationService
        self.sessionStore = sessionStore
        startRequestID = sessionStore?.pendingStartID
        let locationSource = phone ?? PhoneMapLocation()
        self.phone = locationSource
        self.now = now
        self.totalsStore = totalsStore
        self.routeStore = routeStore
        allRides = totalsStore?.load() ?? RideTotals()
        // A server can confirm Start before the first iPhone fix arrives.
        if let ride = routeStore?.load(), !ride.segments.isEmpty || ride.sessionID != nil {
            metrics = RideMetrics(recordedRide: ride)
            state = ride.finished ? .finished : .paused
            recordedSessionID = ride.sessionID
        }
        pi = PiPositionPoller(now: now, fetch: fetchPiState)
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
            if self.state == .ready || self.state == .recording {
                self.phoneNotice = "iPhone GPS unavailable · waiting for a fresh location"
            }
        }
        // The views observe this type, so the Pi's changes are announced as its own.
        piChanges = pi.objectWillChange.sink { [weak self] in self?.objectWillChange.send() }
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
        let previousSegments = metrics.segments.count
        // A corrected phone clock may now precede the last fix or even Start.
        // Keep the start boundary so a cached fix cannot bridge this change.
        if let previous = phoneLocation, previous.timestamp.timeIntervalSince(date) > RideMetrics.futureTolerance {
            phoneLocation = nil
        }
        if let recordingSince, recordingSince > date {
            self.recordingSince = date
            metrics.breakContinuity()
        }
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
                guard metrics.ingest(location, now: date, account: serverSession == nil ? nil : allRides) else {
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
            } else {
                // Outside a ride the other rider still sees this phone's position.
                phoneGPS?.share(location)
            }
            phoneLocation = location
            phoneNotice = nil
        }
        // Checkpoint the first fix after Start or Resume immediately.
        if state == .recording {
            saveRoute(force: metrics.segments.count != previousSegments)
            checkRecording(at: date)
        }
    }

    private func saveRoute(force: Bool = false) {
        guard let routeStore else { return }
        let date = now()
        if !force, let lastRouteSave, (0..<5).contains(date.timeIntervalSince(lastRouteSave)) { return }
        do {
            try routeStore.save(RecordedRide(metrics: metrics, finished: state == .finished, sessionID: recordedSessionID))
            lastRouteSave = date
            routeNotice = nil
        } catch {
            routeNotice = "Could not save this route on your iPhone."
            Self.logger.error("Route save failed: \(error.localizedDescription, privacy: .public)")
        }
    }

    func currentSpeed(at date: Date) -> Double? {
        guard state == .recording, currentPhoneLocation(at: date) != nil else { return nil }
        return metrics.currentKilometersPerHour(at: date)
    }

    func narrationSnapshot(at date: Date = .now) throws -> RideNarrationBody {
        guard state == .recording || state == .paused, let session = serverSession,
              session.status == "recording" || session.status == "paused",
              let id = UUID(uuidString: session.id) else { throw RideNarrationError.noRide }
        return try RideNarrationBody(sessionID: id, distanceMeters: metrics.distanceMeters,
            movingSeconds: metrics.movingSeconds, currentSpeedKmh: currentSpeed(at: date),
            maximumSpeedKmh: metrics.maximumKilometersPerHour ?? 0)
    }

    func narrate(_ body: RideNarrationBody) async throws -> RideNarrationReply {
        guard let narrationService else { throw RideNarrationError.configuration }
        return try await narrationService.narrate(body)
    }

    func setNarrationActive(_ active: Bool) { commentary?.setNarrationActive(active) }

    // MARK: Pi position (see PiPositionPoller)

    var connected: Bool { pi.connected }
    var address: String { pi.address }
    /// Optional Pi marker only. Never contributes to the iPhone ride totals.
    func currentPoint(at date: Date) -> PiPoint? { pi.currentPoint(at: date) }
    func piStatus(at date: Date) -> String { pi.status(at: date) }

    func activateMap() {
        refreshSession()
        foreground = true
        running = true
        updatePhoneCapture()
        pi.start()
    }

    func suspendMap() {
        saveRoute(force: true)
        foreground = false
        pi.stop()
        // An active iPhone ride continues with background location updates.
        updatePhoneCapture()
    }

    func shutDown() {
        sessionTask?.cancel()
        cancelRecordingCheck()
        phoneGPS?.stop()
        commentary?.stop()
        running = false
        suspendMap()
        phoneLocation = nil
        metrics.breakContinuity()
        UIApplication.shared.isIdleTimerDisabled = false
    }

    /// UDP shows the sensor is reachable. Only the read-only team request
    /// can validate the candidate token before it replaces the saved one.
    func connect(address: String, token: String, transport: URLSession? = nil,
                 save: (PiConfiguration) throws -> Void = { try $0.save() }) async throws {
        let config = PiConfiguration(address: address, token: token.trimmingCharacters(in: .whitespacesAndNewlines))
        guard !config.token.isEmpty else { throw PiConnectionError.missingToken }
        let state = try await pi.fetch(config)
        let receivedAt = now()
        try Task.checkCancellation()
        let _: TeamSnapshot = try await PiClient(configuration: config, transport: transport).get("v1/team")
        try Task.checkCancellation()
        guard running, foreground, self.state != .recording, self.state != .paused else { throw CancellationError() }
        try save(config)
        pi.stop()
        pi.forget()
        pi.start(configuration: config)
        pi.accept(state, receivedAt: receivedAt)
        piConfigurationRevision += 1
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
            // A locally restored route is paused until we confirm its current revision.
            // An offline relaunch must never turn a tap on Resume into a new Start.
            if state == .paused, serverSession == nil, let recordedSessionID {
                refreshSession(resuming: recordedSessionID)
                return
            }
            changeSession(serverSession?.status == "paused" ? "resume" : "start")
            return
        }
        if state != .paused { metrics = RideMetrics() }
        metrics.breakContinuity()
        recordingSince = date
        state = .recording
        applyRideState()
    }

    func pause() {
        guard state == .recording, !sessionBusy else { return }
        if sessionService != nil { changeSession("pause"); return }
        state = .paused
        recordingSince = nil
        metrics.breakContinuity()
        applyRideState()
    }

    func finish() {
        guard !sessionBusy else { return }
        if sessionService != nil { changeSession("finish"); return }
        state = .finished
        recordingSince = nil
        metrics.breakContinuity()
        applyRideState()
    }

    /// Location callbacks run while the screen is locked. Never block capture
    /// or a rider's own controls on this best-effort, single-flight check.
    private func checkRecording(at date: Date) {
        guard let service = sessionService, let expected = serverSession, !sessionBusy, recordingCheck == nil else { return }
        if let lastRecordingCheck, (0..<5).contains(date.timeIntervalSince(lastRecordingCheck)) { return }
        lastRecordingCheck = date
        recordingCheck = Task { [weak self] in
            let session = try? await service.session(id: expected.id)
            guard let self, !Task.isCancelled else { return }
            self.recordingCheck = nil
            guard self.running, self.state == .recording, !self.sessionBusy, self.serverSession == expected,
                  let session, session.id == expected.id, session.revision > expected.revision else { return }
            self.acceptSession(session)
            self.phoneGPS?.flush(force: true)
        }
    }

    private func cancelRecordingCheck() {
        recordingCheck?.cancel()
        recordingCheck = nil
    }

    /// The rider may already have started a different ride on another device.
    /// Only the old ride's own stop time can correct its contribution to totals.
    private func latestSession(using service: any RideSessionService) async throws -> ServerRideSession? {
        let current = try await service.current()
        try Task.checkCancellation()
        if let current, let id = recordedSessionID, id != current.id, !metrics.pending.steps.isEmpty,
           let previous = try await service.session(id: id), previous.id == id, previous.status == "finished" {
            try Task.checkCancellation()
            acceptSession(previous)
        }
        try Task.checkCancellation()
        return current
    }

    func refreshSession(resuming sessionID: String? = nil) {
        guard let service = sessionService, !sessionBusy else { return }
        cancelRecordingCheck()
        // A restored upload already has a confirmed ride ID. It need not wait
        // for the current ride lookup, which may fail or return no session.
        phoneGPS?.flush(force: true)
        sessionBusy = true
        sessionTask = Task { [weak self] in
            guard let self else { return }
            do {
                let current = try await self.latestSession(using: service)
                try Task.checkCancellation()
                self.sessionBusy = false
                self.sessionNotice = nil
                if let session = current {
                    self.acceptSession(session)
                    if session.id == sessionID, session.status == "paused" {
                        self.start() // Recheck foreground, permission and fix freshness after the lookup.
                    }
                } else if self.state == .paused, self.serverSession == nil, self.recordedSessionID != nil {
                    self.state = .ready
                    self.sessionNotice = "The saved ride is no longer on the server. Tap Start to begin a new ride."
                }
            } catch {
                self.sessionBusy = false
                guard !Task.isCancelled else { return }
                self.sessionNotice = "Could not confirm the saved session. Try again when connected."
            }
        }
    }

    private func changeSession(_ action: String) {
        guard let service = sessionService, !sessionBusy else { return }
        cancelRecordingCheck()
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
                self.phoneGPS?.flush(force: true)
            } catch {
                guard !Task.isCancelled else { return }
                self.sessionNotice = error.localizedDescription
                if case RideSessionError.conflict = error,
                   let latest = try? await self.latestSession(using: service), !Task.isCancelled {
                    self.acceptSession(latest)
                    self.phoneGPS?.flush(force: true)
                }
            }
        }
    }

    private func acceptSession(_ session: ServerRideSession) {
        if let current = serverSession, current.id == session.id, session.revision < current.revision { return }
        let next: State
        switch session.status {
        case "recording": next = .recording
        case "paused": next = .paused
        case "finished": next = .finished
        default: sessionNotice = "The server returned an unknown session state."; return
        }
        let changedRide = recordedSessionID != session.id
        if changedRide {
            metrics = RideMetrics()
        } else {
            // Database intervals include Stop and exclude the instant of Pause.
            let cutoff = next == .finished ? session.stoppedAtMs :
                next == .paused ? session.pausedAtMs.flatMap { $0 > 0 ? $0 - 1 : nil } : nil
            if let cutoff, let corrected = metrics.reconcile(through: cutoff) {
                allRides = corrected
                totalsStore?.save(corrected)
            }
        }
        lastRecordingCheck = next == .recording ? now() : nil
        // A different client can pause and resume between two refreshes.
        if changedRide || state != next || serverSession?.revision != session.revision {
            metrics.breakContinuity()
            recordingSince = next == .recording ? now() : nil
        }
        recordedSessionID = session.id
        startRequestID = nil
        sessionStore?.saveStart(nil)
        if next == .recording { requestPhoneAccess() }
        serverSession = session
        state = next
        applyRideState()
    }

    private func applyRideState() {
        phoneNotice = nil
        saveRoute(force: true)
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = state == .recording
    }

    /// The Navigation banner; nil hides it.
    func status(at date: Date) -> String? {
        if sessionBusy { return "Saving session…" }
        if let sessionNotice { return sessionNotice }
        if let routeNotice { return routeNotice }
        if authorization == .denied || authorization == .restricted {
            return "iPhone location access is off · enable it in Settings"
        }
        return phoneNotice
    }
}
