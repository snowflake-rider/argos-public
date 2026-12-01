import AVFoundation
import Foundation
import Combine

/// A snapshot of this iPhone's current ride, never its all-rides totals or Pi GPS.
struct RideNarrationBody: Encodable, Equatable {
    let sessionID: UUID
    let distanceMeters: Double
    let movingSeconds: Double
    let currentSpeedKmh: Double?
    let maximumSpeedKmh: Double

    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id", distanceMeters = "distance_m", movingSeconds = "moving_seconds"
        case currentSpeedKmh = "current_speed_kmh", maximumSpeedKmh = "max_speed_kmh"
    }

    init(sessionID: UUID, distanceMeters: Double, movingSeconds: Double,
         currentSpeedKmh: Double?, maximumSpeedKmh: Double) throws {
        guard distanceMeters.isFinite, (0...10_000_000).contains(distanceMeters),
              movingSeconds.isFinite, (0...604_800).contains(movingSeconds),
              maximumSpeedKmh.isFinite, (0...162).contains(maximumSpeedKmh),
              currentSpeedKmh.map({ $0.isFinite && (0...162).contains($0) }) ?? true else {
            throw RideNarrationError.invalidMetrics
        }
        self.sessionID = sessionID
        self.distanceMeters = distanceMeters
        self.movingSeconds = movingSeconds
        self.currentSpeedKmh = currentSpeedKmh
        self.maximumSpeedKmh = maximumSpeedKmh
    }

    func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(sessionID.uuidString.lowercased(), forKey: .sessionID)
        try values.encode(distanceMeters, forKey: .distanceMeters)
        try values.encode(movingSeconds, forKey: .movingSeconds)
        // Unknown and paused speed is explicit null, never a fabricated zero.
        try values.encode(currentSpeedKmh, forKey: .currentSpeedKmh)
        try values.encode(maximumSpeedKmh, forKey: .maximumSpeedKmh)
    }
}

struct RideNarrationReply: Decodable, Equatable {
    let sessionID: UUID
    let line: String
    let audio: Data
    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id", line, audio = "audio_wav_base64"
    }

    func validate(for sessionID: UUID) throws {
        guard self.sessionID == sessionID else { throw RideNarrationError.changedSession }
        guard !line.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              audio.count >= 44, audio.count <= 6_000_000,
              audio.prefix(4) == Data("RIFF".utf8), audio[8..<12] == Data("WAVE".utf8) else {
            throw RideNarrationError.invalidAudio
        }
    }
}

enum RideNarrationError: LocalizedError, Equatable {
    case noRide, changedSession, invalidMetrics, invalidAudio, signIn, configuration, unavailable

    var errorDescription: String? {
        switch self {
        case .noRide: "먼저 주행을 시작해주세요. 현재 주행이 있을 때 도라에몽을 부를 수 있어요."
        case .changedSession: "주행이 바뀌었거나 끝났어요. 현재 주행을 확인하고 다시 불러주세요."
        case .invalidMetrics: "현재 주행 수치를 확인할 수 없어요. 잠시 후 다시 불러주세요."
        case .invalidAudio: "도라에몽 음성을 재생할 수 없어요. 잠시 후 다시 불러주세요."
        case .signIn: "Google에 다시 로그인한 뒤 도라에몽을 불러주세요."
        case .configuration: "주행 음성 서버가 설정되지 않았어요. Mac 서버 설정을 확인해주세요."
        case .unavailable: "도라에몽 목소리 서버가 준비 중이거나 연결되지 않았어요. 잠시 후 다시 불러주세요."
        }
    }
}

@MainActor
protocol RideNarrationService {
    func narrate(_ body: RideNarrationBody) async throws -> RideNarrationReply
}

@MainActor
struct RideNarrationClient: RideNarrationService {
    var api: MacAPI
    init(session: RideSessionClient) { api = session.api }

