import XCTest
@testable import Argos

/// Answers every request of a test `URLSession` from `respond`; throwing stands for "no reply".
final class StubURLProtocol: URLProtocol {
    static var respond: ((URLRequest) throws -> (Int, Data))?
    static var requests: [URLRequest] = []

    static func session() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        return URLSession(configuration: configuration)
    }

    /// URLSession hands a protocol the request body as a stream.
    static func body(_ request: URLRequest) -> Data? {
        if let data = request.httpBody { return data }
        guard let stream = request.httpBodyStream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data(), buffer = [UInt8](repeating: 0, count: 4096)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            if count <= 0 { break }
            data.append(buffer, count: count)
        }
        return data
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.requests.append(request)
        do {
            let (status, data) = try Self.respond!(request)
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: status,
                httpVersion: nil, headerFields: ["Content-Type": "application/json"])!, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch { client?.urlProtocol(self, didFailWithError: error) }
    }
    override func stopLoading() {}
}

/// Which HTTP outcome each Mac API client reports as which of its own errors.
@MainActor
final class MacAPIClientErrorTests: XCTestCase {
    private var transport: URLSession!
    private let sessionJSON = Data(#"{"session":{"id":"s","device":"pi0805","revision":1,"started_at_ms":1,"stopped_at_ms":null,"paused_at_ms":null,"status":"recording"}}"#.utf8)

    override func setUp() {
        transport = StubURLProtocol.session()
        StubURLProtocol.requests = []
    }

    override func tearDown() {
        transport.invalidateAndCancel()
        StubURLProtocol.respond = nil
    }

    private func reply(_ status: Int, _ body: String = "") {
        StubURLProtocol.respond = { _ in (status, Data(body.utf8)) }
    }

    private func noReply() {
        StubURLProtocol.respond = { _ in throw URLError(.notConnectedToInternet) }
    }

    private func sessionClient(configured: Bool = true) -> RideSessionClient {
        var client = RideSessionClient(userID: nil, info: configured ? ["ArgosSessionAPIURL": "https://example.invalid"] : [:])
        client.api.transport = transport
        client.api.token = { "identity" }
        return client
    }

    private func gpsClient(configured: Bool = true) -> PhoneGPSClient {
        PhoneGPSClient(session: sessionClient(configured: configured))
    }

    private func historyClient(configured: Bool = true) -> RideHistoryClient {
        var client = RideHistoryClient(userID: nil)
        client.api = sessionClient(configured: configured).api
        return client
    }

    private func sessionError(_ client: RideSessionClient? = nil, post: Bool = true) async -> Error? {
        do {
            if post { _ = try await (client ?? sessionClient()).send(RideSessionCommand(action: "start", requestID: "r")) }
            else { _ = try await (client ?? sessionClient()).current() }
            return nil
        } catch { return error }
    }

    // MARK: Session

    func testSessionRequestsCarryTheTokenAndTheCommand() async throws {
        StubURLProtocol.respond = { _ in (200, self.sessionJSON) }
        let current = try await sessionClient().current()
        XCTAssertEqual(current?.id, "s")
        let sent = try await sessionClient().send(RideSessionCommand(action: "pause", sessionID: "s", revision: 1))
        XCTAssertEqual(sent.status, "recording")
        let get = StubURLProtocol.requests[0], post = StubURLProtocol.requests[1]
        XCTAssertEqual([get.httpMethod, post.httpMethod], ["GET", "POST"])
        XCTAssertEqual([get.url?.absoluteString, post.url?.absoluteString],
                       Array(repeating: "https://example.invalid/v1/session", count: 2))
        XCTAssertEqual(get.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(post.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(post.value(forHTTPHeaderField: "Content-Type"), "application/json")
        XCTAssertEqual(get.timeoutInterval, 12)
        XCTAssertNil(StubURLProtocol.body(get))
        let body = try XCTUnwrap(StubURLProtocol.body(post))
        XCTAssertEqual(try JSONSerialization.jsonObject(with: body) as? NSDictionary,
                       ["action": "pause", "session_id": "s", "revision": 1])
    }

    func testSessionStatusesMapToSignInConflictRejectedOrUnavailable() async {
        reply(401)
        if case RideSessionError.signIn? = await sessionError() {} else { XCTFail("401 is sign-in") }
        reply(409, #"{"error":{"message":"stale"}}"#)
        if case RideSessionError.conflict? = await sessionError() {} else { XCTFail("409 is a conflict") }
        reply(422, #"{"error":{"message":"No Pi is assigned to this account."}}"#)
        if case RideSessionError.rejected(let message)? = await sessionError() {
            XCTAssertEqual(message, "No Pi is assigned to this account.")
        } else { XCTFail("the server's message is shown") }
        reply(404, #"{"error":{"message":"gone"}}"#)
        if case RideSessionError.rejected("gone")? = await sessionError(post: false) {} else { XCTFail("404 with a message") }
        reply(502, "<html>bad gateway</html>")
        if case RideSessionError.unavailable? = await sessionError() {} else { XCTFail("no message is unavailable") }
        noReply()
        if case RideSessionError.unavailable? = await sessionError() {} else { XCTFail("no reply is unavailable") }
    }

    func testSessionConfigurationEmptyAndMalformedReplies() async throws {
        reply(200, "{}")
        if case RideSessionError.configuration? = await sessionError(sessionClient(configured: false)) {}
        else { XCTFail("no address is a configuration error") }
        XCTAssertTrue(StubURLProtocol.requests.isEmpty)
        reply(200, #"{"session":null}"#)
        let none = try await sessionClient().current()
        XCTAssertNil(none)
        if case RideSessionError.unavailable? = await sessionError() {} else { XCTFail("a command must return a session") }
        reply(200, "not json")
        let malformed = await sessionError()
        XCTAssertTrue(malformed is DecodingError, "a malformed 200 surfaces the decoding error")
    }

    func testServerAddressComesFromTheInfoPlistAndMustBeHTTPS() {
        func address(_ info: [String: Any]) -> String? { MacAPI(userID: nil, info: info).url("v1/session")?.absoluteString }
        XCTAssertEqual(address(["ArgosSessionAPIURL": "https://mac.example"]), "https://mac.example/v1/session")
        XCTAssertNil(address(["ArgosSessionAPIURL": "ftp://mac.example"]))
        XCTAssertNil(address(["ArgosSessionAPIURL": "https://user:secret@mac.example"]))
        XCTAssertNil(address([:]))
        XCTAssertTrue(MacAPI.accepts(URL(string: "https://mac.example")!))
    }

    // MARK: Phone GPS

    private func gpsError(_ client: PhoneGPSClient? = nil) async -> PhoneGPSUploadError? {
        do { try await (client ?? gpsClient()).send(sessionID: "s", points: []); return nil }
        catch { return error as? PhoneGPSUploadError }
    }

    func testPhoneGPSPostsToSessionPointsAndMapsStatuses() async throws {
        reply(200)
        let accepted = await gpsError()
        XCTAssertNil(accepted)
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertEqual(request.url?.absoluteString, "https://example.invalid/v1/session/points")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Content-Type"), "application/json")
        XCTAssertEqual(request.timeoutInterval, 12)
        let body = try XCTUnwrap(StubURLProtocol.body(request))
        XCTAssertEqual(try JSONSerialization.jsonObject(with: body) as? NSDictionary, ["session_id": "s", "points": []])
        for status in [400, 404, 413] {
            reply(status)
            let error = await gpsError()
            XCTAssertEqual(error, .rejected, "\(status) can never succeed")
        }
        for status in [401, 409, 429, 500, 503] {
            reply(status)
            let error = await gpsError()
            XCTAssertEqual(error, .unavailable, "\(status) is retried")
        }
        noReply()
        let offline = await gpsError()
        XCTAssertEqual(offline, .unavailable)
    }

    func testPhoneGPSWithoutAddressIsRejectedAndWithoutTokenIsRetried() async {
        reply(200)
        let unconfigured = await gpsError(gpsClient(configured: false))
        XCTAssertEqual(unconfigured, .rejected)
        var client = gpsClient()
        client.api.token = { throw MacAPIError.signIn }
        let signedOut = await gpsError(client)
        XCTAssertEqual(signedOut, .unavailable)
        XCTAssertTrue(StubURLProtocol.requests.isEmpty)
    }

    // MARK: History

    private func historyError(_ client: RideHistoryClient? = nil) async -> Error? {
        do { _ = try await (client ?? historyClient()).sessions(after: "next"); return nil } catch { return error }
    }

    func testHistoryMapsMissingUnavailableAndConfiguration() async throws {
        reply(404)
        if case HistoryError.missingRide? = await historyError() {} else { XCTFail("404 is a missing ride") }
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.url?.absoluteString, "https://example.invalid/v1/history?cursor=next")
        XCTAssertEqual(request.httpMethod, "GET")
        XCTAssertEqual(request.timeoutInterval, 20)
        for status in [409, 500] {
            reply(status, #"{"error":{"message":"ignored"}}"#)
            if case RideSessionError.unavailable? = await historyError() {} else { XCTFail("\(status) is unavailable") }
        }
        noReply()
        if case RideSessionError.unavailable? = await historyError() {} else { XCTFail("no reply is unavailable") }
        if case RideSessionError.configuration? = await historyError(historyClient(configured: false)) {}
        else { XCTFail("no address is a configuration error") }
    }

    // MARK: Room environment

    func testRoomEnvironmentNeedsAnAddressAndASignedInUser() async {
        do { _ = try await RoomEnvironmentClient.latest(info: [:]); XCTFail("expected a configuration error") }
        catch RoomEnvironmentError.configuration {} catch { XCTFail("\(error)") }
        // A developer's simulator may retain a Google user in its keychain.
        var signedOut = sessionClient().api
        signedOut.token = { throw MacAPIError.signIn }
        do { _ = try await RoomEnvironmentClient.latest(api: signedOut); XCTFail("expected sign-in") }
        catch RoomEnvironmentError.signIn {} catch { XCTFail("\(error)") }
    }

    func testRoomEnvironmentMapsStatuses() async throws {
        let api = sessionClient().api
        reply(200, #"{"environment":{"temperature_c":23.5,"humidity_pct":40,"light_pct":null,"age_seconds":3}}"#)
        let reading = try await RoomEnvironmentClient.latest(api: api)
        XCTAssertEqual(reading?.humidityPct, 40)
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.url?.absoluteString, "https://example.invalid/v1/environment/latest")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(request.timeoutInterval, 12)
        // No reading in the last day is an answer, not an error.
        reply(200, #"{"environment":null}"#)
        let none = try await RoomEnvironmentClient.latest(api: api)
        XCTAssertNil(none)
        reply(401)
        do { _ = try await RoomEnvironmentClient.latest(api: api); XCTFail("401 is sign-in") }
        catch RoomEnvironmentError.signIn {} catch { XCTFail("\(error)") }
        for (status, body) in [(500, ""), (404, ""), (200, "not json")] {
            reply(status, body)
            do { _ = try await RoomEnvironmentClient.latest(api: api); XCTFail("expected unavailable") }
            catch RoomEnvironmentError.unavailable {} catch { XCTFail("\(error)") }
        }
        noReply()
        do { _ = try await RoomEnvironmentClient.latest(api: api); XCTFail("expected unavailable") }
        catch RoomEnvironmentError.unavailable {} catch { XCTFail("\(error)") }
    }

    // MARK: Team

    func testTeamReadsMembersAndFailsQuietly() async throws {
        let client = CentralTeamClient(session: sessionClient())
        reply(200, #"{"members":[{"id":"2","name":"Rider 2","position":null,"sample_age_s":null}]}"#)
        let members = await client.members()
        XCTAssertEqual(members?.map(\.name), ["Rider 2"])
        XCTAssertEqual(members?.first?.status, "waiting_for_gps")
        let request = try XCTUnwrap(StubURLProtocol.requests.first)
        XCTAssertEqual(request.url?.absoluteString, "https://example.invalid/v1/team")
        XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer identity")
        XCTAssertEqual(request.timeoutInterval, 8)
        reply(500)
        let failed = await client.members()
        XCTAssertNil(failed)
    }
}
