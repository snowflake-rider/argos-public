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
        try await latest(api: MacAPI(userID: GIDSignIn.sharedInstance.currentUser?.userID, info: info))
    }

    static func latest(api: MacAPI) async throws -> RoomEnvironment? {
        let data: Data
        do { data = try await api.get("v1/environment/latest") }
        catch MacAPIError.configuration { throw RoomEnvironmentError.configuration }
        catch MacAPIError.noReply { throw RoomEnvironmentError.unavailable }
        catch MacAPIError.status(let status, _) { throw status == 401 ? RoomEnvironmentError.signIn : .unavailable }
        catch { throw RoomEnvironmentError.signIn } // No Google token.
        // A null reading is a valid answer (nothing in the last day), not a failure.
        do { return try decode(data) }
        catch { throw RoomEnvironmentError.unavailable }
    }
}
