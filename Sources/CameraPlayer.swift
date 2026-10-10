import SwiftUI
import WebRTC
import OSLog

@MainActor
final class CameraPlayer: ObservableObject {
    @Published private(set) var track: RTCVideoTrack?
    @Published private(set) var status = "Ready to connect"
    @Published private(set) var live = false
    @Published private(set) var connecting = false
    private var receiver: CameraReceiver?
    private var task: Task<Void, Never>?
    private static let logger = Logger(subsystem: "com.argos.ride", category: "Camera")

    func start() {
        stop()
        do { try CameraConnection.importProvisioningFile() }
        catch { status = error.localizedDescription; return }
        let configuration = CameraConnection.load()
        guard !configuration.password.isEmpty else {
            status = "Open Camera connection to add your viewer credentials."
            return
        }
        let client = CameraReceiver()
        receiver = client
        status = "Connecting to camera…"
        connecting = true
        client.onTrack = { [weak self, weak client] track in
            guard let self, let client, self.receiver === client else { return }
            self.track = track
        }
        client.onFailure = { [weak self, weak client] message in
            guard let self, let client, self.receiver === client else { return }
            self.fail(message, client: client)
        }
        task = Task { [weak self] in
            do {
                try await client.connect(configuration)
                try Task.checkCancellation()
                guard self?.receiver === client else { client.close(); return }
                self?.status = "Waiting for camera video…"
                let deadline = Date().addingTimeInterval(20)
                var reportedLive = false
                while !Task.isCancelled {
                    try await Task.sleep(for: .seconds(1))
                    guard let self, self.receiver === client else { return }
                    let sample = client.snapshot()
                    if let last = sample.lastFrame {
                        guard Date().timeIntervalSince(last) < 5 else {
                            throw CameraError("The camera stopped sending video. Check the publisher and retry.")
                        }
                        self.live = true
                        self.connecting = false
                        self.status = "Live · \(sample.width) × \(sample.height)"
                        if !reportedLive {
                            Self.logger.info("Camera decoded its first video frames.")
                            reportedLive = true
                        }
                    } else if Date() > deadline {
                        throw CameraError("No video received. Check the camera publisher and that your iPhone can reach the Pi over Wi-Fi or Tailscale.")
                    }
                    self.writeDiagnostics(client)
                }
            } catch {
                client.close()
                guard !Task.isCancelled, self?.receiver === client else { return }
                self?.fail(error.localizedDescription, client: client)
            }
        }
    }

    func stop() {
        task?.cancel()
        task = nil
        if let receiver {
            status = "Stream paused"
            writeDiagnostics(receiver)
            receiver.close()
        }
        receiver = nil
        track = nil
        live = false
        connecting = false
    }

    private func fail(_ message: String, client: CameraReceiver) {
        stop()
        status = message
        writeDiagnostics(client)
        Self.logger.error("Camera connection ended: \(message, privacy: .public)")
    }

    /// Small local health report for USB verification; no images or credentials.
    private func writeDiagnostics(_ client: CameraReceiver) {
        let sample = client.snapshot()
        let report: [String: Any] = ["timestamp": Date().timeIntervalSince1970,
            "status": status, "decodedFrames": sample.frames,
            "width": Int(sample.width), "height": Int(sample.height),
            "lastFrameAt": sample.lastFrame?.timeIntervalSince1970 ?? 0]
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("CameraDiagnostics.json")
        if let data = try? JSONSerialization.data(withJSONObject: report, options: .prettyPrinted) {
            try? data.write(to: url, options: .atomic)
        }
    }
}
