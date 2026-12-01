# pi2304 UWB 발행 비활성화 — 2026-10-11

**한국어** · [English](README.en.md)

약 19:46:16 KST에 적용했다. pi2304만 바뀌었다. 커밋 `92e2e4e`는 argos-pi main에 push되었다. OSRM 문서 커밋 `28e842e`는 독립 argos-osrm 저장소에만 로컬로 있다(원격이 설정되어 있지 않다).

UWB 판독값은 진단을 위해 로컬 RAM 상태를 계속 갱신하지만, 런타임에는 UWB 발행 subject나 큐 종류가 없다. GPS raw/live와 matched 이벤트 발행은 계속 켜져 있다. 새 Pi SQLite 기록은 계속 꺼져 있고, 기존 기록은 보존했다.

OSRM 계산은 Mac에서 한다. Docker argos-osrm-osrm-1이 실행 중이며 healthy이고, osrm-routed가 Mac localhost:15000에서 대한민국 MLD 그래프를 제공한다. pi2304에는 osrm-routed 프로세스가 없다. 그 C 워커는 HTTP 클라이언트로, 요청을 준비하고 응답을 검증하며 matched 이벤트를 발행한다. 기존 SSH 터널이 Pi localhost:15000을 Mac localhost:15000으로 전달한다. 이 변경에서 경로 탐색 엔진을 옮기지 않았다.

## 검증

- 경고를 오류로 처리한 상태로 네이티브 C 단위 테스트와 빌드가 통과한다.
- 일회용 브로커에 대한 격리 통합: GPS 메시지 8개, UWB 메시지 0개, matched/rejected 이벤트 6개. 주입한 UWB 거리 10개가 모두 로컬에 반영되었다. 가짜 GPSD와 PTY만 썼고, 테스트 데이터는 sim.direct.*에서 synthetic 레이블이 붙었다. 테스트는 실제 Mac OSRM을 썼다. 이것은 새로 수락된 실제 현장 경로의 증거가 아니다.
- 처음 테스트는 컴파일이 아직 끝나지 않은 상태에서 이전 바이너리를 실행해 UWB 발행 10건을 보였다. 그 대조 결과는 따로 저장했다. 위의 최종 테스트는 컴파일이 끝난 뒤에 실행했다.
- 19:46:31과 19:47:00 KST에, 이 새 소스 세션은 운영 Mac 데이터베이스에서 GPS 지점 15개에서 44개로 늘었으며, 소스 시퀀스 번호는 연속이었고 UWB 이벤트는 0이었다. 라이더 2의 전체 UWB 이력은 1,548개 레코드로 그대로였고, 최신 타임스탬프는 19:46:15 KST였다.
- 실제 GPS는 현재 no_fix를 보고하므로, 이 새 GPS 레코드에는 좌표가 없고 이 세션에 새로운 실제 matched 경로도 없다. 운영 환경에 좌표를 지어내거나 합성 데이터를 주입하지 않았다.
- 활성화 뒤 런타임은 uwb_forwarding=disabled, 사용 가능한 UWB 로컬 상태, 사용 가능한 발행, 버려지거나 대기 중인 메시지 0개를 보고한다.
- 일회용 브로커와 전용 테스트 터널을 제거했다. 이전 바이너리, 서비스, 소스는 이 Dropbox 디렉터리에 백업되어 있다. 관련 없는 test_forwarder.c 변경은 커밋되지 않은 채 손대지 않고 남아 있다.

native-build-tests.log, native-pipeline-tests.log, after-status.json, mac-db-first.json, mac-db-final.json, all-uwb-first.json, all-uwb-final.json, osrm-and-runtime-evidence.txt를 본다.
