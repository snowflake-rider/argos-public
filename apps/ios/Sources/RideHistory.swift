import CoreLocation
import Foundation
import SwiftUI

struct HistorySession: Codable, Identifiable, Hashable {
    let id: String
    let device: String
    let startedAtMs: Double
    let stoppedAtMs: Double?
    let status: String
    let synthetic: Bool

    enum CodingKeys: String, CodingKey {
        case id, device, status, synthetic
        case startedAtMs = "started_at_ms", stoppedAtMs = "stopped_at_ms"
    }
    var start: Date { Date(timeIntervalSince1970: startedAtMs / 1000) }
    var end: Date? { stoppedAtMs.map { Date(timeIntervalSince1970: $0 / 1000) } }
    var isValid: Bool {
        guard let stoppedAtMs else { return false }
        return !id.isEmpty && startedAtMs.isFinite && stoppedAtMs.isFinite
            && stoppedAtMs >= startedAtMs && status == "finished"
    }
}

struct HistoryPoint: Codable, Identifiable {
    let id: String
    let timeMs: Double
    let lat: Double
    let lon: Double
    let speedKmh: Double?
    let synthetic: Bool
    enum CodingKeys: String, CodingKey {
        case id, lat, lon, synthetic
        case timeMs = "time_ms", speedKmh = "speed_kmh"
    }
    var coordinate: CLLocationCoordinate2D { .init(latitude: lat, longitude: lon) }
    var isValid: Bool {
        timeMs.isFinite && lat.isFinite && lon.isFinite && CLLocationCoordinate2DIsValid(coordinate)
    }
}

struct HistoryPage: Decodable {
    let sessions: [HistorySession]
    let nextCursor: String?
    let more: Bool
    enum CodingKeys: String, CodingKey { case sessions, more; case nextCursor = "next_cursor" }
}

struct HistoryRoutePage: Decodable {
    let session: HistorySession
    let source: String
    let pauses: [[Double]]
    let snapshotAtMs: Double
    let points: [HistoryPoint]
    let nextCursor: String?
    let more: Bool
    enum CodingKeys: String, CodingKey {
        case session, source, pauses, points, more
        case snapshotAtMs = "snapshot_at_ms", nextCursor = "next_cursor"
    }
}

enum HistoryError: LocalizedError {
    case invalidResponse, missingRide, tooLarge
    var errorDescription: String? {
        switch self {
        case .invalidResponse: return "The ride could not be loaded. Please try again."
        case .missingRide: return "This ride is no longer available. Refresh History."
        case .tooLarge: return "This ride is too large to open on this device."
        }
    }
}

@MainActor
protocol RideHistoryService {
    func sessions(after cursor: String?) async throws -> HistoryPage
    func route(for sessionID: String) async throws -> HistoryTrack
}

@MainActor
struct RideHistoryClient: RideHistoryService {
    var api: MacAPI

    init(userID: String?) { api = MacAPI(userID: userID) }

    private func get<T: Decodable>(_ type: T.Type, path: String, cursor: String?,
                                   storedID: String? = nil) async throws -> T {
        do {
            var query = storedID.map { [URLQueryItem(name: "session_id", value: $0)] } ?? []
            if let cursor { query.append(URLQueryItem(name: "cursor", value: cursor)) }
            let data = try await api.get(path, query: query, timeout: 20)
            try Task.checkCancellation()
            return try MacAPI.decode(type, from: data)
        } catch let error as MacAPIError {
            try Task.checkCancellation()
            switch error {
            case .configuration: throw RideSessionError.configuration
            case .signIn, .status(401, _): throw RideSessionError.signIn
            case .status(404, _): throw HistoryError.missingRide
            case .status, .noReply: throw RideSessionError.unavailable
            case .json: throw HistoryError.invalidResponse
            }
        }
    }

    func sessions(after cursor: String?) async throws -> HistoryPage {
        let page = try await get(HistoryPage.self, path: "v1/history", cursor: cursor)
        guard page.sessions.allSatisfy(\.isValid), !page.more || page.nextCursor != nil else {
            throw HistoryError.invalidResponse
        }
        return page
    }

