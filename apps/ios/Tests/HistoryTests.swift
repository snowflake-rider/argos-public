import CoreLocation
import XCTest
@testable import Argos

final class HistoryTrackTests: XCTestCase {
    func testOnlyFinishedSessionsWithBothBoundariesAreValid() {
        let id = UUID().uuidString
        XCTAssertFalse(HistorySession(id:id,device:"pi0805",startedAtMs:1000,stoppedAtMs:nil,
            status:"recording",synthetic:false).isValid)
        XCTAssertFalse(HistorySession(id:id,device:"pi0805",startedAtMs:1000,stoppedAtMs:nil,
            status:"paused",synthetic:false).isValid)
        XCTAssertFalse(HistorySession(id:id,device:"pi0805",startedAtMs:1000,stoppedAtMs:999,
            status:"finished",synthetic:false).isValid)
        XCTAssertTrue(HistorySession(id:id,device:"pi0805",startedAtMs:1000,stoppedAtMs:2000,
            status:"finished",synthetic:false).isValid)
    }
    private func point(_ id: String, _ seconds: Double, lon: Double = 126.76) -> HistoryPoint {
        HistoryPoint(id: id, timeMs: 100_000 + seconds * 1000, lat: 37.65, lon: lon,
                     speedKmh: 12, synthetic: true)
    }
    private func track(_ points: [HistoryPoint], pauses: [[Double]] = [], duration: Double = 30) -> HistoryTrack {
        let session = HistorySession(id: UUID().uuidString, device: "pi0805", startedAtMs: 100_000,
            stoppedAtMs: 100_000 + duration * 1000, status: "finished", synthetic: true)
        let page = HistoryRoutePage(session: session, source: "pi0805", pauses: pauses,
            snapshotAtMs: 200_000, points: points, nextCursor: nil, more: false)
        return HistoryTrack(page: page, points: points)
    }

    func testScrubUsesTimeRatherThanSampleIndexAndHitsBothEndpoints() throws {
        let value = track([point("1",0),point("2",1,lon:126.76001),point("3",10,lon:126.7601)], duration:10)
        XCTAssertEqual(try XCTUnwrap(value.position(at:0)).coordinate.longitude,126.76,accuracy:0.00000001)
        XCTAssertEqual(try XCTUnwrap(value.position(at:5)).coordinate.longitude,126.76005,accuracy:0.00000001)
        XCTAssertEqual(try XCTUnwrap(value.position(at:10)).coordinate.longitude,126.7601,accuracy:0.00000001)
        XCTAssertEqual(value.segments.count,1)
        XCTAssertGreaterThan(value.distanceMeters,8)
    }

    func testScrubbingToTheExactEndDoesNotOvershootTheFinalMillisecond() throws {
        let start = 1_791_800_000_001.0, stop = start + 307
        let session = HistorySession(id: "ride", device: "iphone", startedAtMs: start,
                                     stoppedAtMs: stop, status: "finished", synthetic: true)
        let fix = HistoryPoint(id: "1", timeMs: stop, lat: 37, lon: 127, speedKmh: nil, synthetic: true)
        let page = HistoryRoutePage(session: session, source: "iphone", pauses: [],
                                    snapshotAtMs: stop, points: [fix], nextCursor: nil, more: false)
        let value = HistoryTrack(page: page, points: page.points)
        XCTAssertEqual(value.duration, 0.307, accuracy: 1e-9)
        XCTAssertEqual(try XCTUnwrap(value.position(at: value.duration)).coordinate.longitude, 127)
    }

    func testFractionalMillisecondBoundariesKeepStartAndEndFixes() throws {
        let start = 1_791_800_000_000.75, stop = 1_791_800_001_000.125
        let session = HistorySession(id: "ride", device: "iphone", startedAtMs: start,
                                     stoppedAtMs: stop, status: "finished", synthetic: true)
        let fixes = [HistoryPoint(id: "1", timeMs: start, lat: 37, lon: 127, speedKmh: 8, synthetic: true),
                     HistoryPoint(id: "2", timeMs: stop, lat: 37, lon: 127.0001, speedKmh: 9, synthetic: true)]
        let page = HistoryRoutePage(session: session, source: "iphone", pauses: [],
                                    snapshotAtMs: stop, points: fixes, nextCursor: nil, more: false)
        let track = HistoryTrack(page: page, points: fixes)
        XCTAssertEqual(track.duration, 0.999375, accuracy: 1e-9)
        XCTAssertEqual(try XCTUnwrap(track.position(at: 0)).speedKmh, 8)
        XCTAssertEqual(try XCTUnwrap(track.position(at: track.duration)).speedKmh, 9)
        XCTAssertEqual(try XCTUnwrap(track.position(at: track.duration / 2)).coordinate.longitude,
                       127.00005, accuracy: 1e-8)
    }

