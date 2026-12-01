# iOS LoRa 텔레메트리 API — 2026-10-11 KST

**한국어** · [English](README.en.md)

사용자가 C 전용 규칙의 예외로, 기존 iPhone API에 작은 Python 어댑터를 추가하는
것을 승인했다. 모든 센서 수집과 상태 점검은 기존 네이티브 프로그램에 남는다. API는
인증된 `GET /v1/lora`에서
`~/argos-pi/cli/build/argosctl sensors latest lora --json`을 1초 시간 제한과
출력 검증을 두고 전달한다.

두 Pi의 기존 설치 패키지에 `gps-api/argos_gps/server.py`와 새 `lora.py`만
적용했다. `apply.py`는 원래 서버 체크섬을 확인하고, 그것을 저장하고, 그 파일들을
원자적으로 교체하고, `argos-gps-api.service`만 재시작한 뒤, 새 인증 응답과 기존
GPS/레이더 엔드포인트를 확인했다. 검증에 실패하면 롤백하는 단계가 들어 있다. 이것은
일회성 마이그레이션이다. 기준선 가드는 바뀐 소스에 대해 다시 실행하는 것을 일부러
거부한다.

- 두 Pi: LoRa HTTP 200, 인증되지 않음 HTTP 401, GPS HTTP 200, 레이더 HTTP 200.
- 두 Pi 스냅샷: 최근 상대 데이터와 전달 확인 응답, GPS fix 없음.
- GPSD, 기록기/스트리머, LoRa, 레이더 PID는 각 Pi에서 바뀌지 않았다.
- API 호스트 스위트: 배포된 매처와 정확히 같은 소스
  (`cd5347188dba348c51d11ac652e1fe28dec935afb64f2b9879a32ae52d15efe3`)를 둔
  임시 미러로 테스트 41개가 모두 통과했다. 작업 공간의 예전 `osrm-benchmark`
  경로는 없다. 일치하는 보관 모듈은 임시 검증 구성에만 공급했다.
- iOS: 센서/레이아웃 단위 점검 28개와 실제 HTTP 시뮬레이터 점검 2개가 통과했고,
  로컬 시뮬레이터 테스트 11개도 모두 통과했다. Debug/Release 시뮬레이터 빌드와
  서명된 기기 빌드가 성공했다. 연결된 iPhone 15 Pro Max가 앱을 받아 Telemetry를
  실행했다. UI 스위트는 두 번의 시도 모두 iOS 자동화 모드를 초기화하지 못했다.
  이것은 실물 UI 통과가 아니다.

정제된 응답, 소스 체크섬, 센서 PID, 원격 백업 디렉터리는 `pi0805.json`과
`pi2304.json`을 본다. 자격 증명은 들어 있지 않다.
각 Pi에서 원래 서버는 다음에 저장되어 있다:

`~/.local/state/argos-gps/ios-telemetry-lora-20261011-223138/server.py`

롤백하려면 그 파일을
`~/.local/share/argos-gps/app/gps-api/argos_gps/server.py`로 복원하고, 새로
추가된 `lora.py`만 제거한 뒤 `argos-gps-api.service`를 재시작한다. 그러면 앱은
LoRa를 사용할 수 없음으로 표시하고, 다른 센서 경로는 그대로 남는다.
