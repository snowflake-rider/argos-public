import XCTest
@testable import Argos

@MainActor
final class VoiceCommandTests: XCTestCase {
    func testCommandFollowsWakeWordSpellings() {
        XCTAssertEqual(VoiceCommandText.command(in: "아르고스 출발"), "출발")
        XCTAssertEqual(VoiceCommandText.command(in: "알고스 정지"), "정지")
        XCTAssertEqual(VoiceCommandText.command(in: "아르고 스, 끝."), "끝")
        XCTAssertEqual(VoiceCommandText.command(in: "Argos 출발"), "출발")
        XCTAssertEqual(VoiceCommandText.command(in: "아르고스 정지 아르고스 출발"), "출발")
        XCTAssertEqual(VoiceCommandText.command(in: "아르고스"), "")
        XCTAssertEqual(VoiceCommandText.command(in: "아르고스 도라에몽"), "도라에몽")
        XCTAssertEqual(VoiceCommandText.command(in: "알고스, 도라에몽!"), "도라에몽")
    }

    func testSpeechWithoutWakeWordIsIgnored() {
        XCTAssertNil(VoiceCommandText.command(in: "출발"))
        XCTAssertNil(VoiceCommandText.command(in: "도라에몽"))
        XCTAssertNil(VoiceCommandText.command(in: "나도 알고 있어 출발"))
    }

    func testRoomReadingDecodesAndMarksOldReadings() throws {
        let fresh = try RoomEnvironmentClient.decode(Data(
            #"{"environment":{"device":"stm32","temperature_c":31.0,"humidity_pct":41,"light_pct":68,"received_at_ms":1791737691205,"age_seconds":3.8}}"#.utf8))
        XCTAssertEqual(fresh?.summary, "STM32 room 31.0°C · humidity 41% · light 68%")
        let old = try RoomEnvironmentClient.decode(Data(
            #"{"environment":{"device":"stm32","temperature_c":-0.5,"humidity_pct":100,"light_pct":null,"received_at_ms":1,"age_seconds":185}}"#.utf8))
        XCTAssertEqual(old?.summary, "STM32 room -0.5°C · humidity 100% · 3 min ago")
        XCTAssertNil(try RoomEnvironmentClient.decode(Data(#"{"environment":null}"#.utf8)))
    }

    func testNegationsAreRecognized() {
        XCTAssertTrue(VoiceCommandText.isNegated("주행 끝내지 마"))
        XCTAssertTrue(VoiceCommandText.isNegated("Don't stop"))
        XCTAssertFalse(VoiceCommandText.isNegated("끝"))
        XCTAssertTrue(VoiceCommandText.isNegated("도라에몽 말하지 마"))
    }

    func testEveryCommandHasADescriptionAndAHint() throws {
        XCTAssertTrue(VoiceCommandText.hints.contains("아르고스 도라에몽"))
        let url = try XCTUnwrap(Bundle.main.url(forResource: "VoiceCommands", withExtension: "json"))
        let descriptions = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: url))
        XCTAssertEqual(Set(descriptions.keys), Set(VoiceCommand.allCases.map(\.rawValue) + ["none"]))
        for (label, word) in [("start", "출발"), ("pause", "정지"), ("finish", "끝"), ("weather", "날씨"), ("doraemon", "도라에몽")] {
            XCTAssertTrue(descriptions[label]?.contains(word) == true)
        }
    }
}

/// Runs the bundled model; skipped on machines whose Local.xcconfig does not name it.
final class VoiceCommandModelTests: XCTestCase {
    func testDecisionMakerClassifiesTypedCommands() throws {
        guard let path = Bundle.main.path(forResource: "voice-model", ofType: "litertlm") else {
            throw XCTSkip("voice model is not bundled")
        }
        let started = Date()
        let classifier = try VoiceCommandClassifier(modelPath: path)
        print("VOICE load+prewarm \(Date().timeIntervalSince(started))s")
        let cases: [(String, VoiceCommand?)] = [
            ("출발해", .start), ("이제 가자 출발", .start), ("라이딩 시작해줘", .start), ("다시 시작", .start), ("주행 재개", .start),
            ("멈춰", .pause), ("잠깐 정지", .pause), ("잠시 멈출게", .pause), ("일시 정지해줘", .pause), ("좀 쉬자", .pause),
            ("종료", .finish), ("라이딩 끝내자", .finish), ("이제 끝낼게", .finish), ("주행 저장하고 끝", .finish),
            ("날씨 알려줘", .weather), ("지금 몇 도야", .weather), ("오늘 더워", .weather), ("습도 어때", .weather), ("방 온도", .weather),
            ("도라에몽 불러줘", .doraemon), ("도라에몽 주행 어때", .doraemon), ("도라에몽 얼마나 왔어", .doraemon), ("지금 라이딩 요약해줘", .doraemon),
            ("고마워", nil), ("안녕", nil), ("음악 틀어줘", nil), ("집까지 얼마나 걸려", nil), ("전화 걸어줘", nil),
            ("오늘 저녁 뭐 먹지", nil), ("뒤에 차 와", nil), ("배터리 몇 퍼센트야", nil), ("지도 확대해줘", nil), ("아 힘들다", nil),
            ("출발하지 마", nil), ("끝내지 마", nil),
        ]
        var wrong = 0
        for (text, expected) in cases {
            let began = Date()
            let decision = try classifier.decision(for: text)
            let ok = decision.command == expected
            if !ok { wrong += 1 }
            print(String(format: "VOICE %@ %@ -> %@ %.3f (%.0f ms) want %@", ok ? "ok  " : "MISS", text, decision.label,
                         decision.confidence, Date().timeIntervalSince(began) * 1000, expected?.rawValue ?? "nil"))
        }
        print("VOICE wrong \(wrong)/\(cases.count)")
        XCTAssertEqual(wrong, 0)
    }
}
