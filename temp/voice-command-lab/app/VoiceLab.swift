import SwiftUI
import Speech
import AVFoundation

/// Experimental only: shows what a spoken command would map to. Nothing here controls a ride.
struct Decision {
    let text: String
    let label: String
    let scores: [(label: String, score: Double)]
    let margin: Double
    let negated: Bool
    let accepted: Bool
    let milliseconds: Double
}

final class CommandClassifier {
    static let labels = ["start", "pause", "finish", "weather", "no_action"]
    // Same task prefix as the earlier EmbeddingGemma 2 classification experiments.
    static let prefix = "task: classification | query: "
    // Uncalibrated starting value; tune from Documents/voice-lab.jsonl.
    static let minimumMargin = 0.05
    // Embeddings handled negation poorly on the Pi and the iPhone, so it is a plain rule.
    static let negations = ["지 마", "지마", "지 말", "지말", "하지 않", "안 돼", "안돼", "don't", "do not", "dont"]

    private let bridge: EmbeddingBridge
    private var examples = [String: [[Double]]]()

    init() throws {
        guard let path = Bundle.main.path(forResource: "embeddinggemma-2-UD-Q4_K_XL", ofType: "gguf"),
              let url = Bundle.main.url(forResource: "commands", withExtension: "json") else {
            throw LabError(message: "모델 또는 commands.json이 앱에 없습니다")
        }
        bridge = EmbeddingBridge(modelPath: path)
        let phrases = try JSONDecoder().decode([String: [String]].self, from: Data(contentsOf: url))
        for label in Self.labels {
            examples[label] = try (phrases[label] ?? []).map(embed)
            guard examples[label]?.isEmpty == false else { throw LabError(message: "\(label) 예문이 없습니다") }
        }
    }

    private func embed(_ text: String) throws -> [Double] {
        guard let vector = bridge.embed(Self.prefix + text), vector.count == 768 else {
            throw LabError(message: bridge.status)
        }
        return vector.map(\.doubleValue)
    }

    func classify(_ text: String) throws -> Decision {
        let started = ProcessInfo.processInfo.systemUptime
        let vector = try embed(text)
        // Score each label by its closest example: label averages put "정지" and "끝" too close together.
        let scores = Self.labels.map { label in
            (label: label, score: examples[label]!.map { zip(vector, $0).reduce(0) { $0 + $1.0 * $1.1 } }.max()!)
        }.sorted { $0.score > $1.score }
        let margin = scores[0].score - scores[1].score
        let lowered = text.lowercased()
        let negated = Self.negations.contains { lowered.contains($0) }
        return Decision(text: text, label: scores[0].label, scores: scores, margin: margin, negated: negated,
                        accepted: !negated && scores[0].label != "no_action" && margin >= Self.minimumMargin,
                        milliseconds: (ProcessInfo.processInfo.systemUptime - started) * 1000)
    }
}

enum WakeWord {
    // Speech recognition spells the name several ways. "알고" alone is an ordinary word, so it needs 스.
    private static let pattern = try! NSRegularExpression(
        pattern: "아\\s*르\\s*고(\\s*[스쓰])?|알\\s*고\\s*[스쓰]|아\\s*고\\s*[스쓰]|argos", options: .caseInsensitive)
    static let hints = ["아르고스", "아르고스 주행 시작", "아르고스 주행 정지", "아르고스 주행 끝"]

    /// Text after the last wake word, or nil when the wake word was not said.
    static func command(in text: String) -> String? {
        let range = NSRange(text.startIndex..., in: text)
        guard let match = pattern.matches(in: text, range: range).last,
              let end = Range(match.range, in: text)?.upperBound else { return nil }
        return String(text[end...]).trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
    }
}

struct LabError: Error { let message: String }

