import Foundation
import GoogleSignIn

/// What can go wrong talking to the Mac API. Each client turns these into its own errors.
/// One thing is not wrapped: when Google cannot refresh the token, the sign-in SDK's error passes through as it is.
enum MacAPIError: Error {
    /// The build has no usable server address.
    case configuration
    /// Nobody is signed in, or it is not the account this client was made for.
    case signIn
    /// No HTTP reply: offline, timed out, or the server is down.
    case noReply
    /// The server answered with a status other than 200. The body may hold its `{"error":{"message":…}}`.
    case status(Int, body: Data)
    /// A request that could not be written as JSON, or a 200 reply that is not the expected JSON.
    case json(Error)
}

/// The one place that knows how to call the Mac API: its address, the Google ID token, JSON and HTTP status.
/// Clients name a path under the address (`v1/session`, `v1/history`, …) and their request and reply types.
@MainActor
struct MacAPI {
    /// The server address from `ARGOS_SESSION_API_URL`; nil when the build has none.
    var baseURL: URL?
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
            baseURL = url
        }
        token = {
            guard let user = GIDSignIn.sharedInstance.currentUser, user.userID == userID else {
                throw MacAPIError.signIn
            }
            let refreshed = try await user.refreshTokensIfNeeded()
            guard let value = refreshed.idToken?.tokenString, !value.isEmpty else { throw MacAPIError.signIn }
            return value
        }
    }

    func url(_ path: String) -> URL? { baseURL?.appendingPathComponent(path) }

    /// The body of a 200 reply to `GET path`.
    func get(_ path: String, query: [URLQueryItem] = [], timeout: TimeInterval = 12) async throws -> Data {
        try await send(path, query: query, json: nil, timeout: timeout)
    }

    /// The body of a 200 reply to `POST path` with `body` as JSON.
    @discardableResult
    func post<Body: Encodable>(_ path: String, _ body: Body, timeout: TimeInterval = 12,
                               idempotencyKey: UUID? = nil) async throws -> Data {
        try await send(path, query: [], json: {
            let encoder = JSONEncoder()
            if idempotencyKey != nil { encoder.outputFormatting = .sortedKeys }
            return try encoder.encode(body)
        }, timeout: timeout, idempotencyKey: idempotencyKey)
    }

    nonisolated static func decode<Reply: Decodable>(_ type: Reply.Type, from data: Data) throws -> Reply {
        do { return try JSONDecoder().decode(type, from: data) }
        catch { throw MacAPIError.json(error) }
    }

    private func send(_ path: String, query: [URLQueryItem], json: (() throws -> Data)?,
                      timeout: TimeInterval, idempotencyKey: UUID? = nil) async throws -> Data {
        guard let url = url(path), var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw MacAPIError.configuration
        }
        if !query.isEmpty {
            parts.queryItems = query
            // The Mac parses form-style queries, where an unescaped plus means a space.
            parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let url = parts.url else { throw MacAPIError.configuration }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout)
        request.setValue("Bearer " + (try await token()), forHTTPHeaderField: "Authorization")
        // Token refresh may complete after sign-out or after the rider stopped sharing.
        try Task.checkCancellation()
        if let json {
            request.httpMethod = "POST"
            do { request.httpBody = try json() } catch { throw MacAPIError.json(error) }
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            if let idempotencyKey {
                request.setValue(idempotencyKey.uuidString.lowercased(), forHTTPHeaderField: "Idempotency-Key")
            }
        }
        guard let (data, response) = try? await transport.data(for: request),
              let status = (response as? HTTPURLResponse)?.statusCode else { throw MacAPIError.noReply }
        guard status == 200 else { throw MacAPIError.status(status, body: data) }
        return data
    }
}
