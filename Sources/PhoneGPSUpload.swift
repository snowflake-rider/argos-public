import CoreLocation
import CryptoKit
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
    var endpoint: URL?
    var transport: URLSession = .shared
    var token: () async throws -> String

    init(session: RideSessionClient) {
        endpoint = session.endpoint?.appendingPathComponent("points")
        token = session.token
    }

    private struct Body: Encodable {
        let sessionID: String
        let points: [PhoneGPSPoint]
        enum CodingKeys: String, CodingKey { case sessionID = "session_id", points }
    }

    func send(sessionID: String, points: [PhoneGPSPoint]) async throws {
        guard let endpoint else { throw PhoneGPSUploadError.rejected }
        var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        guard let bearer = try? await token(),
              let body = try? JSONEncoder().encode(Body(sessionID: sessionID, points: points)) else {
            throw PhoneGPSUploadError.unavailable
        }
        request.setValue("Bearer " + bearer, forHTTPHeaderField: "Authorization")
        request.httpBody = body
        guard let (_, response) = try? await transport.data(for: request),
              let status = (response as? HTTPURLResponse)?.statusCode else { throw PhoneGPSUploadError.unavailable }
        if status == 200 { return }
        throw [400, 404, 413].contains(status) ? PhoneGPSUploadError.rejected : PhoneGPSUploadError.unavailable
    }
}

/// Sends ride GPS as it arrives, about once a second; points wait on disk through outages.
/// The server appends without deduplication, so a batch is removed only after a confirmed reply.
@MainActor
final class PhoneGPSUploader {
    struct Pending: Codable, Equatable {
        let sessionID: String
        let point: PhoneGPSPoint
    }

    static let batchSize = 200
    static let capacity = 20_000
    private(set) var pending: [Pending]
    private let file: URL?
    private let send: (String, [PhoneGPSPoint]) async throws -> Void
    private let now: () -> Date
    private var sending = false
    private var lastAttempt: Date?
    private var unsaved = 0

    init(file: URL?, now: @escaping () -> Date = Date.init,
         send: @escaping (String, [PhoneGPSPoint]) async throws -> Void) {
        self.file = file
        self.now = now
        self.send = send
        pending = file.flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode([Pending].self, from: $0) } ?? []
    }

    convenience init(userID: String, client: PhoneGPSClient) {
        let key = SHA256.hash(data: Data(userID.utf8)).map { String(format: "%02x", $0) }.joined()
        let directory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Argos/PendingPhoneGPS", isDirectory: true)
        self.init(file: directory.appendingPathComponent(key + ".json"),
                  send: { try await client.send(sessionID: $0, points: $1) })
    }

    func add(_ location: CLLocation, sessionID: String) {
        pending.append(Pending(sessionID: sessionID, point: PhoneGPSPoint(location)))
        // During a very long outage the oldest points give way to the newest.
        if pending.count > Self.capacity { pending.removeFirst(pending.count - Self.capacity) }
        // A healthy connection empties the queue each second; only a backlog is worth writing to disk.
        unsaved += 1
        if unsaved >= 10 { save() }
        flush()
    }

    /// One request at a time, at most one a second unless `force` (ride paused, finished or restored).
    func flush(force: Bool = false) {
        guard !sending, let first = pending.first else { return }
        let date = now()
        if !force, let lastAttempt, date.timeIntervalSince(lastAttempt) < 1 { return }
        lastAttempt = date
        let batch = Array(pending.prefix { $0.sessionID == first.sessionID }.prefix(Self.batchSize))
        sending = true
        Task {
            var outcome: Result<Void, Error> = .success(())
            do { try await send(first.sessionID, batch.map(\.point)) } catch { outcome = .failure(error) }
            sending = false
            switch outcome {
            case .success, .failure(PhoneGPSUploadError.rejected):
                // New points are only appended, so the batch is still the front of the queue.
                pending.removeFirst(min(batch.count, pending.count))
                save()
                if !pending.isEmpty { flush(force: true) }
            case .failure:
                save()
            }
        }
    }

    private func save() {
        unsaved = 0
        guard let file else { return }
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(pending).write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }
}
