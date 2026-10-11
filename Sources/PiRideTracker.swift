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
         fetchPiState: ((PiConfiguration) async throws -> PiState)? = nil) {
        let locationSource = phone ?? PhoneMapLocation()
        self.phone = locationSource
        self.now = now
        self.totalsStore = totalsStore
        self.routeStore = routeStore
        allRides = totalsStore?.load() ?? RideTotals()
        if let ride = routeStore?.load(), !ride.segments.isEmpty {
            metrics = RideMetrics(recordedRide: ride)
            state = ride.finished ? .finished : .paused
        }
        self.fetchPiState = fetchPiState ?? { try await PiClient(configuration: $0).get("v1/state") }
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
            try routeStore.save(RecordedRide(metrics: metrics, finished: state == .finished))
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
        guard running, foreground, state != .recording else { return }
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
        guard state == .recording else { return }
        state = .paused
        recordingSince = nil
        metrics.breakContinuity()
        saveRoute(force: true)
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = false
    }

    func finish() {
        state = .finished
        recordingSince = nil
        phoneNotice = nil
        metrics.breakContinuity()
        saveRoute(force: true)
        updatePhoneCapture()
        UIApplication.shared.isIdleTimerDisabled = false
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
            notice = error is PiConnectionError ? error.localizedDescription
                : "Optional Pi unavailable. Check its GPS API, address and network connection. iPhone ride tracking is independent."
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
