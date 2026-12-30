import CoreLocation
import Foundation

/// One iPhone GPS sample as the Mac API's `POST /v1/session/points` accepts it.
struct PhoneGPSPoint: Codable, Equatable {
    let timeMs: Int64
    let latitude: Double
    let longitude: Double
    let accuracyM: Double
    var altitudeM: Double?
    var speedMps: Double?
    var courseDeg: Double?

    enum CodingKeys: String, CodingKey {
        case timeMs = "t_ms", latitude = "lat", longitude = "lon", accuracyM = "accuracy_m"
        case altitudeM = "altitude_m", speedMps = "speed_mps", courseDeg = "course_deg"
    }

    init(_ location: CLLocation) {
        timeMs = Int64((location.timestamp.timeIntervalSince1970 * 1000).rounded())
        latitude = location.coordinate.latitude
        longitude = location.coordinate.longitude
        accuracyM = location.horizontalAccuracy
        if location.verticalAccuracy > 0 { altitudeM = location.altitude }
        speedMps = location.speed
        courseDeg = location.course
        omitInvalidMeasurements()
    }

    /// A bad optional field, even in an older queue file, would invalidate the entire batch.
    fileprivate mutating func omitInvalidMeasurements() {
        if let altitudeM, !(-1000...20_000).contains(altitudeM) { self.altitudeM = nil }
        if let speedMps, !(0...100).contains(speedMps) { self.speedMps = nil }
        if let courseDeg, !(0..<360).contains(courseDeg) { self.courseDeg = nil }
    }
}

enum PhoneGPSUploadError: Error, Equatable {
    /// The server will never accept this batch (invalid, or not this rider's session); resending cannot help.
    case rejected
    /// The server found no receipt for this key and supplied its inclusive time bounds.
    case rejectedTimeWindow(ClosedRange<Int64>)
    case unavailable
}

/// One immutable request, including its retry identity. The key goes only in the HTTP header.
struct PhoneGPSBatch: Codable, Equatable {
    let key: UUID
    let sessionID: String
    let points: [PhoneGPSPoint]
}

@MainActor
struct PhoneGPSClient {
    var api: MacAPI

    init(session: RideSessionClient) { api = session.api }

    private struct Body: Encodable {
        /// nil outside a ride; the key is then left out.
        let sessionID: String?
        let points: [PhoneGPSPoint]
        enum CodingKeys: String, CodingKey { case sessionID = "session_id", points }
    }

    private struct Receipt: Decodable { let stored: Int }
    private struct TimeRejection: Decodable {
        struct Detail: Decodable {
            let code: String
            let minimum: Int64
            let maximum: Int64
            enum CodingKeys: String, CodingKey {
                case code, minimum = "min_t_ms", maximum = "max_t_ms"
            }
        }
        let error: Detail
    }

    /// The position outside a ride, for the other rider's map. A lost one is replaced by the next.
    func share(_ point: PhoneGPSPoint) async {
        _ = try? await api.post("v1/session/points", Body(sessionID: nil, points: [point]))
    }

    func send(_ batch: PhoneGPSBatch) async throws {
        do {
            let body = Body(sessionID: batch.sessionID, points: batch.points)
            let data = try await api.post("v1/session/points", body, idempotencyKey: batch.key)
            guard try MacAPI.decode(Receipt.self, from: data).stored == batch.points.count else {
                throw PhoneGPSUploadError.unavailable
            }
        } catch MacAPIError.status(let status, let body) where [400, 404, 409, 413].contains(status) {
            if status == 400, let detail = try? MacAPI.decode(TimeRejection.self, from: body).error,
               detail.code == "point_time_out_of_range", detail.minimum > 0,
               detail.maximum >= detail.minimum, detail.maximum - detail.minimum <= (7 * 86_400 + 120) * 1000 {
                throw PhoneGPSUploadError.rejectedTimeWindow(detail.minimum...detail.maximum)
            }
            throw PhoneGPSUploadError.rejected
        } catch { throw PhoneGPSUploadError.unavailable }
    }
}

/// Persists the active request and waiting points together before sending.
/// New arrivals and capacity trimming never change a request that may already be stored.
@MainActor
final class PhoneGPSUploader {
    struct Pending: Codable, Equatable {
        let sessionID: String
        var point: PhoneGPSPoint
    }

    private struct Snapshot: Codable {
        let active: PhoneGPSBatch?
        let waiting: [Pending]
    }

    nonisolated static let batchSize = 200
    nonisolated static let capacity = 20_000
    static let shareInterval = 3.0
    private static let uploadInterval = 1.0
    private(set) var waiting: [Pending]
    private(set) var active: PhoneGPSBatch?
    var pendingCount: Int { waiting.count + (active?.points.count ?? 0) }
    private let file: URL?
    private let send: (PhoneGPSBatch) async throws -> Void
    private let sendShared: ((PhoneGPSPoint) async -> Void)?
    private let now: () -> Date
    private var lastShare: Date?
    private var positionShare: Task<Void, Never>?
    private var upload: Task<Void, Never>?
    private var delayedFlush: Task<Void, Never>?
    private var forceAfterRequest = false
    private var nextAttempt = Date.distantPast
    private var retryDelay: TimeInterval = 1