@MainActor
final class VoiceLab: ObservableObject {
    @Published var status = "모델 불러오는 중…"
    @Published var ready = false
    @Published var listening = false
    @Published var korean = true
    @Published var heard = ""
    @Published var awake = false
    @Published var command = ""
    @Published var typed = ""
    @Published var decision: Decision?
    @Published var recognition = ""
    @Published var failure: String?

    private let queue = DispatchQueue(label: "argos.voicelab.embedding")
    private var classifier: CommandClassifier?
    private let engine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var silence: Task<Void, Never>?

    func load() {
        guard classifier == nil else { return }
        let started = Date()
        queue.async {
            let result = Result { try CommandClassifier() }
            DispatchQueue.main.async {
                switch result {
                case .success(let classifier):
                    self.classifier = classifier
                    self.ready = true
                    self.status = String(format: "준비됨 · 모델과 예문 준비 %.1f초", Date().timeIntervalSince(started))
                    NSLog("VoiceLab ready")
                    if ProcessInfo.processInfo.environment["VOICELAB_SELFTEST"] != nil { self.selfTest() }
                case .failure(let error):
                    self.status = "불러오기 실패: " + ((error as? LabError)?.message ?? error.localizedDescription)
                    NSLog("VoiceLab load failed: %@", self.status)
                }
            }
        }
    }

    private func selfTest() {
        for text in ["아르고스 오늘 날씨", "아르고스 날씨 알려줘", "아르고스 지금 몇 도야", "아르고스 덥다", "아르고스 온도", "아르고스 비 와?", "아르고스 출발", "아르고스 정지", "아르고스 끝", "알고스 출발", "아르고스 끝내지 마", "아르고스 출발하지 마", "아르고스 다시 출발", "아르고스 정지해", "아르고스 끝내자", "아르고스 스톱", "아르고스 오늘 날씨", "아르고스 고마워", "아르고스 주행 시작", "아르고스 주행 정지", "아르고스 주행 끝", "알고스 주행 시작",
                     "아르고 스 주행 끝", "Argos 주행 정지", "아르고스, 출발하자", "아르고스 주행 끝내지 마",
                     "아르고스 오늘 날씨 어때", "주행 시작", "나도 알고 있어 주행 시작", "아르고스",
                     "아르고스 주행 스타트", "아르고스 잠깐 쉬자", "아르고스 주행 종료해", "아르고스 그만하자",
                     "아르고스 배고파", "아르고스 주행 기록 보여줘", "아르고스 주행 정지해줘", "아르고스 주행 끝났어",
                     "아르고스 속도 얼마야", "아르고스 주행"] {
            if let command = WakeWord.command(in: text), !command.isEmpty {
                classify(command, source: "selftest")
            } else {
                NSLog("VoiceLab %@ -> ignored (no wake word or no command)", text)
            }
        }
    }

