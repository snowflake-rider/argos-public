#if DEBUG
import CoreLocation

enum PiSimulation {
    static var configuration: PiConfiguration? {
        configuration(arguments: ProcessInfo.processInfo.arguments, environment: ProcessInfo.processInfo.environment)
    }

    static func configuration(arguments: [String], environment: [String: String]) -> PiConfiguration? {
        let address: String?
        if let index = arguments.firstIndex(of: "--pi-simulator") {
            // A malformed test argument must fail against the test source, never fall back to hardware.
            address = arguments.indices.contains(index + 1) ? arguments[index + 1] : ""
        } else {
            address = environment["ARGOS_SIMULATOR_URL"]
        }
        guard let address else { return nil }
        return PiConfiguration(address: address,
                               token: environment["ARGOS_SIM_TOKEN"] ?? "argos-simulation-only")
    }

    static let preferences = UserDefaults(suiteName: "com.argos.ride.simulation")!

    static func routeStore(userID: String?) -> RideRouteStore {
        RideRouteStore(userID: userID, directory: FileManager.default.urls(
            for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Argos/SimulatedRoutes", isDirectory: true))
    }
}

@MainActor
final class SimulatedPhoneLocation: PhoneLocationSource {
    let authorization: CLAuthorizationStatus = .authorizedWhenInUse
    var onAuthorization: ((CLAuthorizationStatus) -> Void)?
    var onLocations: (([CLLocation]) -> Void)?
    var onFailure: (() -> Void)?
    private let client: PiClient
    private var task: Task<Void, Never>?

    init(configuration: PiConfiguration) { client = PiClient(configuration: configuration) }

    func requestAccess() { onAuthorization?(authorization) }

    func start(background: Bool) {
        guard task == nil else { return }
        let client = client
        task = Task { [weak self] in
            while !Task.isCancelled {
                do {
                    let sample: Sample = try await client.get("sim/phone")
                    try Task.checkCancellation()
                    guard let location = sample.location else {
                        self?.onFailure?()
                        try await Task.sleep(for: .seconds(1))
                        continue
                    }
                    self?.onLocations?([location])
                } catch {
                    guard !Task.isCancelled else { return }
                    self?.onFailure?()
                }
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
        }
    }

    func stop() { task?.cancel(); task = nil }
    deinit { task?.cancel() }

    struct Sample: Decodable {
        let synthetic: Bool
        let timestamp: Double
        let fixValid: Bool
        let lat: Double
        let lon: Double
        let speedMps: Double
        let horizontalAccuracy: Double
        let courseDeg: Double

        var location: CLLocation? {
            guard synthetic, fixValid, timestamp.isFinite, courseDeg.isFinite,
                  (0..<360).contains(courseDeg) else { return nil }
            let location = CLLocation(coordinate: .init(latitude: lat, longitude: lon), altitude: 0,
                horizontalAccuracy: horizontalAccuracy, verticalAccuracy: -1, course: courseDeg,
                speed: speedMps, timestamp: Date(timeIntervalSince1970: timestamp))
            return RideMetrics.isUsable(location, now: .now) ? location : nil
        }
    }
}
#endif