    func route(for sessionID: String) async throws -> HistoryTrack {
        guard (1...512).contains(sessionID.utf8.count), !sessionID.contains("\u{0}") else {
            throw HistoryError.invalidResponse
        }
        // Older stored IDs can contain slashes and other characters with a meaning in a URL path.
        let storedID = UUID(uuidString: sessionID) == nil ? sessionID : nil
        let path = storedID == nil ? "v1/history/" + sessionID + "/points" : "v1/history/points"
        var points: [HistoryPoint] = [], cursor: String?, seen = Set<String>()
        var first: HistoryRoutePage?
        for _ in 0..<250 {
            try Task.checkCancellation()
            let page = try await get(HistoryRoutePage.self, path: path, cursor: cursor, storedID: storedID)
            guard page.session.id == sessionID, page.session.isValid, page.snapshotAtMs.isFinite,
                  page.snapshotAtMs >= page.session.startedAtMs,
                  page.pauses.allSatisfy({ $0.count == 2 && $0.allSatisfy(\.isFinite) && $0[0] <= $0[1] }) else {
                throw HistoryError.invalidResponse
            }
            if let first {
                guard page.source == first.source && page.snapshotAtMs == first.snapshotAtMs else {
                    throw HistoryError.invalidResponse
                }
            } else { first = page }
            points.append(contentsOf: page.points)
            if !page.more, let first { return HistoryTrack(page: first, points: points) }
            guard let next = page.nextCursor, seen.insert(next).inserted else { throw HistoryError.invalidResponse }
            cursor = next
        }
        throw HistoryError.tooLarge
    }
}

/// The server fills gaps in phone coverage with Pi fixes. Pauses, missing fixes
/// and implausible jumps split both the displayed trail and the time interpolation.
struct HistoryTrack {
    struct Segment: Identifiable {
        let id: Int
        let points: [HistoryPoint]
        let coordinates: [CLLocationCoordinate2D]
        init(id: Int, points: [HistoryPoint]) {
            self.id = id; self.points = points; coordinates = points.map(\.coordinate)
        }
    }
    struct Position {
        let coordinate: CLLocationCoordinate2D
        let speedKmh: Double?
    }
    let session: HistorySession
    let source: String
    private let endMs: Double
    let points: [HistoryPoint]
    let pauses: [[Double]]
    let segments: [Segment]
    let distanceMeters: Double
    var end: Date { Date(timeIntervalSince1970: endMs / 1000) }
    var duration: Double { max(0, (endMs - session.startedAtMs) / 1000) }
    var synthetic: Bool { session.synthetic || points.contains(where: \.synthetic) }

    init(page: HistoryRoutePage, points incoming: [HistoryPoint]) {
        session = page.session
        source = page.source
        // A Date round trip can put the slider just beyond the final GPS fix.
        let endMs = page.session.stoppedAtMs ?? page.snapshotAtMs
        self.endMs = endMs
        pauses = page.pauses
        let ordered = incoming.filter { point in
            point.isValid && point.timeMs >= page.session.startedAtMs && point.timeMs <= endMs
                && !page.pauses.contains { $0[0] <= point.timeMs && point.timeMs < $0[1] }
        }.sorted {
            $0.timeMs == $1.timeMs ? (Int64($0.id) ?? 0) < (Int64($1.id) ?? 0) : $0.timeMs < $1.timeMs
        }
        var unique: [HistoryPoint] = []
        for point in ordered {
            if unique.last?.timeMs == point.timeMs { unique[unique.count - 1] = point }
            else { unique.append(point) }
        }
        points = unique
        var groups: [[HistoryPoint]] = [], distance = 0.0
        for point in unique {
            if let previous = groups.last?.last, Self.connects(previous, point, pauses: page.pauses) {
                distance += Self.distance(previous.coordinate, point.coordinate)
                groups[groups.count - 1].append(point)
            } else { groups.append([point]) }
        }
        segments = groups.enumerated().map { Segment(id: $0.offset, points: $0.element) }
        distanceMeters = distance
    }

    static func distance(_ a: CLLocationCoordinate2D, _ b: CLLocationCoordinate2D) -> Double {
        CLLocation(latitude: a.latitude, longitude: a.longitude)
            .distance(from: CLLocation(latitude: b.latitude, longitude: b.longitude))
    }