    /// `source: nil` is the live preview while speech is still arriving; it is not logged.
    func classify(_ text: String, source: String?) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, let classifier else { return }
        queue.async {
            let result = Result { try classifier.classify(text) }
            DispatchQueue.main.async {
                switch result {
                case .success(let decision):
                    self.failure = nil
                    self.decision = decision
                    if let source {
                        self.record(decision, source: source)
                        NSLog("VoiceLab %@ -> %@ accepted=%d negated=%d margin=%.3f %.0fms", text, decision.label,
                              decision.accepted ? 1 : 0, decision.negated ? 1 : 0, decision.margin, decision.milliseconds)
                    }
                case .failure(let error):
                    self.failure = "분류 실패: " + ((error as? LabError)?.message ?? error.localizedDescription)
                    NSLog("VoiceLab classify failed: %@", self.failure!)
                }
            }
        }
    }

    /// Typed input may include the wake word; without it the whole sentence is classified.
    func classifyTyped() {
        classify(WakeWord.command(in: typed) ?? typed, source: "typed")
    }

    func toggleListening() {
        if listening { stopListening(); return }
        Task {
            let speech = await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0 == .authorized) }
            }
            guard speech, await AVAudioApplication.requestRecordPermission() else {
                status = "설정에서 마이크와 음성 인식 권한을 허용해 주세요"
                return
            }
            listening = true
            UIApplication.shared.isIdleTimerDisabled = true
            beginSession()
        }
    }

    private func stopListening() {
        listening = false
        endSession()
        UIApplication.shared.isIdleTimerDisabled = false
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        status = "준비됨"
    }

    /// One recognition session covers one utterance; listening mode starts the next one automatically.
    private func beginSession() {
        do {
            guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: korean ? "ko-KR" : "en-US")),
                  recognizer.isAvailable else { throw LabError(message: "음성 인식기를 사용할 수 없습니다") }
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .measurement, options: .duckOthers)
            try session.setActive(true, options: .notifyOthersOnDeactivation)

            let request = SFSpeechAudioBufferRecognitionRequest()
            request.shouldReportPartialResults = true
            request.contextualStrings = WakeWord.hints
            // Without on-device support the audio is sent to Apple; the screen says which path ran.
            request.requiresOnDeviceRecognition = recognizer.supportsOnDeviceRecognition
            recognition = recognizer.supportsOnDeviceRecognition ? "기기 내 인식" : "Apple 서버 인식"
            self.request = request
            heard = ""
            awake = false
            command = ""

            let input = engine.inputNode
            input.installTap(onBus: 0, bufferSize: 1024, format: input.outputFormat(forBus: 0)) { buffer, _ in
                request.append(buffer)
            }
            engine.prepare()
            try engine.start()
            status = "듣는 중 · “아르고스 주행 시작”처럼 말해 보세요"

            task = recognizer.recognitionTask(with: request) { [weak self] result, error in
                let text = result?.bestTranscription.formattedString
                let done = result?.isFinal == true || error != nil
                Task { @MainActor in
                    guard let self, self.request === request else { return }
                    // The final result can arrive empty; keep the last words that were heard.
                    if let text, !text.isEmpty, text != self.heard { self.receive(text) }
                    if done { self.finishUtterance() }
                }
            }
        } catch {
            stopListening()
            status = "녹음 시작 실패: " + ((error as? LabError)?.message ?? error.localizedDescription)
        }
    }

    private func receive(_ text: String) {
        heard = text
        if let command = WakeWord.command(in: text) {
            awake = true
            self.command = command
            classify(command, source: nil)
        }
        // After the wake word alone, allow a longer pause before the command.
        let wait: UInt64 = awake && command.isEmpty ? 3_000_000_000 : 1_200_000_000
        silence?.cancel()
        silence = Task {
            try? await Task.sleep(nanoseconds: wait)
            if !Task.isCancelled { self.finishUtterance() }
        }
    }

    private func finishUtterance() {
        guard request != nil else { return }
        if awake, !command.isEmpty { classify(command, source: "speech") }
        endSession()
        guard listening else { return }
        Task {
            try? await Task.sleep(nanoseconds: 300_000_000)
            if self.listening, self.request == nil { self.beginSession() }
        }
    }

    private func endSession() {
        silence?.cancel()
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        request?.endAudio()
        request = nil
        task?.cancel()
        task = nil
    }

    private func record(_ decision: Decision, source: String) {
        let entry: [String: Any] = [
            "time": ISO8601DateFormatter().string(from: Date()),
            "source": source,
            "recognition": source == "speech" ? recognition : "",
            "heard": source == "speech" ? heard : "",
            "text": decision.text, "label": decision.label, "accepted": decision.accepted,
            "negated": decision.negated, "margin": decision.margin, "embedding_ms": decision.milliseconds,
            "scores": Dictionary(uniqueKeysWithValues: decision.scores.map { ($0.label, $0.score) }),
        ]
        guard var data = try? JSONSerialization.data(withJSONObject: entry, options: .sortedKeys) else { return }
        data.append(0x0A)
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("voice-lab.jsonl")
        if let handle = try? FileHandle(forWritingTo: url) {
            defer { try? handle.close() }
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: data)
        } else {
            try? data.write(to: url)
        }
    }
}