    init(file: URL?, now: @escaping () -> Date = Date.init,
         share: ((PhoneGPSPoint) async -> Void)? = nil,
         send: @escaping (PhoneGPSBatch) async throws -> Void) {
        self.file = file
        self.sendShared = share
        self.now = now
        self.send = send
        let data = file.flatMap { try? Data(contentsOf: $0) }
        if let data, let snapshot = try? JSONDecoder().decode(Snapshot.self, from: data) {
            active = snapshot.active
            waiting = snapshot.waiting
        } else {
            // Earlier versions saved only the unkeyed list.
            waiting = data.flatMap { try? JSONDecoder().decode([Pending].self, from: $0) } ?? []
        }
        for index in waiting.indices { waiting[index].point.omitInvalidMeasurements() }
    }

    convenience init(userID: String, client: PhoneGPSClient) {
        let key = UserKey.hash(userID)
        let directory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Argos/PendingPhoneGPS", isDirectory: true)
        self.init(file: directory.appendingPathComponent(key + ".json"),
                  share: { await client.share($0) },
                  send: client.send)
    }

    deinit {
        positionShare?.cancel()
        upload?.cancel()
        delayedFlush?.cancel()
    }

    /// Leave the persisted batch for the next login. A late reply must never
    /// rewrite a file that the next uploader may already have opened.
    func stop() {
        positionShare?.cancel()
        positionShare = nil
        upload?.cancel()
        upload = nil
        delayedFlush?.cancel()
        delayedFlush = nil
        forceAfterRequest = false
    }

    func add(_ location: CLLocation, sessionID: String) {
        positionShare?.cancel()
        positionShare = nil
        waiting.append(Pending(sessionID: sessionID, point: PhoneGPSPoint(location)))
        if waiting.count > Self.capacity { waiting.removeFirst(waiting.count - Self.capacity) }
        save()
        flush()
    }

    /// Outside a ride only the newest position matters: sent at most every 3 s, never queued.
    func share(_ location: CLLocation) {
        guard let sendShared else { return }
        let date = now()
        if let lastShare, (0..<Self.shareInterval).contains(date.timeIntervalSince(lastShare)) { return }
        lastShare = date
        let point = PhoneGPSPoint(location)
        positionShare?.cancel()
        positionShare = Task {
            guard !Task.isCancelled else { return }
            await sendShared(point)
        }
    }

    /// A throttled point or a failed final upload may never see another GPS callback.
    private func scheduleFlush(after delay: TimeInterval) {
        guard delayedFlush == nil else { return }
        delayedFlush = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(delay)) } catch { return }
            guard !Task.isCancelled else { return }
            self?.delayedFlush = nil
            self?.flush(force: true)
        }
    }

    private func retryLater() {
        nextAttempt = now().addingTimeInterval(retryDelay)
        scheduleFlush(after: retryDelay)
        retryDelay = min(60, retryDelay * 2)
    }

    /// One request at a time. New fixes respect both the normal one-second
    /// interval and the outage backoff. A ride transition can still force a send.
    func flush(force: Bool = false) {
        guard upload == nil else {
            if force { forceAfterRequest = true }
            return
        }
        guard pendingCount > 0 else { return }
        let date = now()
        // With no failed batch, a delay over one second can only be a clock
        // rollback. Keep the outage backoff for an active retry.
        let delay = nextAttempt.timeIntervalSince(date)
        if !force, delay > 0, active != nil || delay <= Self.uploadInterval {
            scheduleFlush(after: min(60, delay))
            return
        }
        delayedFlush?.cancel()
        delayedFlush = nil
        nextAttempt = date.addingTimeInterval(Self.uploadInterval)
        if active == nil, let first = waiting.first {
            // Only partition a new batch. A retry keeps its exact points even if the cutoff moved.
            let cutoffMs = date.addingTimeInterval(-7 * 86_400).timeIntervalSince1970 * 1000
            let expired = Double(first.point.timeMs) < cutoffMs
            let points = waiting.prefix(Self.batchSize).prefix {
                $0.sessionID == first.sessionID && (Double($0.point.timeMs) < cutoffMs) == expired
            }.map(\.point)
            active = PhoneGPSBatch(key: UUID(), sessionID: first.sessionID, points: points)
            waiting.removeFirst(points.count)
        }
        // Losing a reply must never leave an unkeyed copy to be sent again after a relaunch.
        guard let batch = active else { return }
        guard save() else { retryLater(); return }
        forceAfterRequest = false
        upload = Task { [weak self, send] in
            guard !Task.isCancelled else { return }
            var replacement: PhoneGPSBatch?
            do {
                try await send(batch)
            } catch PhoneGPSUploadError.rejectedTimeWindow(let allowed) {
                // The cutoff can move across an immutable batch during an outage.
                // Only an explicit rejection allows a smaller request with a new key.
                let valid = batch.points.filter { allowed.contains($0.timeMs) }
                if !valid.isEmpty, valid.count < batch.points.count {
                    replacement = PhoneGPSBatch(key: UUID(), sessionID: batch.sessionID, points: valid)
                }
            } catch PhoneGPSUploadError.rejected {
                // A permanent rejection retires this key. Later points get their own request.
            } catch {
                guard let self, !Task.isCancelled else { return }
                upload = nil
                if forceAfterRequest { flush(force: true) }
                else { retryLater() }
                return
            }
            guard let self, !Task.isCancelled else { return }
            upload = nil
            retryDelay = 1
            active = replacement
            save()
            flush(force: true)
        }
    }

    @discardableResult private func save() -> Bool {
        guard let file else { return true }
        do {
            try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            let data = try JSONEncoder().encode(Snapshot(active: active, waiting: waiting))
            try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
            return true
        } catch { return false }
    }
}
