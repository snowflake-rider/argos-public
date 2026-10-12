import CryptoKit
import Foundation
import GoogleSignIn

struct ServerRideSession: Codable, Equatable {
    let id: String
    let device: String
    let revision: Int
    let startedAtMs: Int64
    let stoppedAtMs: Int64?
    let pausedAtMs: Int64?
    let status: String

    enum CodingKeys: String, CodingKey {
        case id, device, revision, status
        case startedAtMs = "started_at_ms", stoppedAtMs = "stopped_at_ms", pausedAtMs = "paused_at_ms"
    }
}

struct RideSessionCommand: Encodable {
    let action: String
    var requestID: String?
    var sessionID: String?
    var revision: Int?
    enum CodingKeys: String, CodingKey {
        case action, revision
        case requestID = "request_id", sessionID = "session_id"
    }
}

enum RideSessionError: LocalizedError {
    case configuration, signIn, conflict, unavailable, rejected(String)
    var errorDescription: String? {
        switch self {
        case .configuration: return "The ride server address is not configured."
        case .signIn: return "Sign in with Google again to save ride sessions."
        case .conflict: return "This session changed on the server. Check its state and try again."
        case .unavailable: return "Could not confirm the saved session. Try again; the request is safe to repeat."
        case .rejected(let message): return message
        }
    }
}

@MainActor
protocol RideSessionService {
    func current() async throws -> ServerRideSession?
    func send(_ command: RideSessionCommand) async throws -> ServerRideSession
}

@MainActor
struct RideSessionClient: RideSessionService {
    var endpoint: URL?
    var transport: URLSession = .shared
    var token: () async throws -> String

    /// HTTPS only, except that Debug builds also accept the plain-HTTP simulated API.
    nonisolated static func accepts(_ url: URL) -> Bool {
        #if DEBUG
        let schemes = ["https", "http"]
        #else
        let schemes = ["https"]
        #endif
        return schemes.contains(url.scheme ?? "") && url.host != nil && url.user == nil && url.password == nil
    }

    init(userID: String?, info: [String: Any] = Bundle.main.infoDictionary ?? [:]) {
        if let raw = info["ArgosSessionAPIURL"] as? String, let url = URL(string: raw), Self.accepts(url) {
            endpoint = url.appendingPathComponent("v1/session")
        }
        token = {
            guard let user = GIDSignIn.sharedInstance.currentUser, user.userID == userID else {
                throw RideSessionError.signIn
            }
            let refreshed = try await user.refreshTokensIfNeeded()
            guard let value = refreshed.idToken?.tokenString, !value.isEmpty else { throw RideSessionError.signIn }
            return value
        }
    }

    private struct Envelope: Decodable { let session: ServerRideSession? }
    private struct Failure: Decodable {
        struct Detail: Decodable { let message: String }
        let error: Detail
    }

    private func request(_ command: RideSessionCommand?) async throws -> ServerRideSession? {
        guard let endpoint else { throw RideSessionError.configuration }
        var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12)
        request.httpMethod = command == nil ? "GET" : "POST"
        request.setValue("Bearer " + (try await token()), forHTTPHeaderField: "Authorization")
        if let command {
            request.httpBody = try JSONEncoder().encode(command)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let data: Data
        let response: URLResponse
        do { (data, response) = try await transport.data(for: request) }
        catch { throw RideSessionError.unavailable }
        guard let http = response as? HTTPURLResponse else { throw RideSessionError.unavailable }
        if http.statusCode == 401 { throw RideSessionError.signIn }
        if http.statusCode == 409 { throw RideSessionError.conflict }
        guard http.statusCode == 200 else {
            if let failure = try? JSONDecoder().decode(Failure.self, from: data) {
                throw RideSessionError.rejected(failure.error.message)
            }
            throw RideSessionError.unavailable
        }
        return try JSONDecoder().decode(Envelope.self, from: data).session
    }

    func current() async throws -> ServerRideSession? { try await request(nil) }
    func send(_ command: RideSessionCommand) async throws -> ServerRideSession {
        guard let session = try await request(command) else { throw RideSessionError.unavailable }
        return session
    }
}

/// Only identifiers are persisted here. Google tokens remain in the sign-in SDK.
struct RideSessionStore {
    private let defaults: UserDefaults
    private let key: String
    init(userID: String, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let hash = SHA256.hash(data: Data(userID.utf8)).map { String(format: "%02x", $0) }.joined()
        key = "argos.session." + hash
    }
    var pendingStartID: String? { defaults.string(forKey: key + ".start") }
    func saveStart(_ value: String?) { defaults.set(value, forKey: key + ".start") }
}