    func testPausesGapsAndImpossibleJumpsNeverInterpolateOrJoin() {
        let value = track([point("1",0),point("2",1,lon:126.76001),point("3",6,lon:126.76003),
                           point("4",20,lon:126.76004),point("5",21,lon:128)],
                          pauses:[[102_000,105_000]])
        XCTAssertEqual(value.segments.count,4)
        XCTAssertTrue(value.isPaused(at:3))
        XCTAssertNil(value.position(at:3))
        XCTAssertNil(value.position(at:5.5))
        XCTAssertNil(value.position(at:15))
        XCTAssertNil(value.position(at:20.5))
        XCTAssertNil(value.position(at:30))
        XCTAssertLessThan(value.distanceMeters,2)
    }

    func testSortsDeduplicatesAndRejectsInvalidOrOutOfSessionPoints() {
        let value = track([point("3",1,lon:126.76001),point("1",0),point("2",1),
                           point("4",2,lon:999),point("5",31),point("6",-1)])
        XCTAssertEqual(value.points.map(\.id),["1","3"])
        XCTAssertEqual(value.segments.count,1)
        XCTAssertTrue(value.synthetic)
        XCTAssertTrue(track([]).points.isEmpty)
        XCTAssertNil(track([]).position(at:0))
    }
}

/// The first request can finish after its view has disappeared and reopened.
@MainActor
private final class SlowHistory: RideHistoryService {
    var first: CheckedContinuation<Void, Never>?
    var requests = 0

    private func session() async -> HistorySession {
        requests += 1
        let old = requests == 1
        if old { await withCheckedContinuation { first = $0 } }
        return HistorySession(id: "ride", device: "pi0805", startedAtMs: 1_000,
                              stoppedAtMs: old ? 2_000 : 3_000, status: "finished", synthetic: true)
    }

    func sessions(after cursor: String?) async throws -> HistoryPage {
        HistoryPage(sessions: [await session()], nextCursor: nil, more: false)
    }

    func route(for sessionID: String) async throws -> HistoryTrack {
        let page = HistoryRoutePage(session: await session(), source: "pi0805", pauses: [],
                                    snapshotAtMs: 5_000, points: [], nextCursor: nil, more: false)
        return HistoryTrack(page: page, points: [])
    }
}

@MainActor
final class HistoryLoadingTests: XCTestCase {
    func testReopeningHistoryWhileItsCancelledRequestFinishesFetchesRides() async throws {
        let service = SlowHistory()
        let model = RideHistoryModel(service: service)
        let old = Task { await model.load() }
        for _ in 0..<100 where service.first == nil { await Task.yield() }
        let held = try XCTUnwrap(service.first)
        old.cancel()
        await model.load()
        held.resume()
        await old.value
        XCTAssertEqual(model.sessions.first?.stoppedAtMs, 3_000)
        XCTAssertFalse(model.loading)
    }

    func testNewerPlaybackRequestWinsEvenIfThePreviousDownloadReturnsLast() async throws {
        let service = SlowHistory()
        let model = HistoryDetailModel(service: service, sessionID: "ride")
        let old = Task { await model.load() }
        for _ in 0..<100 where service.first == nil { await Task.yield() }
        let held = try XCTUnwrap(service.first)
        await model.load()
        held.resume()
        await old.value
        XCTAssertEqual(model.track?.duration, 2)
        XCTAssertFalse(model.loading)
    }
}

private final class HistoryURLProtocol: URLProtocol {
    static var respond: ((URLRequest) throws -> (Int, Data))?
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        do {
            let (status, data) = try Self.respond!(request)
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url:request.url!, statusCode:status,
                httpVersion:nil, headerFields:["Content-Type":"application/json"])!, cacheStoragePolicy:.notAllowed)
            client?.urlProtocol(self, didLoad:data)
            client?.urlProtocolDidFinishLoading(self)
        } catch { client?.urlProtocol(self, didFailWithError:error) }
    }
    override func stopLoading() {}
}

