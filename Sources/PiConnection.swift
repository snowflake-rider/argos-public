import Foundation
import CoreLocation
import Security

struct PiPoint: Decodable {
    let seq: Int
    let timestamp: Double
    let segment: Int
    let lat: Double?
    let lon: Double?
    let speedKmh: Double?
    let fixValid: Bool

    var coordinate: CLLocationCoordinate2D? {
        guard fixValid, let lat, let lon, lat.isFinite, lon.isFinite,
              (-90...90).contains(lat), (-180...180).contains(lon) else { return nil }
        return .init(latitude: lat, longitude: lon)
    }
}

struct PiState: Decodable {
    struct Ride: Decodable { let id: String }
    let storeId: String
    let mode: String
    let timestamp: Double
    let ride: Ride?
    let sampleAgeS: Double?
    let stale: Bool
    let fixValid: Bool
    let position: PiPoint?
    let importError: String?

    func livePoint(receivedAt: Date, now: Date) -> PiPoint? {
        guard mode == "GPS", !stale, fixValid, importError == nil,
              let age = sampleAgeS, age.isFinite, age >= 0,
              age + max(0, now.timeIntervalSince(receivedAt)) <= 3,
              let position, position.coordinate != nil else { return nil }
        return position
    }
}

enum PiConnectionError: LocalizedError {
    case address, unauthorized, response(Int), keychain(OSStatus)
    var errorDescription: String? {
        switch self {
        case .address: return "Enter a Tailscale MagicDNS name, IPv4 address or IPv6 address, without a port or path."
        case .unauthorized: return "The Pi rejected the API token. Open Pi connection to update it."
        case .response(let code): return "The Pi returned HTTP \(code). Check its API service."
        case .keychain: return "Could not securely save the Pi API token. Please try again."
        }
    }
}

struct PiConfiguration: Codable {
    let address: String
    let token: String

    static func baseURL(_ text: String) throws -> URL {
        guard var parts = URLComponents(string: text.trimmingCharacters(in: .whitespacesAndNewlines)),
              ["http", "https"].contains(parts.scheme?.lowercased() ?? ""),
              let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/" else { throw PiConnectionError.address }
        parts.path = ""
        guard let url = parts.url else { throw PiConnectionError.address }
        return url
    }

    static func load() -> PiConfiguration {
        #if DEBUG
        if let simulation = PiSimulation.configuration { return simulation }
        #endif
        let address = PiSelection.address(email: PiSelection.email)
        return .init(address: address, token: PiTokenStore.read(address: address))
    }

    static func token(for address: String) -> String { PiTokenStore.read(address: address) }

    /// The radar panel and map position read a real Pi's UDP feed; from the local
    /// simulator they are polled over HTTP. Telemetry reads the feed in both cases.
    static var usesFeed: Bool {
        #if DEBUG
        return PiSimulation.configuration == nil
        #else
        return true
        #endif
    }

    /// The Pi whose datagrams fill Telemetry. The local simulator sends as rider 1's Pi.
    var feedDevice: String? {
        #if DEBUG
        if PiSimulation.configuration != nil { return Rider.simulated.pi }
        #endif
        return PiFeed.device(for: address)
    }

    func save() throws {
        let normalized = try Self.baseURL(address).absoluteString
        try PiTokenStore.save(token.trimmingCharacters(in: .whitespacesAndNewlines), address: normalized)
        if let key = PiSelection.preferenceKey(email: PiSelection.email) {
            UserDefaults.standard.set(normalized, forKey: key)
        }
    }

    /// Development provisioning over the paired USB connection. The token is
    /// moved into Keychain and this one-use file is removed; never bundled.
    static func importProvisioningFile() throws {
        #if DEBUG
        if PiSimulation.configuration != nil { return }
        #endif
        let file = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("PiConnection.json")
        guard FileManager.default.fileExists(atPath: file.path) else { return }
        let config = try JSONDecoder().decode(Self.self, from: Data(contentsOf: file))
        try PiTokenStore.save(config.token, address: try Self.baseURL(config.address).absoluteString)
        try FileManager.default.removeItem(at: file)
    }
}

private enum PiTokenStore {
    static func query(_ address: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.argos.ride.pi", kSecAttrAccount as String: address]
    }
    static func read(address: String) -> String {
        for candidate in PiSelection.credentialAddresses(address) {
            let token = readExact(address: candidate)
            if !token.isEmpty { return token }
        }
        return ""
    }
    private static func readExact(address: String) -> String {
        var query = query(address)
        query[kSecReturnData as String] = true
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return "" }
        return String(data: data, encoding: .utf8) ?? ""
    }
    static func save(_ token: String, address: String) throws {
        let query = query(PiSelection.canonicalAddress(address))
        if token.isEmpty {
            for candidate in PiSelection.credentialAddresses(address) {
                let status = SecItemDelete(Self.query(candidate) as CFDictionary)
                guard status == errSecSuccess || status == errSecItemNotFound else { throw PiConnectionError.keychain(status) }
            }
            return
        }
        let value = [kSecValueData as String: Data(token.utf8)]
        var status = SecItemUpdate(query as CFDictionary, value as CFDictionary)
        if status == errSecItemNotFound {
            var item = query.merging(value) { _, new in new }
            item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            status = SecItemAdd(item as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw PiConnectionError.keychain(status) }
    }
}

private final class PiRedirectPolicy: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

struct PiClient {
    let configuration: PiConfiguration
    private static let session = URLSession(configuration: .ephemeral, delegate: PiRedirectPolicy(), delegateQueue: nil)

    func get<T: Decodable>(_ path: String, query: [URLQueryItem] = []) async throws -> T {
        try await request(path, query: query)
    }

    func post<T: Decodable>(_ path: String, body: Data) async throws -> T {
        try await request(path, body: body)
    }

    private func request<T: Decodable>(_ path: String, query: [URLQueryItem] = [], body: Data? = nil) async throws -> T {
        let base = try PiConfiguration.baseURL(configuration.address)
        var parts = URLComponents(url: base.appendingPathComponent(path), resolvingAgainstBaseURL: false)!
        parts.queryItems = query.isEmpty ? nil : query
        var request = URLRequest(url: parts.url!, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 5)
        if let body {
            request.httpMethod = "POST"
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        if !configuration.token.isEmpty { request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization") }
        let (data, response) = try await Self.session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw PiConnectionError.response(0) }
        if http.statusCode == 401 { throw PiConnectionError.unauthorized }
        guard http.statusCode == 200 else { throw PiConnectionError.response(http.statusCode) }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(T.self, from: data)
    }
}
