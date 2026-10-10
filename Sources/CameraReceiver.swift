import Foundation
import WebRTC
import SwiftUI

private final class CameraRedirectPolicy: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

/// Signaling/lifecycle is driven by CameraPlayer on the main actor. WebRTC
/// delivers frames on its own queue; only the locked frame counters cross it.
final class CameraReceiver: NSObject, RTCPeerConnectionDelegate, RTCVideoRenderer {
    private static let factory: RTCPeerConnectionFactory = {
        RTCInitializeSSL()
        return RTCPeerConnectionFactory(encoderFactory: RTCDefaultVideoEncoderFactory(),
                                        decoderFactory: RTCDefaultVideoDecoderFactory())
    }()
    private static let session = URLSession(configuration: .ephemeral, delegate: CameraRedirectPolicy(), delegateQueue: nil)
    private var peer: RTCPeerConnection!
    private var track: RTCVideoTrack?
    private var resource: URL?
    private var authorization = ""
    private var closed = false
    private let lock = NSLock()
    private var frames = 0
    private var lastFrame: Date?
    private var width: Int32 = 0
    private var height: Int32 = 0
    var onTrack: ((RTCVideoTrack) -> Void)?
    var onFailure: ((String) -> Void)?

    override init() {
        super.init()
        let configuration = RTCConfiguration()
        configuration.sdpSemantics = .unifiedPlan
        configuration.iceServers = []
        peer = Self.factory.peerConnection(with: configuration,
            constraints: RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil), delegate: self)
        let transceiver = RTCRtpTransceiverInit()
        transceiver.direction = .recvOnly
        _ = peer?.addTransceiver(of: .video, init: transceiver)
    }

    @MainActor
    func connect(_ configuration: CameraConnection) async throws {
        guard let peer else { throw CameraError("Could not create the video player.") }
        let url = try CameraConnection.endpoint(configuration.address)
        authorization = "Basic " + Data("\(configuration.username):\(configuration.password)".utf8).base64EncodedString()
        let offer: RTCSessionDescription = try await withCheckedThrowingContinuation { continuation in
            peer.offer(for: RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil)) { offer, error in
                if let error { continuation.resume(throwing: error) }
                else if let offer { continuation.resume(returning: offer) }
                else { continuation.resume(throwing: CameraError("Could not negotiate video.")) }
            }
        }
        try Task.checkCancellation()
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            peer.setLocalDescription(offer) { error in
                if let error { continuation.resume(throwing: error) } else { continuation.resume() }
            }
        }
        let deadline = Date().addingTimeInterval(10)
        while peer.iceGatheringState != .complete {
            guard Date() < deadline else { throw CameraError("Video connection timed out. Check the network and retry.") }
            try await Task.sleep(for: .milliseconds(100))
        }
        try Task.checkCancellation()
        guard let local = peer.localDescription else { throw CameraError("Could not prepare video connection.") }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.httpMethod = "POST"
        request.setValue(authorization, forHTTPHeaderField: "Authorization")
        request.setValue("application/sdp", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data(local.sdp.utf8)
        let (data, response) = try await Self.session.data(for: request)
        guard let response = response as? HTTPURLResponse else { throw CameraError("Invalid camera response.") }
        switch response.statusCode {
        case 201: break
        case 401, 403: throw CameraError("Camera access was denied. Check the viewer credentials in Camera connection.")
        case 404, 503: throw CameraError("The Pi is online, but no camera feed is available. Start the camera publisher and retry.")
        default: throw CameraError("The camera returned HTTP \(response.statusCode). Please retry.")
        }
        if let location = response.value(forHTTPHeaderField: "Location"),
           let candidate = URL(string: location, relativeTo: url)?.absoluteURL,
           Self.sameOrigin(candidate, url) {
            resource = candidate
        }
        try Task.checkCancellation()
        guard !closed, let sdp = String(data: data, encoding: .utf8) else {
            throw CameraError("The camera returned an invalid video response.")
        }
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            peer.setRemoteDescription(RTCSessionDescription(type: .answer, sdp: sdp)) { error in
                if let error { continuation.resume(throwing: error) } else { continuation.resume() }
            }
        }
    }

    static func sameOrigin(_ a: URL, _ b: URL) -> Bool {
        func port(_ url: URL) -> Int { url.port ?? (url.scheme?.lowercased() == "https" ? 443 : 80) }
        return a.scheme?.lowercased() == b.scheme?.lowercased()
            && a.host?.lowercased() == b.host?.lowercased() && port(a) == port(b)
            && a.user == nil && a.password == nil
    }

    @MainActor
    func close() {
        if !closed {
            closed = true
            onTrack = nil
            onFailure = nil
            track?.remove(self)
            track = nil
            peer?.close()
        }
        if let resource {
            self.resource = nil
            var request = URLRequest(url: resource, timeoutInterval: 5)
            request.httpMethod = "DELETE"
            request.setValue(authorization, forHTTPHeaderField: "Authorization")
            Self.session.dataTask(with: request).resume()
        }
    }

    func snapshot() -> (frames: Int, lastFrame: Date?, width: Int32, height: Int32) {
        lock.lock()
        defer { lock.unlock() }
        return (frames, lastFrame, width, height)
    }

    func setSize(_ size: CGSize) {}
    func renderFrame(_ frame: RTCVideoFrame?) {
        guard let frame else { return }
        lock.lock()
        frames += 1
        lastFrame = .now
        width = frame.width
        height = frame.height
        lock.unlock()
    }

    private func received(_ video: RTCVideoTrack) {
        DispatchQueue.main.async { [weak self] in
            guard let self, !self.closed, self.track !== video else { return }
            self.track?.remove(self)
            self.track = video
            video.add(self)
            self.onTrack?(video)
        }
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didAdd rtpReceiver: RTCRtpReceiver, streams: [RTCMediaStream]) {
        if let video = rtpReceiver.track as? RTCVideoTrack { received(video) }
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didAdd stream: RTCMediaStream) {
        if let video = stream.videoTracks.first { received(video) }
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didChange newState: RTCIceConnectionState) {
        if newState == .failed {
            DispatchQueue.main.async { [weak self] in
                guard let self, !self.closed else { return }
                self.onFailure?("Video connection was lost. Check Wi-Fi or Tailscale and retry.")
            }
        }
    }
    func peerConnection(_ peerConnection: RTCPeerConnection, didChange stateChanged: RTCSignalingState) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didRemove stream: RTCMediaStream) {}
    func peerConnectionShouldNegotiate(_ peerConnection: RTCPeerConnection) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didChange newState: RTCIceGatheringState) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didGenerate candidate: RTCIceCandidate) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didRemove candidates: [RTCIceCandidate]) {}
    func peerConnection(_ peerConnection: RTCPeerConnection, didOpen dataChannel: RTCDataChannel) {}
}

struct CameraVideo: UIViewRepresentable {
    let track: RTCVideoTrack
    final class Coordinator { var track: RTCVideoTrack? }
    func makeCoordinator() -> Coordinator { Coordinator() }
    func makeUIView(context: Context) -> RTCMTLVideoView {
        let view = RTCMTLVideoView(frame: .zero)
        view.videoContentMode = .scaleAspectFit
        context.coordinator.track = track
        track.add(view)
        return view
    }
    func updateUIView(_ view: RTCMTLVideoView, context: Context) {
        guard context.coordinator.track !== track else { return }
        context.coordinator.track?.remove(view)
        context.coordinator.track = track
        track.add(view)
    }
    static func dismantleUIView(_ view: RTCMTLVideoView, coordinator: Coordinator) {
        coordinator.track?.remove(view)
        coordinator.track = nil
    }
}
