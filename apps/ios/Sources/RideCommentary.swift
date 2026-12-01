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
    var api: MacAPI

    init(session: RideSessionClient) { api = session.api }

    struct Body: Encodable, Equatable {
        let uwbM: Double?
        enum CodingKeys: String, CodingKey { case uwbM = "uwb_m" }
    }

    /// nil on any failure: a missed sentence is simply not spoken.
    func ask(uwb: Double?) async -> RideCommentaryReply? {
        guard let data = try? await api.post("v1/commentary", Body(uwbM: uwb), timeout: 8) else { return nil }
        return try? MacAPI.decode(RideCommentaryReply.self, from: data)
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
    private let stopSpeaking: () -> Void
    private let defaults: UserDefaults
    private var loop: Task<Void, Never>?
    private var narrationActive = false
    private var generation = 0

    init(defaults: UserDefaults = .standard, speak: ((String, RideCommentaryVoice) -> Void)? = nil,
         stopSpeaking: (() -> Void)? = nil,
         ask: @escaping (Double?) async -> RideCommentaryReply?) {
        self.ask = ask
        self.defaults = defaults
        if let speak {
            self.speak = speak
            self.stopSpeaking = stopSpeaking ?? {}
        } else {
            let synthesizer = AVSpeechSynthesizer()
            // The system's own session ducks music and leaves the voice-command microphone session alone.
            synthesizer.usesApplicationAudioSession = false
            self.stopSpeaking = { synthesizer.stopSpeaking(at: .immediate) }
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
              let peer = Rider.with(device: datagram.device)?.peerUWBAddress,
              datagram.body["peer_address"] as? String == peer,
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
        generation += 1
    }

    /// A requested narration takes priority over both queued and in-flight periodic commentary.
    func setNarrationActive(_ active: Bool) {
        guard narrationActive != active else { return }
        narrationActive = active
        generation += 1
        if active { stopSpeaking() }
    }

    func tick(recording: Bool, uwb: Double?) async {
        let currentGeneration = generation
        guard !narrationActive, recording, defaults.bool(forKey: Self.enabledKey),
              let line = await ask(uwb)?.line, !line.isEmpty,
              !narrationActive, generation == currentGeneration, defaults.bool(forKey: Self.enabledKey) else { return }
        speak(line, defaults.string(forKey: Self.voiceKey).flatMap(RideCommentaryVoice.init) ?? .normal)
    }
}