    private static func connects(_ a: HistoryPoint, _ b: HistoryPoint, pauses: [[Double]]) -> Bool {
        let seconds = (b.timeMs - a.timeMs) / 1000
        return seconds > 0 && seconds <= 10
            && !pauses.contains { $0[0] < b.timeMs && $0[1] > a.timeMs }
            && distance(a.coordinate, b.coordinate) / seconds <= 45
    }

    private func timestamp(at elapsed: Double) -> Double {
        elapsed >= duration ? endMs : session.startedAtMs + max(0, elapsed) * 1000
    }

    func isPaused(at elapsed: Double) -> Bool {
        let stamp = timestamp(at: elapsed)
        return pauses.contains { $0[0] <= stamp && stamp < $0[1] }
    }

    func position(at elapsed: Double) -> Position? {
        guard !points.isEmpty, !isPaused(at: elapsed) else { return nil }
        let stamp = timestamp(at: elapsed)
        var low = 0, high = points.count
        while low < high {
            let mid = (low + high) / 2
            if points[mid].timeMs < stamp { low = mid + 1 } else { high = mid }
        }
        if low < points.count && abs(points[low].timeMs - stamp) < 0.01 {
            return Position(coordinate: points[low].coordinate, speedKmh: points[low].speedKmh)
        }
        guard low > 0, low < points.count else { return nil }
        let a = points[low - 1], b = points[low]
        guard Self.connects(a, b, pauses: pauses) else { return nil }
        let fraction = (stamp - a.timeMs) / (b.timeMs - a.timeMs)
        var longitudeDelta = b.lon - a.lon
        if longitudeDelta > 180 { longitudeDelta -= 360 }
        if longitudeDelta < -180 { longitudeDelta += 360 }
        var longitude = a.lon + longitudeDelta * fraction
        if longitude > 180 { longitude -= 360 }
        if longitude < -180 { longitude += 360 }
        let speed: Double?
        if let x = a.speedKmh, let y = b.speedKmh { speed = x + (y - x) * fraction }
        else { speed = nil }
        return Position(coordinate: .init(latitude: a.lat + (b.lat - a.lat) * fraction, longitude: longitude), speedKmh: speed)
    }
}

@MainActor
final class RideHistoryModel: ObservableObject {
    @Published private(set) var sessions: [HistorySession] = []
    @Published private var request: UUID?
    var loading: Bool { request != nil }
    @Published private(set) var error: String?
    @Published private(set) var more = false
    private var cursor: String?
    let service: any RideHistoryService
    init(service: any RideHistoryService) { self.service = service }

    func load(refresh: Bool = true) async {
        // SwiftUI can reopen this tab before its cancelled request returns.
        guard !Task.isCancelled, refresh || !loading else { return }
        let id = UUID()
        request = id; error = nil
        defer { if request == id { request = nil } }
        do {
            let page = try await service.sessions(after: refresh ? nil : cursor)
            guard request == id, !Task.isCancelled else { return }
            let existing = refresh ? [] : sessions
            var ids = Set(existing.map(\.id))
            sessions = existing + page.sessions.filter { ids.insert($0.id).inserted }
            cursor = page.nextCursor; more = page.more
        } catch is CancellationError { }
        catch { if request == id, !Task.isCancelled { self.error = error.localizedDescription } }
    }
}

@MainActor
final class HistoryDetailModel: ObservableObject {
    @Published private(set) var track: HistoryTrack?
    @Published private var request: UUID?
    var loading: Bool { request != nil }
    @Published private(set) var error: String?
    private let service: any RideHistoryService
    private let sessionID: String
    init(service: any RideHistoryService, sessionID: String) {
        self.service = service; self.sessionID = sessionID
    }
    func load() async {
        guard !Task.isCancelled else { return }
        let id = UUID()
        request = id; error = nil
        defer { if request == id { request = nil } }
        do {
            let value = try await service.route(for: sessionID)
            guard request == id, !Task.isCancelled else { return }
            track = value
        } catch is CancellationError { }
        catch { if request == id, !Task.isCancelled { self.error = error.localizedDescription } }
    }
}