@MainActor
final class HistoryClientTests: XCTestCase {
    func testStoredNonUUIDUsesQueryOnEveryPageWithoutChangingTheID() async throws {
        let transport = StubURLProtocol.session()
        defer { transport.invalidateAndCancel(); StubURLProtocol.respond = nil }
        var client = RideHistoryClient(userID: nil)
        client.api.baseURL = URL(string: "https://example.invalid")
        client.api.transport = transport
        client.api.token = { "test-identity" }
        let prefix = "a/서울?x + &cursor=other#%2F"
        let id = prefix + String(repeating: "x", count: 512 - prefix.utf8.count)
        var requests = 0
        StubURLProtocol.respond = { request in
            requests += 1
            let parts = try XCTUnwrap(URLComponents(url: request.url!, resolvingAgainstBaseURL: false))
            XCTAssertEqual(parts.path, "/v1/history/points")
            XCTAssertFalse(parts.percentEncodedQuery?.contains("+") ?? true, "A literal + is a space in a form query")
            let items = try XCTUnwrap(parts.queryItems)
            XCTAssertEqual(items.filter { $0.name == "session_id" }.compactMap(\.value), [id])
            XCTAssertEqual(items.filter { $0.name == "cursor" }.compactMap(\.value), requests == 1 ? [] : ["next"])
            let payload: [String: Any] = [
                "session": ["id": id, "device": "pi0805", "started_at_ms": 100_000,
                            "stopped_at_ms": 101_000, "status": "finished", "synthetic": true],
                "source": "pi0805", "pauses": [], "snapshot_at_ms": 200_000, "points": [],
                "more": requests == 1, "next_cursor": requests == 1 ? "next" : NSNull()
            ]
            return (200, try JSONSerialization.data(withJSONObject: payload))
        }
        let result = try await client.route(for: id)
        XCTAssertEqual(result.session.id, id)
        XCTAssertEqual(requests, 2)
        for invalid in ["", "a\u{0}b", String(repeating: "한", count: 171)] {
            do { _ = try await client.route(for: invalid); XCTFail("Invalid ID accepted") }
            catch HistoryError.invalidResponse { }
        }
        XCTAssertEqual(requests, 2, "Invalid IDs must not reach the server")
    }

    func testAuthenticatedPaginationLoadsAllPointsAndPreservesSource() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [HistoryURLProtocol.self]
        let transport = URLSession(configuration:configuration)
        defer { transport.invalidateAndCancel(); HistoryURLProtocol.respond = nil }
        var client = RideHistoryClient(userID:nil)
        client.api.baseURL = URL(string:"https://example.invalid")
        client.api.transport = transport; client.api.token = { "test-identity" }
        let id = "00000000-0000-4000-8000-000000000001"
        var requests = 0
        HistoryURLProtocol.respond = { request in
            requests += 1
            XCTAssertEqual(request.url?.path,"/v1/history/" + id + "/points")
            XCTAssertEqual(request.value(forHTTPHeaderField:"Authorization"),"Bearer test-identity")
            if requests == 2 { XCTAssertEqual(URLComponents(url:request.url!,resolvingAgainstBaseURL:false)?.queryItems?.first?.value,"next") }
            let stamp = requests == 1 ? 100_000 : 101_000
            let payload: [String:Any] = [
                "session":["id":id,"device":"iphone","started_at_ms":100_000,"stopped_at_ms":101_000,
                           "status":"finished","synthetic":false],
                "source":"iphone","pauses":[],"snapshot_at_ms":200_000,
                "points":[["id":String(requests),"time_ms":stamp,"lat":37.65,"lon":126.76,
                           "speed_kmh":10,"synthetic":false]],
                "more":requests == 1,"next_cursor":requests == 1 ? "next" : NSNull()]
            return (200,try JSONSerialization.data(withJSONObject:payload))
        }
        let track = try await client.route(for:id)
        XCTAssertEqual(requests,2)
        XCTAssertEqual(track.points.count,2)
        XCTAssertEqual(track.source,"iphone")
    }

    func testUnauthorizedAndMalformedResponsesFailClosed() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [HistoryURLProtocol.self]
        let transport = URLSession(configuration:configuration)
        defer { transport.invalidateAndCancel(); HistoryURLProtocol.respond = nil }
        var client = RideHistoryClient(userID:nil)
        client.api.baseURL = URL(string:"https://example.invalid")
        client.api.transport = transport; client.api.token = { "expired" }
        HistoryURLProtocol.respond = { _ in (401,Data()) }
        do { _ = try await client.sessions(after:nil); XCTFail("Expected sign-in error") }
        catch RideSessionError.signIn { }
        HistoryURLProtocol.respond = { _ in (200,Data("{}".utf8)) }
        do { _ = try await client.sessions(after:nil); XCTFail("Expected invalid response") }
        catch HistoryError.invalidResponse { }
    }
}
