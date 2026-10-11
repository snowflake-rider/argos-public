import Foundation
import GoogleSignIn

/// Latest STM32 room reading (DHT11 and light sensor) from the Mac API. This is the board's room, not outdoor weather.
struct RoomEnvironment: Decodable, Equatable {
    let temperatureC: Double
    let humidityPct: Int
    let lightPct: Int?
    let ageSeconds: Double

    enum CodingKeys: String, CodingKey {
        case temperatureC = "temperature_c", humidityPct = "humidity_pct"
        case lightPct = "light_pct", ageSeconds = "age_seconds"
    }

    var summary: String {
        var text = String(format: "STM32 room %.1f°C · humidity %d%%", temperatureC, humidityPct)
        if let lightPct { text += " · light \(lightPct)%" }
        // The board reports every few seconds; an older reading means it is offline.
        if ageSeconds >= 60 { text += " · \(Int(ageSeconds / 60)) min ago" }
        return text
    }
}

enum RoomEnvironmentError: LocalizedError {
    case configuration, signIn, unavailable
    var errorDescription: String? {
        switch self {
        case .configuration: return "The ride server address is not configured."
        case .signIn: return "Sign in with Google again to read the STM32 sensor."
        case .unavailable: return "Could not read the STM32 sensor. Try again."
        }
    }
}

@MainActor
enum RoomEnvironmentClient {
    private struct Envelope: Decodable { let environment: RoomEnvironment? }

    static func decode(_ data: Data) throws -> RoomEnvironment? {
        try JSONDecoder().decode(Envelope.self, from: data).environment
    }

    /// nil when the board has not reported within the last day.
    static func latest(info: [String: Any] = Bundle.main.infoDictionary ?? [:]) async throws -> RoomEnvironment? {
        guard let raw = info["ArgosSessionAPIURL"] as? String, let base = URL(string: raw),
              base.scheme == "https", base.host != nil, base.user == nil, base.password == nil else {
            throw RoomEnvironmentError.configuration
        }
        guard let user = GIDSignIn.sharedInstance.currentUser,
              let token = try? await user.refreshTokensIfNeeded().idToken?.tokenString, !token.isEmpty else {
            throw RoomEnvironmentError.signIn
        }
        var request = URLRequest(url: base.appendingPathComponent("v1/environment/latest"),
                                 cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12)
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse else { throw RoomEnvironmentError.unavailable }
        if http.statusCode == 401 { throw RoomEnvironmentError.signIn }
        guard http.statusCode == 200, let reading = try? decode(data) else { throw RoomEnvironmentError.unavailable }
        return reading
    }
}
