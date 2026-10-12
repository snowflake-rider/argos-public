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

    func testDoraemonPhrasesAndHintsKeepEveryPreviousCommand() throws {
        XCTAssertTrue(VoiceCommandText.hints.contains("아르고스 도라에몽"))
        let url = try XCTUnwrap(Bundle.main.url(forResource: "VoiceCommands", withExtension: "json"))
        let phrases = try JSONDecoder().decode([String: [String]].self, from: Data(contentsOf: url))
        XCTAssertEqual(Set(phrases.keys), Set(VoiceCommand.allCases.map(\.rawValue) + ["none"]))
        XCTAssertTrue(phrases["doraemon"]?.contains("현재 라이딩 설명해 줘") == true)
        for (label, phrase) in [("start", "출발"), ("pause", "정지"), ("finish", "끝"), ("weather", "오늘 날씨"), ("doraemon", "도라에몽")] {
            XCTAssertTrue(phrases[label]?.contains(phrase) == true)
        }
    }
}
