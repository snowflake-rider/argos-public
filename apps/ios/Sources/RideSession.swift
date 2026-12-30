import Foundation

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
    func session(id: String) async throws -> ServerRideSession?
    func send(_ command: RideSessionCommand) async throws -> ServerRideSession
}

extension RideSessionService {
    func session(id: String) async throws -> ServerRideSession? {
        let session = try await current()
        return session?.id == id ? session : nil
    }
}

@MainActor
struct RideSessionClient: RideSessionService {
    var api: MacAPI

    init(userID: String?, info: [String: Any] = Bundle.main.infoDictionary ?? [:]) {
        api = MacAPI(userID: userID, info: info)
    }

    private struct Envelope: Decodable {
        let session: ServerRideSession?
        enum CodingKeys: CodingKey { case session }

        init(from decoder: Decoder) throws {
            // Only an explicit null means the account has no ride. A missing key is a broken reply.
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            session = try fields.decode(ServerRideSession?.self, forKey: .session)
        }
    }
    private struct Failure: Decodable {
        struct Detail: Decodable { let message: String }
        let error: Detail
    }

    private func request(_ command: RideSessionCommand?, sessionID: String? = nil) async throws -> ServerRideSession? {
        do {
            let data: Data
            if let command {
                data = try await api.post("v1/session", command)
            } else if let sessionID {
                do {
                    data = try await api.get("v1/session", query: [URLQueryItem(name: "session_id", value: sessionID)])
                } catch MacAPIError.status(400, _) {
                    // Older servers reject the query. The current ride may have changed.
                    try Task.checkCancellation()
                    data = try await api.get("v1/session")
                }
            } else {
                data = try await api.get("v1/session")
            }
            return try MacAPI.decode(Envelope.self, from: data).session
        } catch let error as MacAPIError {
            switch error {
            case .configuration: throw RideSessionError.configuration
            case .signIn, .status(401, _): throw RideSessionError.signIn
            case .status(409, _): throw RideSessionError.conflict
            case .status(_, let body):
                // Any other refusal shows the server's own message when it sent one.
                if let failure = try? JSONDecoder().decode(Failure.self, from: body) {
                    throw RideSessionError.rejected(failure.error.message)
                }
                throw RideSessionError.unavailable
            case .noReply: throw RideSessionError.unavailable
            case .json(let underlying): throw underlying
            }
        }
    }

    func current() async throws -> ServerRideSession? { try await request(nil) }
    func session(id: String) async throws -> ServerRideSession? {
        let session = try await request(nil, sessionID: id)
        return session?.id == id ? session : nil
    }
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
        let hash = UserKey.hash(userID)
        key = "argos.session." + hash
    }
    var pendingStartID: String? { defaults.string(forKey: key + ".start") }
    func saveStart(_ value: String?) { defaults.set(value, forKey: key + ".start") }
}