struct ContentView: View {
    @StateObject private var lab = VoiceLab()

    private let names = ["start": "주행 시작", "pause": "주행 정지", "finish": "주행 끝", "weather": "STM32 센서", "no_action": "아무것도 안 함"]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Text("Argos Voice Lab").font(.title.bold())
                Text(lab.status).font(.footnote).foregroundStyle(.secondary)

                Picker("언어", selection: $lab.korean) {
                    Text("한국어").tag(true)
                    Text("English").tag(false)
                }
                .pickerStyle(.segmented)
                .disabled(lab.listening)

                Button { lab.toggleListening() } label: {
                    Label(lab.listening ? "듣는 중 · 눌러서 끄기" : "항상 듣기 켜기",
                          systemImage: lab.listening ? "waveform.circle.fill" : "mic.circle.fill")
                        .font(.title3.bold())
                        .frame(maxWidth: .infinity, minHeight: 64)
                }
                .buttonStyle(.borderedProminent)
                .tint(lab.listening ? .red : .accentColor)
                .disabled(!lab.ready)
                .accessibilityIdentifier("listen")

                if lab.listening {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("들린 말 · \(lab.recognition)").font(.caption).foregroundStyle(.secondary)
                        Text(lab.heard.isEmpty ? "…" : lab.heard).foregroundStyle(lab.awake ? .primary : .secondary)
                        Text(lab.awake ? "“아르고스” 인식됨 → 명령: \(lab.command.isEmpty ? "…" : lab.command)"
                                       : "“아르고스”가 없으면 무시합니다")
                            .font(.footnote)
                            .foregroundStyle(lab.awake ? .green : .secondary)
                    }
                }

                HStack {
                    TextField("직접 입력해서 시험", text: $lab.typed)
                        .textFieldStyle(.roundedBorder)
                        .submitLabel(.done)
                        .onSubmit { lab.classifyTyped() }
                    Button("분류") { lab.classifyTyped() }
                        .disabled(!lab.ready || lab.typed.isEmpty)
                }

                if let failure = lab.failure { Text(failure).foregroundStyle(.red) }
                if let decision = lab.decision { result(decision) }
            }
            .padding()
        }
        .onAppear { lab.load() }
    }

    @ViewBuilder
    private func result(_ decision: Decision) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Divider()
            Text("“\(decision.text)”").font(.callout).foregroundStyle(.secondary)
            Text(decision.accepted ? names[decision.label]! : "아무것도 안 함")
                .font(.largeTitle.bold())
                .foregroundStyle(decision.accepted ? .green : .secondary)
                .accessibilityIdentifier("decision")
            if decision.negated {
                Text("부정 표현이 있어 실행하지 않습니다.").font(.footnote)
            } else if decision.accepted, decision.label == "finish" {
                Text("실제 앱에서는 종료 전에 확인을 한 번 더 받습니다.").font(.footnote)
            } else if !decision.accepted, decision.label != "no_action" {
                Text("가장 가까운 것은 ‘\(names[decision.label]!)’이지만 점수 차이가 작아 보류했습니다.").font(.footnote)
            }
            ForEach(decision.scores, id: \.label) { item in
                HStack {
                    Text(names[item.label]!).frame(width: 110, alignment: .leading)
                    ProgressView(value: min(max(item.score, 0), 1))
                    Text(String(format: "%.3f", item.score)).monospacedDigit()
                }
                .font(.footnote)
            }
            Text(String(format: "1·2위 점수 차 %.3f (기준 %.2f) · 분류 %.0f ms",
                        decision.margin, CommandClassifier.minimumMargin, decision.milliseconds))
                .font(.caption).foregroundStyle(.secondary)
        }
    }
}

@main
struct ArgosVoiceLabApp: App {
    var body: some Scene {
        WindowGroup { ContentView() }
    }
}