    func narrate(_ body: RideNarrationBody) async throws -> RideNarrationReply {
        do {
            try Task.checkCancellation()
            let data = try await api.post("v1/session/narration", body, timeout: 120)
            try Task.checkCancellation()
            let reply = try MacAPI.decode(RideNarrationReply.self, from: data)
            try reply.validate(for: body.sessionID)
            return reply
        } catch {
            if Task.isCancelled { throw CancellationError() }
            guard let apiError = error as? MacAPIError else { throw error }
            switch apiError {
            case .configuration: throw RideNarrationError.configuration
            case .signIn, .status(401, _): throw RideNarrationError.signIn
            case .status(409, _): throw RideNarrationError.changedSession
            case .status(400, _), .status(422, _): throw RideNarrationError.invalidMetrics
            case .json: throw RideNarrationError.invalidAudio
            default: throw RideNarrationError.unavailable
            }
        }
    }
}

@MainActor
protocol RideNarrationPlaying: AnyObject {
    var onFinish: ((Bool) -> Void)? { get set }
    func play(_ data: Data) throws
    func stop()
}

/// Plays the WAV generated from the 16-second reference on the Mac; no system-TTS fallback.
@MainActor
final class RideNarrationAudioPlayer: NSObject, RideNarrationPlaying, AVAudioPlayerDelegate {
    var onFinish: ((Bool) -> Void)?
    private var player: AVAudioPlayer?
    private var activeSession = false

    func play(_ data: Data) throws {
        stop()
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
            try session.setActive(true)
            activeSession = true
            let player = try AVAudioPlayer(data: data, fileTypeHint: AVFileType.wav.rawValue)
            self.player = player
            player.delegate = self
            guard player.prepareToPlay(), player.play() else { throw RideNarrationError.invalidAudio }
        } catch {
            stop()
            throw error
        }
    }

    func stop() {
        player?.delegate = nil
        player?.stop()
        player = nil
        if activeSession {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            activeSession = false
        }
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor [weak self] in self?.finished(player, successfully: flag) }
    }

    nonisolated func audioPlayerDecodeErrorDidOccur(_ player: AVAudioPlayer, error: Error?) {
        Task { @MainActor [weak self] in self?.finished(player, successfully: false) }
    }

    private func finished(_ player: AVAudioPlayer, successfully: Bool) {
        guard self.player === player else { return }
        stop()
        onFinish?(successfully)
    }
}

/// One request/playback at a time. Cancellation invalidates callbacks even if a server ignores it.
@MainActor
final class RideNarrator: ObservableObject {
    @Published private(set) var busy = false
    @Published private(set) var notice: String?
    var onActivityChanged: ((Bool) -> Void)?
    private let player: any RideNarrationPlaying
    private var task: Task<Void, Never>?
    private var generation: UUID?

    init(player: (any RideNarrationPlaying)? = nil) {
        self.player = player ?? RideNarrationAudioPlayer()
    }

    func announce(_ message: String) { if !busy { notice = message } }
    func clearNotice() { if !busy { notice = nil } }

    func start(_ body: RideNarrationBody,
               ask: @escaping (RideNarrationBody) async throws -> RideNarrationReply,
               isCurrent: @escaping () -> Bool) {
        guard !busy else { return }
        let id = UUID()
        generation = id
        busy = true
        notice = "도라에몽이 지금까지의 주행을 정리하고 있어요."
        onActivityChanged?(true)
        player.onFinish = { [weak self] success in
            guard let self, self.generation == id else { return }
            self.finish(notice: success ? self.notice : RideNarrationError.invalidAudio.localizedDescription)
        }
        task = Task { [weak self] in
            do {
                let reply = try await ask(body)
                try Task.checkCancellation()
                guard let self, self.generation == id else { return }
                guard isCurrent() else { self.cancel(); return }
                try reply.validate(for: body.sessionID)
                self.notice = reply.line
                try self.player.play(reply.audio)
            } catch {
                guard let self, self.generation == id else { return }
                if Task.isCancelled || !isCurrent() { self.cancel(); return }
                let message = (error as? RideNarrationError)?.localizedDescription
                    ?? RideNarrationError.unavailable.localizedDescription
                self.finish(notice: message)
            }
        }
    }

    func cancel() {
        generation = nil
        task?.cancel()
        task = nil
        player.onFinish = nil
        player.stop()
        notice = nil
        if busy { busy = false; onActivityChanged?(false) }
    }

    private func finish(notice: String?) {
        generation = nil
        task = nil
        player.onFinish = nil
        player.stop()
        self.notice = notice
        busy = false
        onActivityChanged?(false)
    }
}
