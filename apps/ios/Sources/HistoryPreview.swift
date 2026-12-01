#if DEBUG && targetEnvironment(simulator)
import Foundation

/// Offline UI fixture. This branch cannot be included in an iPhone build.
@MainActor
struct HistoryPreviewService: RideHistoryService {
    static let id = "00000000-0000-4000-8000-000000000001"
    private var session: HistorySession {
        HistorySession(id: Self.id, device: "pi0805", startedAtMs: 1_791_712_808_000,
            stoppedAtMs: 1_791_714_592_000, status: "finished", synthetic: true)
    }
    func sessions(after cursor: String?) async throws -> HistoryPage {
        HistoryPage(sessions: [session], nextCursor: nil, more: false)
    }
    func route(for sessionID: String) async throws -> HistoryTrack {
        let anchors: [(Double, Double)] = [
            (37.6558,126.7691),(37.6534,126.7694),(37.6495,126.7725),
            (37.6521,126.7645),(37.6550,126.7635),(37.6582,126.7610),
            (37.6620,126.7565),(37.6645,126.7540),(37.6612,126.7615),
            (37.6575,126.7670),(37.6558,126.7691)]
        let points = (0...1784).map { index -> HistoryPoint in
            let progress = Double(index) / 1784 * Double(anchors.count - 1)
            let segment = min(anchors.count - 2, Int(progress))
            let fraction = progress - Double(segment)
            let a = anchors[segment], b = anchors[segment + 1]
            return HistoryPoint(id: String(index + 1), timeMs: session.startedAtMs + Double(index) * 1000,
                lat: a.0 + (b.0 - a.0) * fraction, lon: a.1 + (b.1 - a.1) * fraction,
                speedKmh: 9.8, synthetic: true)
        }
        let page = HistoryRoutePage(session: session, source: "pi0805", pauses: [],
            snapshotAtMs: session.stoppedAtMs! + 1000, points: points, nextCursor: nil, more: false)
        return HistoryTrack(page: page, points: points)
    }
}
#endif
