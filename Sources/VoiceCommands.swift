import AVFoundation
import MediaPipeTasksDecision
import Speech
import SwiftUI

enum VoiceCommand: String, CaseIterable {
    case start, pause, finish, weather, doraemon
}

/// "아르고스 출발 / 정지 / 끝 / 오늘 날씨 / 도라에몽": speech without the wake word is ignored.
enum VoiceCommandText {
    // Speech recognition spells the name several ways. "알고" alone is an ordinary word, so it needs 스.
    private static let wakeWord = try! NSRegularExpression(
        pattern: "아\\s*르\\s*고(\\s*[스쓰])?|알\\s*고\\s*[스쓰]|아\\s*고\\s*[스쓰]|argos", options: .caseInsensitive)
    // The embedding model handles negation poorly, so it is a plain rule.
    private static let negations = ["지 마", "지마", "지 말", "지말", "하지 않", "안 돼", "안돼", "don't", "do not", "dont"]
    static let hints = ["아르고스", "아르고스 출발", "아르고스 정지", "아르고스 끝", "아르고스 오늘 날씨", "아르고스 도라에몽"]

    /// Text after the last wake word, or nil when the wake word was not said.
    static func command(in text: String) -> String? {
        let range = NSRange(text.startIndex..., in: text)
        guard let match = wakeWord.matches(in: text, range: range).last,
              let end = Range(match.range, in: text)?.upperBound else { return nil }
        return String(text[end...]).trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
    }

    static func isNegated(_ text: String) -> Bool {
        let lowered = text.lowercased()
        return negations.contains { lowered.contains($0) }
    }
}

/// What the model chose for one utterance; `command` is nil when nothing should happen.
struct VoiceDecision {
    let command: VoiceCommand?
    let label: String
    let confidence: Float
}

/// MediaPipe Decision Maker (EmbeddingGemma 2) choosing among the labels of `VoiceCommands.json`.
final class VoiceCommandClassifier {
    // From 33 typed phrases in VoiceCommandModelTests: commands scored 0.47 or more, unrelated speech 0.38 or less.
    // Not calibrated on ride recordings.
    static let minimumConfidence: Float = 0.42

    private let maker: DecisionMaker
    private let question: ChoiceQuestion

    init(modelPath: String) throws {
        guard let url = Bundle.main.url(forResource: "VoiceCommands", withExtension: "json") else {
            throw VoiceCommandError(message: "Voice command descriptions are missing.")
        }
        let file = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: url))
        // One description per label; "none" collects unrelated speech.
        let options = try (VoiceCommand.allCases.map(\.rawValue) + ["none"]).map { label in
            guard let description = file[label], !description.isEmpty else {
                throw VoiceCommandError(message: "No description for \(label).")
            }
            return (key: label, description: description)
        }
        question = ChoiceQuestion(options: options, instructions: "Classify the cyclist's spoken ride command.",
                                  normalizePrior: true)
        maker = try DecisionMaker(options: DecisionMakerOptions(modelPath: modelPath, maxNumTokens: 512))
        try maker.prewarm(question: question)
    }

    func decision(for text: String) throws -> VoiceDecision {
        guard !VoiceCommandText.isNegated(text) else { return VoiceDecision(command: nil, label: "negated", confidence: 1) }
        let result = try maker.evaluate(text: text, question: question)
        let confident = result.confidence >= Self.minimumConfidence
        return VoiceDecision(command: confident ? VoiceCommand(rawValue: result.selectedKey) : nil,
                             label: result.selectedKey, confidence: result.confidence)
    }
}

struct VoiceCommandError: Error { let message: String }

/// Loads the model once and keeps all inference on one background queue.
private final class VoiceCommandWorker {
    private let queue = DispatchQueue(label: "argos.voice.embedding")
    private var classifier: VoiceCommandClassifier?

    /// `text: nil` only loads the model so the first command is not delayed.
    func run(modelPath: String, text: String?, completion: @escaping (Result<VoiceDecision?, Error>) -> Void) {
        queue.async {
            let result = Result { () -> VoiceDecision? in
                if self.classifier == nil { self.classifier = try VoiceCommandClassifier(modelPath: modelPath) }
                return try text.flatMap { try self.classifier?.decision(for: $0) }
            }
            DispatchQueue.main.async { completion(result) }
        }
    }
}

@MainActor
final class VoiceCommandListener: ObservableObject {
    /// The model is bundled only when Configuration/Local.xcconfig names it; otherwise the feature is hidden.
    static let modelPath = Bundle.main.path(forResource: "voice-model", ofType: "litertlm")
    static var isAvailable: Bool { modelPath != nil }

    @Published private(set) var listening = false
    @Published private(set) var notice: String?
    var onCommand: ((VoiceCommand) -> Void)?

    private let worker = VoiceCommandWorker()
    private let engine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var silence: Task<Void, Never>?
    private var heard = ""
    private var command: String?
    private var generation = 0
    private var tapInstalled = false
    private var wantsListening = false
    private var narrationActive = false

