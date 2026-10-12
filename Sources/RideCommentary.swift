import AVFoundation
import Foundation

/// One sentence from the Mac API about where the other rider is; nil without fresh positions from both.
struct RideCommentaryReply: Decodable, Equatable {
    let line: String?
}

/// How the iPhone's Korean voice is bent while reading the sentence.
enum RideCommentaryVoice: String, CaseIterable, Identifiable {
    case normal, chipmunk, giant, robot
    var id: String { rawValue }
    var title: String {
        switch self { case .normal: "Normal"; case .chipmunk: "Chipmunk"; case .giant: "Giant"; case .robot: "Robot" }
    }
    /// AVSpeechUtterance pitch (0.5–2) and rate (0–1, default 0.5).
    var pitch: Float {
        switch self { case .normal: 1; case .chipmunk: 2; case .giant: 0.5; case .robot: 0.75 }
    }
    var rate: Float {
        switch self { case .normal: 0.5; case .chipmunk: 0.56; case .giant: 0.42; case .robot: 0.36 }
    }
}

@MainActor
struct RideCommentaryClient {
    var endpoint: URL?
    var transport: URLSession = .shared
    var token: () async throws -> String

    init(session: RideSessionClient) {
        endpoint = session.endpoint?.deletingLastPathComponent().appendingPathComponent("commentary")
        token = session.token
    }

    struct Body: Encodable, Equatable {
        let uwbM: Double?
        enum CodingKeys: String, CodingKey { case uwbM = "uwb_m" }
    }

    /// nil on any failure: a missed sentence is simply not spoken.
    func ask(uwb: Double?) async -> RideCommentaryReply? {
        guard let endpoint, let bearer = try? await token(),
              let data = try? JSONEncoder().encode(Body(uwbM: uwb)) else { return nil }
        var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Bearer " + bearer, forHTTPHeaderField: "Authorization")
        request.httpBody = data
        guard let (reply, response) = try? await transport.data(for: request),
              (response as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return try? JSONDecoder().decode(RideCommentaryReply.self, from: reply)
    }
}

/// While a ride is recording, regularly speaks where the other rider is, how far and how fast.
@MainActor
final class RideCommentator {
    static let enabledKey = "argos.commentary.enabled"
    static let voiceKey = "argos.commentary.voice"
    static let interval: Duration = .seconds(30)

    private let ask: (Double?) async -> RideCommentaryReply?
    private let speak: (String, RideCommentaryVoice) -> Void
    private let defaults: UserDefaults
    private var loop: Task<Void, Never>?

    init(defaults: UserDefaults = .standard, speak: ((String, RideCommentaryVoice) -> Void)? = nil,
         ask: @escaping (Double?) async -> RideCommentaryReply?) {
        self.ask = ask
        self.defaults = defaults
        if let speak {
            self.speak = speak
        } else {
            let synthesizer = AVSpeechSynthesizer()
            // The system's own session ducks music and leaves the voice-command microphone session alone.
            synthesizer.usesApplicationAudioSession = false
            self.speak = { line, voice in
                let utterance = AVSpeechUtterance(string: line)
                utterance.voice = AVSpeechSynthesisVoice(language: "ko-KR")
                utterance.pitchMultiplier = voice.pitch
                utterance.rate = voice.rate
                synthesizer.speak(utterance)
            }
        }
    }

    /// The fresh UWB distance to the other rider's Pi, when this rider's Pi reports one.
    static func uwbDistance(_ state: PiFeedState?, now: Date = .now) -> Double? {
        guard let datagram = state?.latest["uwb"], now.timeIntervalSince(datagram.receivedAt) < 5,
              datagram.body["peer_address"] as? String == (datagram.device == "pi0805" ? "AA02" : "AA01"),
              let distance = datagram.body["distance_m"] as? Double, distance.isFinite,
              (0...500).contains(distance) else { return nil }
        return distance
    }

    func start(isRecording: @escaping () -> Bool, uwb: @escaping () -> Double?) {
        loop?.cancel()
        loop = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: Self.interval)
                if Task.isCancelled { return }
                await self?.tick(recording: isRecording(), uwb: uwb())
            }
        }
    }

    func stop() {
        loop?.cancel()
        loop = nil
    }

    func tick(recording: Bool, uwb: Double?) async {
        guard recording, defaults.bool(forKey: Self.enabledKey),
              let line = await ask(uwb)?.line, !line.isEmpty else { return }
        speak(line, defaults.string(forKey: Self.voiceKey).flatMap(RideCommentaryVoice.init) ?? .normal)
    }
}
