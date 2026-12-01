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

    /// Core Location reports unknown altitude, speed and course as negative accuracy or value; those are left out.
    init(_ location: CLLocation) {
        timeMs = Int64((location.timestamp.timeIntervalSince1970 * 1000).rounded())
        latitude = location.coordinate.latitude
        longitude = location.coordinate.longitude
        accuracyM = location.horizontalAccuracy
        if location.verticalAccuracy > 0, location.altitude.isFinite { altitudeM = location.altitude }
        if location.speed >= 0, location.speed.isFinite { speedMps = location.speed }
        if location.course >= 0, location.course < 360 { courseDeg = location.course }
    }
}

enum PhoneGPSUploadError: Error {
    /// The server will never accept this batch (invalid, or not this rider's session); resending cannot help.
    case rejected
    case unavailable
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

    /// The position outside a ride, for the other rider's map. A lost one is replaced by the next.
    func share(_ point: PhoneGPSPoint) async {
        _ = try? await api.post("v1/session/points", Body(sessionID: nil, points: [point]))
    }

    func send(sessionID: String, points: [PhoneGPSPoint]) async throws {
        do { try await api.post("v1/session/points", Body(sessionID: sessionID, points: points)) }
        catch MacAPIError.configuration { throw PhoneGPSUploadError.rejected }
        catch MacAPIError.status(let status, _) where [400, 404, 413].contains(status) { throw PhoneGPSUploadError.rejected }
        catch { throw PhoneGPSUploadError.unavailable }
    }
}

/// Sends ride GPS as it arrives, about once a second; points wait on disk through outages.
/// The server appends without deduplication, so a batch is removed only after a confirmed reply.
/// The file always equals `pending`: it is rewritten after every change, so a killed app loses no point.
@MainActor
final class PhoneGPSUploader {
    struct Pending: Codable, Equatable {
        let sessionID: String
        let point: PhoneGPSPoint
    }

    static let batchSize = 200
    static let capacity = 20_000
    static let shareInterval = 3.0
    private(set) var pending: [Pending]
    private let file: URL?
    private let send: (String, [PhoneGPSPoint]) async throws -> Void
    private let sendShared: ((PhoneGPSPoint) async -> Void)?
    private let now: () -> Date
    private var lastShare: Date?
    /// How many points at the front of `pending` are in the request now being sent; nil while idle.
    private var inFlight: Int?
    private var lastAttempt: Date?

    init(file: URL?, now: @escaping () -> Date = Date.init,
         share: ((PhoneGPSPoint) async -> Void)? = nil,
         send: @escaping (String, [PhoneGPSPoint]) async throws -> Void) {
        self.file = file
        self.sendShared = share
        self.now = now
        self.send = send
        pending = file.flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode([Pending].self, from: $0) } ?? []
    }

    convenience init(userID: String, client: PhoneGPSClient) {
        let key = UserKey.hash(userID)
        let directory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Argos/PendingPhoneGPS", isDirectory: true)
        self.init(file: directory.appendingPathComponent(key + ".json"),
                  share: { await client.share($0) },
                  send: { try await client.send(sessionID: $0, points: $1) })
    }

    func add(_ location: CLLocation, sessionID: String) {
        pending.append(Pending(sessionID: sessionID, point: PhoneGPSPoint(location)))
        // During a very long outage the oldest points give way to the newest.
        // Those may be points of the open request, which then has fewer left to remove.
        let excess = pending.count - Self.capacity
        if excess > 0 {
            pending.removeFirst(excess)
            if let count = inFlight { inFlight = max(0, count - excess) }
        }
        save()
        flush()
    }

    /// Outside a ride only the newest position matters: sent at most every 3 s, never queued.
    func share(_ location: CLLocation) {
        let date = now()
        if let lastShare, date.timeIntervalSince(lastShare) < Self.shareInterval { return }
        lastShare = date
        let point = PhoneGPSPoint(location)
        Task { await sendShared?(point) }
    }

    /// One request at a time, at most one a second unless `force` (ride paused, finished or restored).
    func flush(force: Bool = false) {
        guard inFlight == nil, let first = pending.first else { return }
        let date = now()
        if !force, let lastAttempt, date.timeIntervalSince(lastAttempt) < 1 { return }
        lastAttempt = date
        let batch = Array(pending.prefix { $0.sessionID == first.sessionID }.prefix(Self.batchSize))
        inFlight = batch.count
        Task {
            var outcome: Result<Void, Error> = .success(())
            do { try await send(first.sessionID, batch.map(\.point)) } catch { outcome = .failure(error) }
            let sent = inFlight ?? 0
            inFlight = nil
            switch outcome {
            case .success, .failure(PhoneGPSUploadError.rejected):
                // Points are only appended at the back and trimmed at the front,
                // so what is left of the batch is still the front of the queue.
                pending.removeFirst(sent)
                save()
                if !pending.isEmpty { flush(force: true) }
            case .failure:
                break // Nothing changed; the points stay queued and on disk for the next attempt.
            }
        }
    }

    private func save() {
        guard let file else { return }
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(pending).write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }
}
