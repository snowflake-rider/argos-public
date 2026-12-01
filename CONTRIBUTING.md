# Argos 기여 안내

**한국어** · [English](CONTRIBUTING.en.md)

## 코드를 둘 곳

최상위 폴더마다 맡은 일이 하나다. 새 코드는 실행되는 곳에 맞는 묶음에 둔다.

| 폴더 | 담는 것 | 규칙 |
| --- | --- | --- |
| `devices/` | 하드웨어에서 도는 코드: Pi, ESP32·STM32 보드, Jetson | 기기 역할마다 폴더 하나 |
| `apps/` | 라이더가 보는 화면: iPhone 앱, 웹 앱, Pi 대시보드 | 클라이언트마다 폴더 하나 |
| `server/` | Mac에서 도는 서비스 | 서비스마다 폴더 하나, 각자 시작·중지·상태 명령을 둔다 |
| `tools/` | 하드웨어 없이 점검하고 시험하는 도구 | 시스템이 도는 데 필요하지 않다 |
| `docs/` | 여러 구성요소에 걸친 문서: `hardware/`, `records/`, `presentation/` | 구성요소 문서는 그 구성요소 안에 둔다 |
| `experiments/` | 실행 중인 시스템에 속하지 않는 작업 | `server/qwen-tts`만 여기서 읽는다(기준 음성) |

묶음 안에서는:

1. **폴더마다 README 두 개.** `README.md`는 한국어이고 기본이다. `README.en.md`는 영어
   사본이다. 둘 다 제목 아래에 언어 전환 줄을 둔다. 다른 문서도 같은 방식(`X.md`와
   `X.en.md`)을 따른다.
2. **구성요소 사이의 경로.** 다른 구성요소에 닿는 코드는 자기 파일 위치나 저장소 루트에서
   경로를 계산한다. 작업 디렉터리에 기대지 않는다.
3. **저장소 경로는 기기 경로가 아니다.** Pi의 `~/argos-pi`와 `~/gps-api`, systemd 유닛의
   `%h/...`, Mac의 `~/.config/argos/`는 설치 위치다. 여기서 폴더를 옮겨도 바뀌지 않는다.
4. **기록은 역사다.** `docs/records/` 아래 파일은 그날 한 일을 적은 것이다. 고치지 말고
   날짜를 붙인 새 기록을 더한다.
5. **비밀은 Git에 두지 않는다.** 자격 증명은 `~/.config/argos/`나 무시되는 `*.env`
   파일에 둔다.

## 테스트

저장소 루트에서 돌린다:

| 명령 | 돌리는 것 |
| --- | --- |
| `make test` | `make ios`를 뺀 아래 전부 |
| `make test-pi` | C 컴파일러만 있으면 되는 Pi C 테스트와 Pi 배포 허용 목록 |
| `make test-python` | Python 서비스, Pi 폰 API, Jetson 코덱, 도구 |
| `make test-web` | 웹 앱 테스트, 린트, 프로덕션 빌드 |
| `make test-osrm` | OSRM 픽스처 생성기 테스트 |
| `make check-links` | Markdown 파일의 모든 상대 링크와 제목 앵커 |
| `make ios` | 시뮬레이터용 iPhone 앱 빌드(Xcode가 있는 macOS) |

GitHub Actions가 `main` 푸시와 풀 리퀘스트마다 같은 대상을 돌린다.

다음은 하드웨어나 비공개 설정이 필요해서 `make test`에 들어 있지 않다:

| 부분 | 확인 방법 |
| --- | --- |
| Pi 전체 테스트(GPSD, NATS, GLib) | Pi에서 `make -C devices/pi test-sensors` |
| STM32 펌웨어 | `arm-none-eabi-gcc`로 `devices/stm32-display`에서 `make` |
| ESP32 펌웨어 | PlatformIO, `devices/esp32-radar` 참고 |
| Pi 대시보드 | Qt 6과 CMake, `apps/pi-dashboard` 참고 |
| 주행 음성 요약 | Apple silicon의 MLX, `server/qwen-tts` 참고 |
| 경로 엔진 | 한국 지도 데이터, `server/osrm` 참고 |
| Mac 파이프라인 전체 | `tools/sim-stack/simctl start`, 운영 데이터베이스 설정이 필요하다 |

## 커밋과 풀 리퀘스트

- `main`에서 브랜치를 만들고 풀 리퀘스트를 연다. 병합 전에 CI가 통과해야 한다.
- 커밋 제목은 `영역: 바꾼 것` 형식으로 쓴다. 예: `server/api: reject empty ride uploads`.
  이유는 본문에 쓴다.
- 변경 하나는 한 가지에 집중한다. 운영 시스템의 작업 규칙은 [AGENTS.md](AGENTS.md)에 있다.

## 라이선스

Argos는 [Apache License 2.0](LICENSE)을 따른다. 기여도 같은 라이선스로 받는다. 함께 넣은
외부 코드는 자기 라이선스를 유지한다: `devices/pi/src/third_party/`,
`devices/jetson-vision/vendor/`, `server/reverse-geocoding/firmware/nanopb/`.
