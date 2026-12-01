# 첫 버전 검증

**한국어** · [English](validation-20261012.en.md)

2026-10-12에 Mac에서 Python 3.14.8과 고정된 `nats-py==2.16.0` 클라이언트로
검증했다. 선택 사항인 실제 NATS 통합 테스트 네 개를 모두 포함해 **28개 테스트가 통과했다**.

```sh
ARGOS_SIM_TEST_NATS_URL=nats://127.0.0.1:32773 \
  make test PYTHON=.venv/bin/python
```

브로커는 새로 만든 `nats:2.12-alpine` Docker 컨테이너였고, 임시 루프백 포트에
바인딩되었으며 JetStream 저장소는 그 컨테이너 안에만 있었다. 테스트는 고유한
`sim.test_...` subject와 `SIM_...` 스트림 이름을 썼다. 검증 뒤 테스트 스트림을
삭제했고, 일회용 컨테이너를 멈추고 제거했다. 위의 주소는 끝난 그 실행의 증거이지,
실행 중인 서비스가 아니다.

- 다섯 센서 종류 모두 실제 NATS 구독으로 도착했고, JSON 페이로드와 합성 헤더가
  그대로였다. Core 발행은 flush를 보고했으며, 영속성을 주장하지는 않았다.
- JetStream은 센서 판독값 다섯 개에 대해 스트림 확인 응답을 돌려주었고, 기대한
  페이로드를 저장했으며, 재생을 같은 다섯 메시지로 중복 제거했다. 스트림이 없으면
  JSON 오류와 함께 종료 코드 3이 났고 성공한 ack는 없었다.
- 5분 궤적에 걸쳐 GPS 움직임과 UWB 거리가 서로 맞았다. 재생은 고정된 seed, epoch,
  run ID, 옵션에 대해 결정적이며 읽기와 무관하다. 각 센서는 자기 주기와 단조
  증가하는 시퀀스를 유지했다.
- 시뮬레이션한 후방 레이더 프레임이 실제 Pi 프로토콜 파서를 통과했다.
  SAFE/CAUTION/WARNING/DANGER 판정과 TTC가 Pi 구현과 일치했다. 비어 있거나
  오래된 판독값, GPS/UWB/LoRa/비전 손실, 주기 복구를 점검했다. 테스트는 Pi의 C
  파서(`argos-pi/src/radar_protocol.c`)를 `cc`로 임시 라이브러리에 빌드하고
  `radar_parse`와 `radar_target_level`을 직접 호출한다. C 컴파일러가 없으면 건너뛴다.
- HTTP 테스트는 iOS 텔레메트리 페이로드 필드와 신선도, 인증, 잘못된 요청,
  시나리오 제어, 오프라인 503, 만료와 순서가 뒤바뀐 비활성화 요청을 포함한 공유
  임대(lease)를 다루었다.
- CLI 하위 프로세스 테스트는 기본 전체 센서 출력, 필터된 NDJSON, 구조화된 오류,
  자격 증명 가리기, 실시간 페이싱, SIGTERM, 닫힌 출력 파이프, 포그라운드 서버 제어,
  리스닝 포트 해제를 다루었다.
- 설치된 `~/.local/bin/argos-sensor-sim`을 `--version`, `sensors`, 레이더
  DANGER 스냅샷, 고정 시각 GPS/UWB 스트림으로 확인했다. 설치 프로그램을 다시
  실행해도 기존의 일치하는 심볼릭 링크가 유지되었다.

시뮬레이터 앱과 iOS UI는 이 CLI 단계에서 빌드하거나 실행해 보지 않았다. 과거의
GPS protobuf 배치, OSRM, 무선 전달, 영상, iPhone CoreLocation 주입은 이 버전의
검증 범위 밖이다.