    /// The view keeps this intent current before cancelling narration on a visibility/mic change.
    func setEnabled(_ enabled: Bool) {
        wantsListening = enabled
        updateListening()
    }

    func setNarrationActive(_ active: Bool) {
        narrationActive = active
        updateListening()
    }

    private func updateListening() {
        if wantsListening && !narrationActive { start() }
        else { stop() }
    }

    func start() {
        guard !listening, Self.isAvailable else { return }
        generation += 1
        let currentGeneration = generation
        listening = true
        Task {
            let speech = await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0 == .authorized) }
            }
            guard listening, generation == currentGeneration else { return }
            let microphone = speech ? await AVAudioApplication.requestRecordPermission() : false
            guard listening, generation == currentGeneration else { return }
            guard speech, microphone else {
                fail("Allow Microphone and Speech Recognition for Argos in Settings.")
                return
            }
            guard let modelPath = Self.modelPath else { return }
            worker.run(modelPath: modelPath, text: nil) { result in
                guard self.listening, self.generation == currentGeneration else { return }
                if case .failure(let error) = result { self.report(error) }
            }
            beginUtterance()
        }
    }

    /// Shows the result of a command, such as the STM32 reading.
    func announce(_ message: String) {
        if listening { notice = message }
    }

    func stop() {
        guard listening else { return }
        generation += 1
        listening = false
        notice = nil
        endUtterance()
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }

    private func fail(_ message: String) {
        stop()
        notice = message
    }

    /// One recognition request covers one utterance; the next one starts automatically.
    private func beginUtterance() {
        guard listening else { return }
        do {
            guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "ko-KR")), recognizer.isAvailable else {
                throw VoiceCommandError(message: "Korean speech recognition is unavailable.")
            }
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playAndRecord, mode: .default, options: [.mixWithOthers, .defaultToSpeaker])
            try session.setActive(true, options: .notifyOthersOnDeactivation)

            let request = SFSpeechAudioBufferRecognitionRequest()
            request.shouldReportPartialResults = true
            request.contextualStrings = VoiceCommandText.hints
            // Audio stays on the iPhone when Korean on-device recognition is installed; otherwise Apple's servers transcribe it.
            request.requiresOnDeviceRecognition = recognizer.supportsOnDeviceRecognition
            self.request = request
            heard = ""
            command = nil

            let input = engine.inputNode
            input.installTap(onBus: 0, bufferSize: 1024, format: input.outputFormat(forBus: 0)) { buffer, _ in
                request.append(buffer)
            }
            tapInstalled = true
            engine.prepare()
            try engine.start()
            if notice == nil { notice = "“아르고스 출발”, “정지”, “끝”, “도라에몽”이라고 말해보세요." }

            task = recognizer.recognitionTask(with: request) { [weak self] result, error in
                let text = result?.bestTranscription.formattedString
                let done = result?.isFinal == true || error != nil
                Task { @MainActor in
                    guard let self, self.listening, self.request === request else { return }
                    // The final result can arrive empty; keep the last words that were heard.
                    if let text, !text.isEmpty, text != self.heard { self.receive(text) }
                    if done { self.finishUtterance() }
                }
            }
        } catch {
            report(error)
        }
    }

    private func receive(_ text: String) {
        heard = text
        command = VoiceCommandText.command(in: text)
        // After the wake word alone, allow a longer pause before the command.
        let wait: UInt64 = command?.isEmpty == true ? 3_000_000_000 : 1_200_000_000
        silence?.cancel()
        silence = Task {
            try? await Task.sleep(nanoseconds: wait)
            if !Task.isCancelled { self.finishUtterance() }
        }
    }

    private func finishUtterance() {
        guard request != nil else { return }
        if let command, !command.isEmpty { classify(command) }
        endUtterance()
        guard listening else { return }
        let currentGeneration = generation
        Task {
            try? await Task.sleep(nanoseconds: 300_000_000)
            if self.listening, self.generation == currentGeneration, self.request == nil { self.beginUtterance() }
        }
    }

    private func endUtterance() {
        silence?.cancel()
        engine.stop()
        if tapInstalled { engine.inputNode.removeTap(onBus: 0); tapInstalled = false }
        request?.endAudio()
        request = nil
        task?.cancel()
        task = nil
    }

    private func classify(_ text: String) {
        guard let modelPath = Self.modelPath else { return }
        let currentGeneration = generation
        worker.run(modelPath: modelPath, text: text) { [weak self] result in
            guard let self, self.listening, self.generation == currentGeneration else { return }
            switch result {
            case .success(let decision):
                guard let decision else { return }
                let confidence = String(format: "%.2f", decision.confidence)
                self.notice = "“\(text)” → \(decision.command?.rawValue ?? "no action") (\(decision.label) \(confidence))"
                if let command = decision.command { self.onCommand?(command) }
            case .failure(let error):
                self.report(error)
            }
        }
    }

    private func report(_ error: Error) {
        fail((error as? VoiceCommandError)?.message ?? error.localizedDescription)
    }
}
