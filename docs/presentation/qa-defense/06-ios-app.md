# 06. iPhone 앱 (argos-ios)

> 커밋 `83db76c` 기준이다. 메인 작업 폴더의 미커밋 변경과 다른 점은 [00-overview.md](00-overview.md#커밋되지-않은-변경과의-차이)에 있다.

분석 대상: 별도 Git 저장소 `argos-ios/` (브랜치 `feature/merge-navigation-optics`, 커밋 `8c39392`), `Sources/` Swift 38개 파일 4,880줄. 계약 상대는 워크트리의 `mac-server/api/argos_api/app.py`, `gps-api/argos_gps/`, 그리고 `argos-pi/src/sensor_stream.c` 로 확인했다.

## 한 줄 요약

SwiftUI + MapKit 네이티브 앱(iOS 17 이상)으로, 휴대폰 GPS 로 주행을 기록해 Mac API 에 올리고, Pi 가 UDP 8770 으로 밀어 주는 센서 값(GPS·UWB·레이더·LoRa)을 받아 지도·후방 레이더 패널·Telemetry 화면에 보여 준다.

## 역할과 경계

**하는 일**

- Google 로그인 후 주행 Start/Pause/Resume/Finish 를 Mac API `/v1/session` 에 보내고, 서버가 확인한 상태만 화면에 반영한다 ([PiRideTracker.swift:321](../../../apps/ios/Sources/PiRideTracker.swift#L321)).
- 주행 중 CoreLocation 위치를 걸러 거리·이동 시간·속도를 계산하고([RideMetrics.swift:48](../../../apps/ios/Sources/RideMetrics.swift#L48)), 같은 점을 `POST /v1/session/points` 로 올린다 ([PhoneGPSUpload.swift:109](../../../apps/ios/Sources/PhoneGPSUpload.swift#L109)).
- Pi 의 UDP 피드를 `NWListener` 로 수신해 센서별 최신 값만 보관한다 ([PiFeed.swift:156](../../../apps/ios/Sources/PiFeed.swift#L156)).
- 후방 레이더 프레임을 지도 위 PIP 패널에 그린다. 팀원 위치를 주황 점으로 그린다. 완료된 주행을 History 에서 시간축으로 재생한다.
- 선택 기능: 한국어 음성 명령(온디바이스 분류), 상대 라이더 음성 안내(문장은 서버가 만들고 읽기는 기기에서 한다).

**하지 않는 일**

- Pi 로 데이터를 보내지 않는다. UDP 리스너는 수신 전용이다 ([PiFeed.swift:84](../../../apps/ios/Sources/PiFeed.swift#L84)). Pi HTTP API 로는 팀 공유 임대(`POST /v1/team`)와 조회만 한다.
- NATS 에 접속하지 않는다. 지도 매칭, 경로 탐색(턴바이턴)도 하지 않는다.
- 레이더 경고 등급(`SAFE/CAUTION/WARNING/DANGER`)을 계산하지 않는다. Pi 가 계산한 `warning` 문자열을 그대로 색으로 바꾼다 ([RearRadarView.swift:71](../../../apps/ios/Sources/RearRadarView.swift#L71), 출처 [radar_protocol.c:92](../../../devices/pi/src/radar_protocol.c#L92)).
- 후방 레이더 경고를 소리나 진동으로 내지 않는다. `Sources/` 에 `AudioServices`, 햅틱, 로컬 알림 호출이 없다. 소리가 나는 곳은 상대 라이더 음성 안내 하나뿐이다 ([RideCommentary.swift:75](../../../apps/ios/Sources/RideCommentary.swift#L75)).

**연결되는 컴포넌트**

| 상대 | 방향 | 수단 | 근거 |
| --- | --- | --- | --- |
| Pi `argos-sensor-stream` | Pi → 앱 | UDP 8770, JSON 데이터그램 | [sensor_stream.c:160](../../../devices/pi/src/sensor_stream.c#L160), [PiFeed.swift:89](../../../apps/ios/Sources/PiFeed.swift#L89) |
| Pi `gps-api` (8766) | 앱 ↔ Pi | HTTP + Bearer 토큰, `GET/POST /v1/team` | [server.py:39](../../../devices/pi-gps-api/argos_gps/server.py#L39), [TeamView.swift:242](../../../apps/ios/Sources/TeamView.swift#L242) |
| Mac API (Tailscale HTTPS) | 앱 ↔ Mac | Google ID 토큰 Bearer | [app.py:307](../../../server/api/argos_api/app.py#L307), [RideSession.swift:81](../../../apps/ios/Sources/RideSession.swift#L81) |
| Google Sign-In SDK 10.0.0 | 앱 내부 | `GIDSignIn` | [project.yml:8](../../../apps/ios/project.yml#L8) |

## 파일 지도

`Sources/` 주요 파일. 뷰 전용 파일은 묶어서 적는다.

| 파일 | 줄 수 | 책임 |
| --- | --- | --- |
| `ArgosApp.swift` | 30 | 진입점. 로그인 여부로 `WelcomeView` / `MainTabView` 선택 |
| `MainTabView.swift` | 127 | 탭 5개, `PiRideTracker`·`TeamModel` 소유, scenePhase 에 따라 활성/중단 |
| `PiFeed.swift` | 181 | UDP 리스너, 데이터그램 검증·디코딩, 센서별 최신 값, 송신자 IP 검사 |
| `PiConnection.swift` | 199 | Pi 주소·토큰 설정, Keychain 저장, Pi HTTP 클라이언트(타임아웃 5초) |
| `PiRideTracker.swift` | 425 | 주행 상태 기계, 휴대폰 위치 수신, 서버 세션 동기화, Pi 위치 폴링 |
| `RideMetrics.swift` | 103 | 위치 필터와 거리·이동 시간·속도 누적(순수 struct) |
| `RideSession.swift` | 120 | `/v1/session` 클라이언트, Start 재시도 키 저장 |
| `PhoneGPSUpload.swift` | 149 | 휴대폰 GPS 업로드 큐(디스크 보관, 배치 200) |
| `RecordedRide.swift`, `RideTotals.swift` | 104, 60 | 최근 주행 경로 파일, 누적 합계(UserDefaults) |
| `PhoneMapLocation.swift` | 59 | `CLLocationManager` 래퍼와 주입용 프로토콜 |
| `RearRadar.swift` | 134 | 레이더 스냅샷 검증·신선도, `RearRadarModel` |
| `RearRadarLaneView.swift`, `RearRadarView.swift`, `FloatingRearRadar.swift` | 156, 85, 83 | 레이더 차선 그림, PIP 패널, 끌기·축소 |
| `Telemetry.swift`, `TelemetryView.swift` | 219, 126 | 센서 4종의 장치 상태·최신 값·신선도 판정과 표시 |
| `TeamView.swift`, `TeamMapPosition.swift`, `TeamMapOverlay.swift` | 318, 87, 92 | 팀원 위치 병합(Pi·Mac·UWB), 지도 마커와 화면 밖 방향 표시 |
| `RideHistory.swift`, `HistoryView.swift` | 299, 245 | History API 클라이언트, 구간 분리, 시간 보간, 지도 재생 |
| `GoogleSession.swift` | 86 | Google 로그인·복원·로그아웃 |
| `VoiceCommands.swift`, `EmbeddingBridge.mm` | 241, 80 | 음성 인식, 깨우는 말 검사, llama.cpp 임베딩 분류 |
| `RideCommentary.swift` | 118 | 30초마다 `/v1/commentary` 호출 후 TTS |
| `PiSimulation.swift` | 90 | DEBUG 전용 시뮬레이터 설정과 가짜 휴대폰 위치 |
| `RidingView.swift` | 445 | Navigation 화면(지도, 버튼, 오버레이) |
| 그 밖의 뷰와 보조 | — | `SettingsView`, `MetricsView`, `WelcomeView`, `PiConnectionView`, `PiSelection`, `RoomEnvironment`, `HistoryPreview`, `ArgosStyle` |

테스트: `Tests/` 20개 파일 105개 테스트 함수, `UITests/` 9개 파일 12개 테스트 함수(합계 3,016줄). 저장소에 `AGENTS.md` 는 없다. `Sources/Fonts/` 의 폰트 파일은 번들 자원이며 분석하지 않았다.

## 핵심 흐름

### A. Pi 센서 값이 화면에 나오기까지 (후방 레이더 기준)

1. Pi 의 `push_phone_feed` 스레드가 500ms 마다 레이더 스냅샷을, 두 번에 한 번(1초마다) LoRa 를 보낸다 ([sensor_stream.c:415](../../../devices/pi/src/sensor_stream.c#L415)). GPS 와 UWB 는 읽을 때마다 보낸다 ([sensor_stream.c:271](../../../devices/pi/src/sensor_stream.c#L271), [:342](../../../devices/pi/src/sensor_stream.c#L342)).
2. 봉투 형식은 `{"v":1,"kind","device","rider_id","session","seq","sent_at_ms","body"}` 이다 ([sensor_stream.c:164](../../../devices/pi/src/sensor_stream.c#L164)). 목적지는 Tailscale IPv4(100.64.0.0/10) 또는 루프백만 허용된다 ([sensor_stream.c:151](../../../devices/pi/src/sensor_stream.c#L151)).
3. 앱은 첫 구독 때 UDP 8770 에 `NWListener` 를 연다 ([PiFeed.swift:156](../../../apps/ios/Sources/PiFeed.swift#L156)). 송신자 주소가 100.64.0.0/10 또는 `fd7a:115c:a1e0::/48` 이 아니면 연결을 취소한다 ([PiFeed.swift:102](../../../apps/ios/Sources/PiFeed.swift#L102)).
4. `receiveMessage` 로 받은 바이트를 `@MainActor` 로 넘겨 `PiDatagram.decode` 가 검증한다 ([PiFeed.swift:175](../../../apps/ios/Sources/PiFeed.swift#L175), [:18](../../../apps/ios/Sources/PiFeed.swift#L18)).
5. `PiFeedState.accept` 가 같은 세션에서 `seq` 가 이전 이하인 데이터그램을 버리고, 센서 종류별 최신 한 개만 남긴다 ([PiFeed.swift:51](../../../apps/ios/Sources/PiFeed.swift#L51)).
6. 구독 핸들러가 호출된다. `RearRadarModel` 은 `kind == "radar"` 이고 선택된 Pi 의 것만 받아 `isFresh` 로 검증한 뒤 `@Published snapshot` 을 바꾼다 ([RearRadar.swift:61](../../../apps/ios/Sources/RearRadar.swift#L61), [:94](../../../apps/ios/Sources/RearRadar.swift#L94)).
7. `FloatingRearRadar` 가 0.25초 주기 `TimelineView` 안에서 패널을 다시 그린다 ([FloatingRearRadar.swift:18](../../../apps/ios/Sources/FloatingRearRadar.swift#L18)). 색은 Pi 의 `warning` 과 대상별 거리·TTC 로 정한다 ([RearRadarView.swift:80](../../../apps/ios/Sources/RearRadarView.swift#L80)).
8. 500ms 마다 도는 감시 Task 가 신선한 프레임이 없으면 `isReceiving = false` 로 바꾼다. 마지막 프레임은 남고 점만 회색이 된다 ([RearRadar.swift:66](../../../apps/ios/Sources/RearRadar.swift#L66)).

지연 요소(코드에서 확인되는 것만): Pi 의 전송 주기 500ms, Tailscale 전송, 메인 큐 → `Task { @MainActor }` 한 번의 hop, SwiftUI 재렌더. 실측한 종단 지연 값은 저장소에 없다.

### B. 주행 한 번 (Start → 점 업로드 → Finish)

1. Start 를 누르면 `start()` 가 포그라운드, 위치 권한, 신선한 휴대폰 위치를 확인한다 ([PiRideTracker.swift:251](../../../apps/ios/Sources/PiRideTracker.swift#L251)).
2. `changeSession("start")` 가 UUID `request_id` 를 만들어 UserDefaults 에 먼저 저장하고 `POST /v1/session` 을 보낸다 ([PiRideTracker.swift:324](../../../apps/ios/Sources/PiRideTracker.swift#L324)). 요청 타임아웃은 12초다 ([RideSession.swift:79](../../../apps/ios/Sources/RideSession.swift#L79)).
3. 응답이 오면 `acceptSession` 이 상태를 `.recording` 으로 바꾸고, 화면 꺼짐 방지를 켜고, 백그라운드 위치를 허용한다 ([PiRideTracker.swift:358](../../../apps/ios/Sources/PiRideTracker.swift#L358), [:382](../../../apps/ios/Sources/PiRideTracker.swift#L382)).
4. `CLLocationManager` 가 위치를 주면 `receivePhoneLocations` 가 시간순으로 정렬하고, Start 이전 시각의 점과 순서가 뒤집힌 점을 버린다 ([PiRideTracker.swift:128](../../../apps/ios/Sources/PiRideTracker.swift#L128)).
5. `RideMetrics.ingest` 가 정확도·신선도·속도를 검사하고 거리와 이동 시간을 누적한다 ([RideMetrics.swift:48](../../../apps/ios/Sources/RideMetrics.swift#L48)).
6. `ingest` 를 통과한 점은 서버 세션이 `recording` 일 때만 업로드 큐에 들어간다 ([PiRideTracker.swift:145](../../../apps/ios/Sources/PiRideTracker.swift#L145)).
7. 업로더는 한 번에 요청 하나, 1초에 최대 한 번, 같은 세션의 점을 200개까지 묶어 보낸다 ([PhoneGPSUpload.swift:120](../../../apps/ios/Sources/PhoneGPSUpload.swift#L120)).
8. 경로는 5초마다, 그리고 Pause/Finish/백그라운드 진입 때 `Application Support/Argos/RecordedRoutes` 에 원자적으로 저장된다 ([PiRideTracker.swift:166](../../../apps/ios/Sources/PiRideTracker.swift#L166), [RecordedRide.swift:82](../../../apps/ios/Sources/RecordedRide.swift#L82)).
9. Pause/Finish 는 `session_id` 와 `revision` 을 담아 보낸다. 서버 확인 후 `acceptSession` 이 남은 점을 강제 flush 한다 ([PiRideTracker.swift:334](../../../apps/ios/Sources/PiRideTracker.swift#L334), [:378](../../../apps/ios/Sources/PiRideTracker.swift#L378)).
10. History 탭은 `GET /v1/history` 와 `GET /v1/history/<id>/points` 를 커서로 끝까지 읽어 지도에 그린다 ([RideHistory.swift:127](../../../apps/ios/Sources/RideHistory.swift#L127)).

## 핵심 코드

**1) 데이터그램 검증** — [PiFeed.swift:18](../../../apps/ios/Sources/PiFeed.swift#L18)

```swift
    static func decode(_ data: Data, receivedAt: Date) -> PiDatagram? {
        guard data.count <= 4096,
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              json["v"] as? Int == 1,
              let kind = json["kind"] as? String, kinds.contains(kind),
              let device = json["device"] as? String,
              let rider = json["rider_id"] as? Int,
              (device == "pi0805" && rider == 1) || (device == "pi2304" && rider == 2),
              let session = json["session"] as? String, !session.isEmpty, session.count <= 64,
              let seq = json["seq"] as? Int, seq > 0,
              let sent = json["sent_at_ms"] as? Double, sent.isFinite, sent > 0, sent < 253_402_300_800_000,
              let body = json["body"] as? [String: Any] else { return nil }
        return .init(kind: kind, device: device, riderId: rider, session: session, seq: seq,
                     sentAtMs: sent, body: body, receivedAt: receivedAt)
    }
```

크기 4096바이트 이하, 버전 1, 종류 4개 중 하나, 장치와 라이더 번호의 짝이 맞아야 통과한다. 하나라도 어긋나면 조용히 버린다. 서명이나 토큰 검사는 없다.

**2) 순서 뒤바뀜과 Pi 재시작 처리** — [PiFeed.swift:51](../../../apps/ios/Sources/PiFeed.swift#L51)

```swift
    mutating func accept(_ datagram: PiDatagram) -> Bool {
        if datagram.session != session {
            session = datagram.session
            latest = [:]
        } else if let previous = latest[datagram.kind], datagram.seq <= previous.seq { return false }
        latest[datagram.kind] = datagram
        return true
    }
```

같은 세션에서는 `seq` 가 커야만 교체한다. 세션 문자열이 바뀌면 Pi 프로세스가 다시 시작한 것으로 보고 전부 비운다. 큐가 없으므로 밀린 값이 쌓이지 않는다.

**3) Pi 위치의 나이 계산** — [PiFeed.swift:71](../../../apps/ios/Sources/PiFeed.swift#L71)

```swift
        let age = (gps.sentAtMs - received) / 1000 + now.timeIntervalSince(gps.receivedAt)
        return PiState(storeId: gps.session, mode: "GPS", timestamp: gps.sentAtMs / 1000, ride: nil,
                       sampleAgeS: age, stale: age > 3, fixValid: fixed, position: point, importError: nil)
```

나이는 "Pi 시계끼리의 차(`sent_at_ms - received_at_ms`)"와 "휴대폰 시계끼리의 차(지금 - 도착 시각)"의 합이다. Pi 와 휴대폰의 시계를 서로 빼지 않으므로 두 기기의 시계가 달라도 결과가 틀어지지 않는다. 3초를 넘으면 stale 이다.

**4) 레이더 프레임 신선도** — [RearRadar.swift:34](../../../apps/ios/Sources/RearRadar.swift#L34)

```swift
    func isFresh(requestStartedAt: Date, now: Date) -> Bool {
        guard schemaVersion == 1, source == "rear-radar", status == "ok",
              connected, !stale, radarPresent == true,
              let ageSeconds, ageSeconds.isFinite, ageSeconds >= 0,
              now >= requestStartedAt, ageSeconds + now.timeIntervalSince(requestStartedAt) < 2,
              sequence != nil, targetCount == targets.count, targets.count <= 10,
              targets.allSatisfy(\.valid),
              ["SAFE", "CAUTION", "WARNING", "DANGER"].contains(warning) else { return false }
        return true
    }
```

Pi 가 보고한 프레임 나이에 도착 후 흐른 시간을 더해 2초 미만이어야 한다. 대상은 10개 이하이고 개수가 `target_count` 와 같아야 하며, 값 범위를 벗어난 대상이 하나라도 있으면 프레임 전체를 버린다.

**5) 세션 명령** — [PiRideTracker.swift:324](../../../apps/ios/Sources/PiRideTracker.swift#L324)

```swift
        if action == "start" {
            if startRequestID == nil { startRequestID = UUID().uuidString.lowercased() }
            sessionStore?.saveStart(startRequestID)
            command = RideSessionCommand(action: action, requestID: startRequestID)
        } else {
            guard let current = serverSession else {
                sessionNotice = "No saved session is available. Connect and try again."
                refreshSession()
                return
            }
            command = RideSessionCommand(action: action, sessionID: current.id, revision: current.revision)
        }
```

Start 는 보내기 전에 재시도 키를 디스크에 남긴다. 응답을 못 받고 앱이 죽어도 다음 Start 가 같은 키를 다시 쓴다([RideSession.swift:118](../../../apps/ios/Sources/RideSession.swift#L118)). 나머지 명령은 서버가 준 `revision` 을 돌려보내며, 409 가 오면 최신 상태를 다시 읽는다 ([PiRideTracker.swift:350](../../../apps/ios/Sources/PiRideTracker.swift#L350)).

**6) 업로드 큐 비우기** — [PhoneGPSUpload.swift:120](../../../apps/ios/Sources/PhoneGPSUpload.swift#L120)

```swift
    func flush(force: Bool = false) {
        guard !sending, let first = pending.first else { return }
        let date = now()
        if !force, let lastAttempt, date.timeIntervalSince(lastAttempt) < 1 { return }
        lastAttempt = date
        let batch = Array(pending.prefix { $0.sessionID == first.sessionID }.prefix(Self.batchSize))
        sending = true
        Task {
            var outcome: Result<Void, Error> = .success(())
            do { try await send(first.sessionID, batch.map(\.point)) } catch { outcome = .failure(error) }
            sending = false
            switch outcome {
            case .success, .failure(PhoneGPSUploadError.rejected):
                // New points are only appended, so the batch is still the front of the queue.
                pending.removeFirst(min(batch.count, pending.count))
                save()
                if !pending.isEmpty { flush(force: true) }
            case .failure:
                save()
            }
        }
    }
```

성공하거나 서버가 영구 거절(400/404/413, [PhoneGPSUpload.swift:69](../../../apps/ios/Sources/PhoneGPSUpload.swift#L69))한 배치만 큐에서 뺀다. 그 밖의 실패는 그대로 두고 디스크에 저장한다. 전부 `@MainActor` 에서 돌기 때문에 `sending` 플래그 하나로 동시 요청을 막는다.

**7) 위치 필터** — [RideMetrics.swift:37](../../../apps/ios/Sources/RideMetrics.swift#L37)

```swift
    static func isUsable(_ location: CLLocation, now: Date) -> Bool {
        CLLocationCoordinate2DIsValid(location.coordinate)
            && location.coordinate.latitude.isFinite && location.coordinate.longitude.isFinite
            && location.horizontalAccuracy.isFinite && (0...25).contains(location.horizontalAccuracy)
            && location.speed.isFinite && location.speed <= 45
            && location.timestamp.timeIntervalSince1970.isFinite
            && (-2...10).contains(now.timeIntervalSince(location.timestamp))
    }
```

수평 정확도 25m 이하, 속도 45m/s 이하, 시각이 2초 미래부터 10초 과거 사이여야 쓴다. 25m 는 서버 매처가 휴대폰 점에 쓰는 기준과 같은 값이다(워크트리 `AGENTS.md` 의 Database 절).

## 설계 결정과 근거

| 결정 | 버린 대안 | 이유 | 근거 코드 |
| --- | --- | --- | --- |
| Pi 센서 값을 UDP 푸시로 받음 | 1초 HTTP 폴링 | 최신 값만 필요하고 잃은 값은 다음 값이 대신한다. 요청·응답 왕복이 없다 | [PiFeed.swift:4](../../../apps/ios/Sources/PiFeed.swift#L4), [sensor_stream.c:158](../../../devices/pi/src/sensor_stream.c#L158) |
| 센서별 최신 한 개만 보관 | 수신 큐 | 밀린 레이더 프레임을 뒤늦게 그리지 않는다 | [PiFeed.swift:46](../../../apps/ios/Sources/PiFeed.swift#L46) |
| `ObservableObject` + `@MainActor` 클래스 | `actor`, `@Observable` | 상태가 전부 UI 에 묶여 있어 메인 액터 하나로 직렬화한다. `actor` 타입과 `@Observable` 은 코드에 없다 | [PiRideTracker.swift:6](../../../apps/ios/Sources/PiRideTracker.swift#L6), [Telemetry.swift:139](../../../apps/ios/Sources/Telemetry.swift#L139) |
| 취소를 `generation` UUID 로 확인 | Task 취소만 사용 | 취소 뒤 늦게 끝난 요청이 새 상태를 덮어쓰지 못한다 | [PiRideTracker.swift:389](../../../apps/ios/Sources/PiRideTracker.swift#L389), [RearRadar.swift:62](../../../apps/ios/Sources/RearRadar.swift#L62) |
| 서버가 확인한 상태만 화면에 반영 | 낙관적 UI 후 동기화 | 화면과 DB 의 세션 상태가 어긋나지 않는다 | [PiRideTracker.swift:342](../../../apps/ios/Sources/PiRideTracker.swift#L342) |
| 주행 거리·경로는 휴대폰 GPS 만 사용 | Pi GPS 와 합침 | Pi 가 끊기거나 재시작해도 주행 기록이 영향받지 않는다 | [PiRideTracker.swift:177](../../../apps/ios/Sources/PiRideTracker.swift#L177) |
| 업로드 큐를 JSON 파일로 보관 | Core Data, 백그라운드 `URLSession` | 구조가 단순하다. 최대 20,000점이라 통째로 다시 써도 된다 | [PhoneGPSUpload.swift:83](../../../apps/ios/Sources/PhoneGPSUpload.swift#L83), [:147](../../../apps/ios/Sources/PhoneGPSUpload.swift#L147) |
| Pi API 토큰은 Keychain, 앱에 내장하지 않음 | 번들에 포함 | 토큰이 저장소와 빌드에 남지 않는다 | [PiConnection.swift:120](../../../apps/ios/Sources/PiConnection.swift#L120) |
| 위치 권한은 When In Use + `location` 백그라운드 모드 | Always 권한 | 주행 중에만 백그라운드 위치가 필요하다 | [PhoneMapLocation.swift:34](../../../apps/ios/Sources/PhoneMapLocation.swift#L34), [Info.plist:95](../../../apps/ios/Sources/Info.plist#L95) |
| 음성 명령 분류를 기기 안의 임베딩 모델로 | 서버 LLM 호출 | 네트워크 없이 동작하고 명령 문장이 밖으로 나가지 않는다 | [VoiceCommands.swift:33](../../../apps/ios/Sources/VoiceCommands.swift#L33), [EmbeddingBridge.mm:15](../../../apps/ios/Sources/EmbeddingBridge.mm#L15) |
| 부정 표현은 규칙으로 거름 | 모델에 맡김 | 주석에 임베딩 모델이 부정을 잘 다루지 못한다고 적혀 있다 | [VoiceCommands.swift:14](../../../apps/ios/Sources/VoiceCommands.swift#L14) |

"이유" 열은 코드 주석과 구조에서 읽은 것이다. 대안과 비교한 측정 자료는 저장소에 없다.

## 실패 시 동작

- **Pi 피드가 끊김**: Pi 위치는 3초 뒤 지도에서 사라진다([PiConnection.swift:36](../../../apps/ios/Sources/PiConnection.swift#L36)). 레이더는 2초 뒤 점이 회색이 되고 마지막 프레임이 남는다. Telemetry 는 어떤 데이터그램도 6초 동안 없으면 `Unavailable` 로 바꾼다([Telemetry.swift:196](../../../apps/ios/Sources/Telemetry.swift#L196)). 1초 폴링은 최대 1.5초(500ms × 3) 기다린 뒤 `PiFeedError.silent` 를 낸다([PiRideTracker.swift:72](../../../apps/ios/Sources/PiRideTracker.swift#L72)). 휴대폰 주행 기록은 계속된다.
- **Pi 재시작**: 세션 문자열이 달라져 보관 값이 비워지고 새 `seq` 부터 다시 받는다.
- **순서 뒤바뀜·중복 데이터그램**: `seq` 비교로 버린다. 구독자에게 전달되지 않는다([PiFeed.swift:130](../../../apps/ios/Sources/PiFeed.swift#L130)).
- **잘못된 데이터그램**: 봉투가 틀리면 전체를 버린다. 본문이 틀리면 그 센서만 `nil` 이 되고 다른 센서는 영향이 없다([Telemetry.swift:66](../../../apps/ios/Sources/Telemetry.swift#L66)).
- **리스너 실패**: `.failed` 상태에서 리스너를 취소하고 `nil` 로 둔다. 다음 `subscribe` 호출 때 다시 연다([PiFeed.swift:166](../../../apps/ios/Sources/PiFeed.swift#L166)).
- **세션 명령 실패(네트워크)**: 오류 문구를 띄우고 마지막 확인된 상태를 유지한다. 자동 재시도는 없다. 사용자가 다시 눌러야 한다. Start 는 같은 `request_id` 로 다시 간다.
- **세션 충돌(409)**: `current()` 로 서버 상태를 다시 읽어 적용한다.
- **401**: `Sign in with Google again` 문구를 띄운다([RideSession.swift:91](../../../apps/ios/Sources/RideSession.swift#L91)). 자동 재로그인은 없다.
- **GPS 업로드 실패**: 점은 큐와 파일에 남는다. 다음 점이 들어오거나 세션 상태가 확인될 때 다시 시도한다. 별도 재시도 타이머는 없다. 큐가 20,000점을 넘으면 가장 오래된 점부터 버린다([PhoneGPSUpload.swift:112](../../../apps/ios/Sources/PhoneGPSUpload.swift#L112)).
- **응답만 잃은 업로드**: 서버에는 들어갔지만 앱은 실패로 보고 같은 배치를 다시 보낸다. 서버는 중복 제거 없이 덧붙이므로([PhoneGPSUpload.swift:74](../../../apps/ios/Sources/PhoneGPSUpload.swift#L74)) 같은 점이 두 번 저장될 수 있다. History 화면은 같은 시각의 점을 하나로 합쳐 그린다([RideHistory.swift:192](../../../apps/ios/Sources/RideHistory.swift#L192)).
- **앱 재시작**: 저장된 경로를 읽어 `.paused` 또는 `.finished` 로 시작하고([PiRideTracker.swift:61](../../../apps/ios/Sources/PiRideTracker.swift#L61)), `activateMap()` 이 `GET /v1/session` 으로 서버 상태를 받아 덮어쓴다([PiRideTracker.swift:189](../../../apps/ios/Sources/PiRideTracker.swift#L189)). 서버가 `recording` 이면 기록을 이어 가되 새 구간으로 시작한다. 업로드 큐는 파일에서 복원된다([PhoneGPSUpload.swift:97](../../../apps/ios/Sources/PhoneGPSUpload.swift#L97)).
- **휴대폰 GPS 불량**: 정확도 25m 초과 또는 10초 넘은 점은 버리고 구간을 끊는다. 10초 넘는 공백 뒤의 점은 새 구간이 된다([RideMetrics.swift:60](../../../apps/ios/Sources/RideMetrics.swift#L60)). 45m/s 를 넘는 이동은 버린다.
- **위치 권한 거부**: Start 가 막히고 설정으로 가는 알림을 띄운다([RidingView.swift:293](../../../apps/ios/Sources/RidingView.swift#L293)).
- **History 응답 이상**: 페이지 사이에 `source` 나 `snapshot_at_ms` 가 바뀌거나 커서가 반복되면 오류로 처리한다. 250페이지를 넘으면 `tooLarge` 다([RideHistory.swift:131](../../../apps/ios/Sources/RideHistory.swift#L131)).
- **Pi HTTP 리다이렉트**: 따라가지 않는다([PiConnection.swift:160](../../../apps/ios/Sources/PiConnection.swift#L160)).

## 한계와 알려진 문제

- **후방 레이더 경고는 화면에만 나온다.** 소리·진동이 없고, 패널을 켜야 하며(기본값 꺼짐, [RidingView.swift:8](../../../apps/ios/Sources/RidingView.swift#L8)), Navigation 탭이 보이고 앱이 활성일 때만 동작한다([RidingView.swift:299](../../../apps/ios/Sources/RidingView.swift#L299)). 화면이 꺼지거나 다른 탭에 있으면 경고가 없다.
- **오프라인에서는 주행을 시작할 수 없다.** 세션 서비스가 있으면 Start 는 서버 응답이 와야 `.recording` 이 된다([PiRideTracker.swift:263](../../../apps/ios/Sources/PiRideTracker.swift#L263)). 세션 명령을 쌓아 두는 큐가 없다.
- **UDP 피드에 인증이 없다.** 송신자 IP 대역과 장치·라이더 짝만 본다. 100.64.0.0/10 은 Tailscale 전용이 아니라 통신사 CGNAT 도 쓰는 대역이므로, 이 검사만으로 송신자가 tailnet 안에 있다고 증명되지는 않는다. Pi 쪽 주석도 피드가 인증 없는 평문이며 Tailscale 에 기대고 있다고 적는다([sensor_stream.c:137](../../../devices/pi/src/sensor_stream.c#L137)).
- **Pi HTTP 는 평문이다.** Tailscale 대역과 사설 대역에 ATS 예외를 두었다([Info.plist:38](../../../apps/ios/Sources/Info.plist#L38)). 암호화는 Tailscale 에 맡긴다.
- **rider 2 는 피드를 받지 못한다.** pi2304 에 `ARGOS_PHONE_UDP` 가 설정되어 있지 않다(워크트리 `AGENTS.md` 의 Open items). 그 휴대폰에서는 레이더 패널, Telemetry, UWB 거리가 비어 있다.
- **업로드 재시도는 이벤트에 묶여 있다.** 주행이 끝난 뒤 남은 점은 앱이 다시 활성화되어 세션 상태를 확인할 때까지 올라가지 않는다. `URLSession.shared` 를 쓰므로 앱이 종료되면 전송도 멈춘다.
- **200점 배치와 서버 본문 한도.** 서버 한도는 200점, 65,536바이트다([app.py:48](../../../server/api/argos_api/app.py#L48), [:53](../../../server/api/argos_api/app.py#L53)). 200점 배치의 실제 크기는 재 보지 않았다. 413 은 영구 거절로 처리되어 그 배치가 버려진다.
- **백그라운드 동작은 실기기 주행으로 확인되지 않았다.** `UIBackgroundModes` 는 `location` 하나다. 백그라운드에서 `NWListener`, 업로드, 30초 안내 루프가 실제로 얼마나 유지되는지는 코드로 확인할 수 없다. `docs/VALIDATION.md` 의 기기 검증은 시뮬레이터 피드로 한 것이다.
- **배터리 사용량은 측정하지 않았다.** 설정은 `kCLLocationAccuracyBest`, 거리 필터 없음, 자동 일시정지 꺼짐, 기록 중 화면 꺼짐 방지다([PhoneMapLocation.swift:25](../../../apps/ios/Sources/PhoneMapLocation.swift#L25), [PiRideTracker.swift:382](../../../apps/ios/Sources/PiRideTracker.swift#L382)).
- **음성 명령은 주행 녹음으로 보정되지 않았다.** 임계값 0.05 는 타이핑한 34개 문장으로 정했다([VoiceCommands.swift:36](../../../apps/ios/Sources/VoiceCommands.swift#L36)). 모델(176MB)과 llama.cpp 는 저장소에 없고, 없으면 마이크 버튼이 숨는다. 한국어 온디바이스 인식이 설치되지 않은 기기에서는 음성이 Apple 서버로 간다([VoiceCommands.swift:162](../../../apps/ios/Sources/VoiceCommands.swift#L162)).
- **기본 Pi 주소와 Tailscale IP 가 코드에 박혀 있다.** 두 계정 이메일, tailnet 이름, Pi 두 대의 주소가 상수다([PiSelection.swift:8](../../../apps/ios/Sources/PiSelection.swift#L8), [:46](../../../apps/ios/Sources/PiSelection.swift#L46)). 라이더가 늘면 코드를 고쳐야 한다.
- **누적 합계와 최근 경로는 기기 안에만 있다.** 기기 간 동기화가 없고, 강제 종료 시 마지막 5초 이내의 경로 점을 잃을 수 있다.
- **`PiRideTracker` 가 크다.** 주행 상태, 위치 수신, 세션 동기화, Pi 폴링을 한 클래스(425줄)가 맡는다.
- **CI 가 없다.** 테스트는 Xcode 나 `xcodebuild` 로 직접 돌린다. 이번 분석에서 테스트를 실행하지는 않았다.

## 문서와 다른 점

- **커밋된 Mac API 에 `/v1/team` 이 없다.** 앱은 3초마다 `GET /v1/team` 을 Google ID 토큰으로 부른다([TeamView.swift:82](../../../apps/ios/Sources/TeamView.swift#L82), [:191](../../../apps/ios/Sources/TeamView.swift#L191)). 커밋 `83db76c` 의 `app.py` 에는 이 경로가 없어 공유 토큰 검사로 떨어지고 401 이 된다([app.py:223](../../../server/api/argos_api/app.py#L223)). 앱은 실패를 `nil` 로 처리하므로 Pi 쪽 팀 위치만 남는다. 이 경로는 메인 작업 폴더의 커밋되지 않은 변경에만 있다. 배포된 컨테이너에 무엇이 들어 있는지는 확인하지 않았다.
- **README 는 `/v1/state` 를 1초마다 폴링한다고 쓴다(README 86행).** 실제 Pi 에서는 UDP 피드를 읽는다. `v1/state` 는 DEBUG 시뮬레이터 경로에서만 부른다([PiRideTracker.swift:67](../../../apps/ios/Sources/PiRideTracker.swift#L67)). 워크트리의 `gps-api` 에도 `/v1/state` 가 없다([server.py:39](../../../devices/pi-gps-api/argos_gps/server.py#L39)).
- **README 는 `/v1/rear-radar` 를 초당 두 번 폴링한다고 쓴다(README 166행).** 실제 Pi 에서는 UDP 피드의 `radar` 데이터그램을 쓴다. HTTP 폴링은 시뮬레이터 경로다([RearRadar.swift:59](../../../apps/ios/Sources/RearRadar.swift#L59), [:75](../../../apps/ios/Sources/RearRadar.swift#L75)). 같은 README 의 "Hiding the panel ... stops polling" 도 같은 이유로 낡았다.
- **README "PostgreSQL sessions" 절은 "writes session boundaries, not phone points" 라고 쓴다(README 429행).** 같은 README 의 "iPhone GPS upload" 절과 코드는 주행 점을 올린다.
- **README 는 안내 음성이 백그라운드에서 나오지 않는다고 쓴다(README 228행).** 코드의 조건은 `recording` 과 설정 스위치뿐이고 포그라운드 검사는 없다([RideCommentary.swift:114](../../../apps/ios/Sources/RideCommentary.swift#L114)). 백그라운드에서 실제로 소리가 나는지는 확인하지 못했다.
- **README 의 링크 `../mac-server/postgres/ios-sessions-verification.md`(README 437행)** 는 워크트리 `AGENTS.md` 가 가리키는 `mac-server/records/postgres/ios-sessions-verification.md` 와 경로가 다르다.
- **워크트리 `AGENTS.md` 는 이력이 휴대폰을 우선하고 빈 곳을 Pi 로 채운다고 쓰고, 앱 README 는 출처를 한 경로에 섞지 않는다고 쓴다.** 앱은 페이지마다 `source` 문자열이 같은지만 검사한다([RideHistory.swift:140](../../../apps/ios/Sources/RideHistory.swift#L140)). 서버가 어느 쪽으로 동작하는지는 API 문서에서 확인해야 한다.

## 예상 질문과 답변

**Q1. 상태 관리는 무엇으로 하는가? `actor` 를 쓰는가?**
`ObservableObject` 와 `@Published` 를 쓰고, 모델 클래스는 모두 `@MainActor` 다([PiRideTracker.swift:6](../../../apps/ios/Sources/PiRideTracker.swift#L6), [RearRadar.swift:46](../../../apps/ios/Sources/RearRadar.swift#L46), [TeamView.swift:107](../../../apps/ios/Sources/TeamView.swift#L107)). `actor` 타입, `@Observable`, Combine 은 쓰지 않는다. 비동기 작업은 `async/await` 와 `Task` 로 하고, 네트워크 응답은 메인 액터로 돌아와 상태를 바꾼다. 메인 밖에서 도는 것은 임베딩 추론용 직렬 큐 하나뿐이다([VoiceCommands.swift:79](../../../apps/ios/Sources/VoiceCommands.swift#L79)).

**Q2. 왜 UDP 인가? 데이터를 잃지 않는가?**
잃을 수 있고, 그것을 전제로 설계했다. 화면에 필요한 것은 "지금 값"이어서 잃은 데이터그램은 다음 것이 대신한다([PiFeed.swift:5](../../../apps/ios/Sources/PiFeed.swift#L5)). 레이더는 500ms 마다 오므로 한 개를 잃으면 최대 그만큼 늦어진다. 기록이 필요한 데이터(GPS)는 이 경로가 아니라 Pi → NATS → PostgreSQL 과 휴대폰 → HTTPS 업로드로 간다. 손실률을 잰 자료는 없다.

**Q3. 피드가 끊긴 것을 어떻게 아는가?**
데이터그램이 도착한 휴대폰 시각을 저장해 두고 화면을 그릴 때마다 나이를 다시 계산한다. 기준은 Pi 위치 3초, 레이더 2초, UWB 8초, LoRa 15초이고([Telemetry.swift:11](../../../apps/ios/Sources/Telemetry.swift#L11)), 어떤 데이터그램도 6초 동안 없으면 Pi 자체를 `Unavailable` 로 본다([Telemetry.swift:196](../../../apps/ios/Sources/Telemetry.swift#L196)). 나이를 계산할 때 Pi 시계와 휴대폰 시계를 서로 빼지 않는다([PiFeed.swift:71](../../../apps/ios/Sources/PiFeed.swift#L71)).

**Q4. 후방 레이더 경고는 얼마나 빨리 뜨는가? 소리는 나는가?**
소리와 진동은 없다. 화면 패널의 색으로만 알린다. 경로는 Pi 의 500ms 주기 전송 → Tailscale UDP → 메인 액터에서 디코딩 → `@Published` 변경 → 패널 재렌더다. 코드상 가장 큰 고정 지연은 Pi 의 전송 주기 500ms 다([sensor_stream.c:423](../../../devices/pi/src/sensor_stream.c#L423)). 종단 지연을 잰 값은 없다. 패널이 켜져 있고 Navigation 이 보일 때만 동작한다는 점이 이 기능의 가장 큰 제약이다.

**Q5. 누가 가짜 레이더 데이터그램을 보내면?**
앱은 송신자 IP 가 100.64.0.0/10 또는 Tailscale IPv6 대역인지와, `device` 와 `rider_id` 의 짝만 본다([PiFeed.swift:102](../../../apps/ios/Sources/PiFeed.swift#L102), [:25](../../../apps/ios/Sources/PiFeed.swift#L25)). 데이터그램에 서명이나 토큰은 없다. 따라서 그 대역에서 휴대폰의 8770 포트에 닿을 수 있는 송신자는 값을 넣을 수 있다. 방어는 Tailscale 의 접근 제어에 의존한다. 이것은 알고 있는 약점이다.

**Q6. Start 요청은 갔는데 응답을 못 받으면 주행이 두 개 생기지 않는가?**
Start 는 보내기 전에 `request_id` 를 UserDefaults 에 저장한다([PiRideTracker.swift:325](../../../apps/ios/Sources/PiRideTracker.swift#L325)). 실패하면 키가 남고, 다음 Start 가 앱 재시작 뒤에도 같은 키를 쓴다. 서버 확인이 오면 키를 지운다([PiRideTracker.swift:345](../../../apps/ios/Sources/PiRideTracker.swift#L345)). 이 동작은 `testLostStartReplyKeepsRetryIDAcrossRelaunchAndAccountIsolation` 로 검사한다([RideSessionTests.swift:75](../../../apps/ios/Tests/RideSessionTests.swift#L75)). 같은 키를 서버가 한 세션으로 처리하는 부분은 API 쪽 책임이다.

**Q7. 주행 중 네트워크가 끊기면 무엇을 잃는가?**
휴대폰의 거리·시간·경로 계산은 로컬이라 계속된다. 서버로 갈 점은 큐에 쌓이고 파일로 저장된다. 큐는 20,000점까지이며([PhoneGPSUpload.swift:83](../../../apps/ios/Sources/PhoneGPSUpload.swift#L83)) 넘으면 오래된 점부터 버린다. 끊긴 동안 Pause/Finish 는 실패하고 화면은 기록 중 상태로 남는다. 네트워크가 돌아오면 다음 위치 점이 들어올 때 큐가 비워지기 시작한다.

**Q8. 같은 점이 서버에 두 번 들어갈 수 있는가?**
있다. 서버가 저장한 뒤 응답이 유실되면 앱은 같은 배치를 다시 보낸다. 서버는 중복 제거 없이 덧붙인다는 전제가 코드 주석에 있다([PhoneGPSUpload.swift:74](../../../apps/ios/Sources/PhoneGPSUpload.swift#L74)). 앱은 응답을 확인한 뒤에만 큐에서 빼는 쪽(적어도 한 번 전달)을 택했다. History 화면은 시각이 같은 점을 하나로 합쳐 그리므로 그림에는 드러나지 않는다([RideHistory.swift:192](../../../apps/ios/Sources/RideHistory.swift#L192)).

**Q9. 앱이 주행 중에 죽으면?**
경로는 최대 5초 전까지 파일에 남아 있다([PiRideTracker.swift:166](../../../apps/ios/Sources/PiRideTracker.swift#L166)). 다시 열면 로컬 경로를 읽어 일단 `.paused` 로 두고, 서버에서 세션 상태를 받아 적용한다. 서버가 `recording` 이면 새 구간으로 기록을 잇는다. 죽어 있던 동안의 이동은 기록되지 않고, 경로는 그 사이를 선으로 잇지 않는다. 업로드 큐는 파일에서 복원된다.

**Q10. 백그라운드에서 무엇이 계속되는가?**
기록 중일 때만 `allowsBackgroundLocationUpdates` 가 켜진다([PiRideTracker.swift:117](../../../apps/ios/Sources/PiRideTracker.swift#L117), [PhoneMapLocation.swift:38](../../../apps/ios/Sources/PhoneMapLocation.swift#L38)). 백그라운드로 가면 Pi 위치 폴링, 팀 공유, 레이더 패널, 음성 인식을 멈춘다([MainTabView.swift:91](../../../apps/ios/Sources/MainTabView.swift#L91), [PiRideTracker.swift:208](../../../apps/ios/Sources/PiRideTracker.swift#L208)). 위치 콜백이 오는 동안에는 같은 코드가 점을 큐에 넣고 업로드를 시도한다. 실제 주행에서 이 동작을 확인한 기록은 없다.

**Q11. Google 토큰은 어디에 저장하는가?**
앱 코드는 Google 토큰을 직접 저장하지 않는다. `GIDSignIn` SDK 가 보관하고, 앱은 요청마다 `refreshTokensIfNeeded()` 로 ID 토큰을 받아 Bearer 로 보낸다([RideSession.swift:65](../../../apps/ios/Sources/RideSession.swift#L65)). 앱이 직접 Keychain 에 넣는 것은 Pi API 토큰이며, `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` 로 저장한다([PiConnection.swift:153](../../../apps/ios/Sources/PiConnection.swift#L153)). UserDefaults 에는 Start 재시도 키와 Pi 주소, 누적 합계만 있다. SDK 내부의 저장 방식은 이 저장소 코드로 확인할 수 없다.

**Q12. 팀원 위치는 어디서 오는가?**
세 곳에서 온다. 자기 Pi 의 `GET /v1/team`(1초마다, 3초 이내 위치), Mac API 의 `GET /v1/team`(3초마다, 15초 이내 위치), 그리고 UDP 피드의 UWB 거리(8초 이내)다([TeamView.swift:39](../../../apps/ios/Sources/TeamView.swift#L39), [:13](../../../apps/ios/Sources/TeamView.swift#L13)). Pi 값이 우선이고 Mac 값은 Pi 에 위치가 없을 때만 채운다([TeamView.swift:156](../../../apps/ios/Sources/TeamView.swift#L156)). UWB 는 거리만 주므로, 양쪽 GPS 가 5m 이상 떨어져 있을 때 GPS 방위 위에 UWB 거리를 얹어 대략적인 위치를 만든다([TeamMapPosition.swift:73](../../../apps/ios/Sources/TeamMapPosition.swift#L73)). 워크트리 코드에는 Mac 쪽 경로가 없다("문서와 다른 점" 참고).

**Q13. 음성 기능은 기기 안에서 도는가, 서버에서 도는가?**
음성 명령은 두 단계다. 음성 → 글자는 Apple `SFSpeechRecognizer`(ko-KR)가 하고, 기기가 온디바이스 인식을 지원하면 그것만 쓴다([VoiceCommands.swift:163](../../../apps/ios/Sources/VoiceCommands.swift#L163)). 글자 → 명령은 llama.cpp 로 돌리는 EmbeddingGemma 가 768차원 벡터를 만들어 예문과 내적을 비교한다([VoiceCommands.swift:67](../../../apps/ios/Sources/VoiceCommands.swift#L67)). 깨우는 말 "아르고스"가 없으면 무시하고, 1·2위 점수 차가 0.05 미만이면 아무것도 하지 않는다. 상대 라이더 안내는 반대로 문장을 Mac API 가 만들고 기기는 `AVSpeechSynthesizer` 로 읽기만 한다([RideCommentary.swift:79](../../../apps/ios/Sources/RideCommentary.swift#L79)).

**Q14. 하드웨어 없이 어떻게 테스트하는가? 가장 약한 부분은?**
DEBUG 빌드에서 `--pi-simulator` 인자나 `ARGOS_SIMULATOR_URL` 이 있으면 Python 시뮬레이터(`tools/argos-sim`)를 Pi 로 쓴다([PiSimulation.swift:11](../../../apps/ios/Sources/PiSimulation.swift#L11)). 이때 위치는 `sim/phone` 에서 받고, 설정과 경로는 별도 저장소에 둔다. 서버 세션과 GPS 업로드는 만들지 않는다([MainTabView.swift:23](../../../apps/ios/Sources/MainTabView.swift#L23)). 단위 테스트 105개는 디코딩, 신선도, 주행 계산, 세션 재시도, 업로드 큐를 주입한 시계와 가짜 전송으로 검사한다. 가장 약한 부분은 실제 주행 검증이다. 실기기 백그라운드 동작, 배터리, 실제 Pi 피드의 지연은 측정된 값이 없다.

## 30초 답변

iPhone 앱은 SwiftUI 와 MapKit 으로 만든 주행 컨트롤러이자 표시 장치다. 주행의 시작과 끝은 Mac API 가 확인한 뒤에만 화면에 반영하고, 휴대폰 GPS 를 정확도 25m 기준으로 걸러 거리와 경로를 계산한 다음 같은 점을 200개 단위로 서버에 올린다. 올리지 못한 점은 파일에 남겨 두었다가 다시 보낸다. Pi 의 센서 값은 Tailscale 위의 UDP 8770 으로 받아 센서별 최신 값만 보관하고, 도착 후 흐른 시간으로 신선도를 판정해 지도·후방 레이더 패널·Telemetry 에 보여 준다. 알고 있는 한계는 레이더 경고가 화면 전용이라는 점, 오프라인에서 주행을 시작할 수 없다는 점, 그리고 실제 주행에서 백그라운드와 지연을 측정한 자료가 없다는 점이다.
