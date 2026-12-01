# Argos Pi 대시보드

**한국어** · [English](README.en.md)

Raspberry Pi 5용 Qt Quick/QML + C++ 주행 대시보드다. 네이티브 MapLibre 이동 지도, 읽기 전용 GPS 텔레메트리, 유실되지 않는 로컬 트랙, GPX 경로, 필요할 때만 여는 GStreamer 카메라 화면을 갖췄다. 기존 센서 수집, 녹화, 스트림 중계 서비스는 독립적으로 그대로 돈다.

![지도와 텔레메트리](docs/map.png)

지도가 기본 화면이며, 기본값은 **OpenFreeMap을 통한 실제 OpenStreetMap 도로**이고 API 키가 필요 없다. 드래그해 둘러보고, Recenter를 누르면 다시 따라간다. Start/Pause/Resume/Stop은 별도의 로컬 기록 워커를 제어하며, 이 워커는 Camera 화면에서도 계속 돈다. 실시간 측위를 받으려면 읽기 전용 GPS 소켓을 설정한다. `--demo`만 주면 완전히 오프라인으로 돌며 가상의 CC0 도로와 결정적 재생을 쓴다(위 그림). `--map online`을 더하면 시뮬레이션 GPS로 실제 지도를 미리 본다. Camera는 `--demo`일 때 원시 합성 테스트 소스를, 아니면 `ARGOS_VIDEO_URI`를 쓴다. Camera를 닫으면 미리보기 파이프라인 전체를 멈추고 해제한다. 자동 시작 서비스로는 아무것도 설치하지 않는다.

**빌드, GPS/지도 설정, 기록/내보내기 명령, 아키텍처, 오프라인 작업 흐름, 대상 기기 체크리스트:** [이동 지도와 트랙](docs/TRACKING.md). [의존성 버전/라이선스](docs/DEPENDENCIES.md). [마일스톤 검증](docs/TRACKING_VALIDATION.md).

## Pi에서 빌드

이전 영상 프로토타입은 Debian 13 arm64, Qt 6.8, GStreamer 1.26에서 시험했다. 정확한 버전은 [docs/dependency-versions.txt](docs/dependency-versions.txt)에 남아 있다. 이번 마일스톤의 클라우드 점검과 남은 Pi 점검은 따로 기록했다.

```sh
./scripts/setup.sh --tests
./scripts/build-maplibre.sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$PWD/.deps/maplibre"
cmake --build build -j2
./scripts/run.sh --demo
```

시뮬레이션 GPS와 영상으로 실제 도로 지도를 보려면(인터넷 필요):

```sh
./scripts/run.sh --demo --map online
# Live GPS instead, using ARGOS_GPS_SOCKET or --gps-socket:
./scripts/run.sh
```

온라인 지도는 벡터 타일, 도로/장소 라벨, 폰트, 아이콘을 `tiles.openfreemap.org`에서 불러온다. GPS 재생에는 계속 **REPLAY** 표시가 붙는다. 시뮬레이션 트랙은 도로 경로 탐색 결과가 아니다. 지도 하단에는 클릭할 수 있는 OpenFreeMap, OpenMapTiles, OpenStreetMap 저작자 표시가 있다. 지도 데이터를 쓸 수 없으면 Retry로 다시 불러오며, 그동안 GPS 기록은 계속된다.

설정 스크립트는 sudo로 OS 패키지를 설치한다. 루프백 RTSP 픽스처가 필요 없으면 `--tests`를 뺀다. 활성 Wayland 세션을 소유한 사용자로 실행한다. `run.sh`는 기본으로 `/run/user/$(id -u)`와 `wayland-0`을 쓰고, Qt의 Wayland 플랫폼을 명시적으로 고른다. 데스크톱을 멈추는 일은 없다. EGLFS/직접 디스플레이 배포는 이 프로토타입에서 검증하지 않았다.

## 영상

```sh
# Standalone synthetic preview; no encoding or decoding cost
./scripts/run.sh --demo --camera

# Real stream, without putting its URI in command arguments
cp .env.example .env
# Edit .env locally, then export its assignment:
set -a
. ./.env
set +a
./scripts/run.sh
```

Camera로 연결하고, Back으로 미리보기를 해제하고, 실패한 스트림은 Camera로 다시 시도한다. 스트림이 끊기면 오류를 알리고 파이프라인을 정리한다. 미리보기가 실패해도 외부 중계에는 영향이 없다. 설치된 플러그인이 지원하면 `rtsps://`도 받는다.

처음에는 Jetson에 별도의 **640×360, 15 fps** 미리보기를 요청한다. 대시보드는 트랜스코딩하지 않고, 디코딩 전에 인코딩된 스트림의 크기를 바꾸지 않으며, Jetson을 설정하지도 않는다. H.264/H.265 디코더 선택은 설치된 GStreamer 기능을 따르며 팩토리 이름으로 로그에 남긴다. Pi 5에는 하드웨어 HEVC 디코더가 있지만 H.264 하드웨어 디코딩은 없다. 실제 HEVC 가속 여부는 설치된 드라이버/플러그인 경로에 달려 있어 측정해 봐야 한다. GPU로 그린 영상 화면이 하드웨어 디코딩의 증거는 아니다. Pi V4L2 HEVC 디코더가 프레임 4개를 내기 전에 실패하면, 이 프로토타입은 사용 가능한 libav 소프트웨어 디코더로 한 번 다시 시도하고 프로세스가 끝날 때까지 그 선택을 유지한다. 이 대체는 로그에 명시적으로 남기며, 시스템 전체의 플러그인 순위는 바꾸지 않는다.

RTSP는 TCP, 150 ms 지터 버퍼 목표, 3초 TCP 타임아웃, 8초 무프레임 타임아웃을 쓴다. 디코딩 뒤 큐는 최대 두 프레임만 담고, 부하가 걸리면 오래된 프레임을 버린다. 미리보기는 선택해야 켜지며, 닫으면 디코더, 파이프라인, 관련 GL 자원을 해제한다.

애플리케이션 로그에는 안전한 상태 문구, 오류 도메인/코드, 디코더 팩토리 이름이 들어간다. 원본 GStreamer 오류 문자열과 디버그 로그는 URL을 드러낼 수 있어 꺼 두었다. `.env`, 녹화 파일, 자격 증명이 담긴 로그는 커밋하지 않는다.

## 검증과 측정

```sh
python3 tests/integration.py
python3 scripts/benchmark.py
# A separate real-stream benchmark, once a Jetson URI exists:
python3 scripts/benchmark.py --real-video
```

벤치마크는 5분 기준선과, 정지 지도, 이동 재생, 길이를 제한한 긴 트랙 표시, 기록, 영상을 각각 10분씩, 그리고 기록 중 Camera/Back 10회 반복을 다룬다. CSV 샘플, 초 단위 애플리케이션 JSONL, 로그, 요약을 타임스탬프가 붙은 `results/` 디렉터리에 쓴다. 모든 단계에 시작 과정이 포함되며, 워밍업 구간을 몰래 빼지 않는다. 대표성 있는 렌더링 측정을 하려면 Wayland 창이 보이는 상태로 둔다.

- 프로세스 CPU: **100% = CPU 코어 하나**(이 4코어 Pi에서 최대 약 400%). 시스템 CPU: **100% = 전체 코어**. 시스템 측정값에는 관련 없는 서비스도 포함된다.
- RSS는 프로세스에 매핑된 상주 페이지를 포함하며, GPU/컴포지터 할당 전체를 반영하지는 않는다. 온도는 Pi thermal-zone 측정값이다.
- `render_cpu_p95_ms`는 Qt의 렌더링 전/후 시그널 사이의 CPU 시간을 잰다. GPU 완료 시점이나 입력에서 표시까지의 전체 지연은 아니다.
- `present_interval_p95_ms`에는 이벤트 기반 UI의 의도된 유휴 간격이 포함되므로, 놓친 프레임 수가 아니다. GPS 데모 수신은 1 Hz, UI 스냅샷은 최대 2 Hz, 합성 영상은 15 fps로 돈다. 위치가 바뀌지 않으면 지도를 갱신하지 않는다.
- `video_rendered`와 `video_dropped`는 현재 미리보기 세션에서 GStreamer 싱크가 누적한 카운터다. leaky 큐가 싱크 앞단에서 프레임을 더 버릴 수 있으므로, 싱크에서 버린 수가 스트림 전체 손실은 아니다.
- `event_loop_max_delay_ms`는 20 ms GUI 타이머의 지연을 재며, 물리적 터치스크린 지연이 아니다.

통합 테스트는 H.264, H.265, 연결 끊김/복구 테스트에 로컬 루프백 RTSP 서버(포트 18554)를 쓴다. 이 픽스처는 같은 Pi에서 인코딩하므로 **기능 테스트이지, 대표성 있는 성능 벤치마크가 아니다**. 수명 주기 점검은 원시 합성 영상과 루프백 H.264 각각으로 미리보기를 50번씩 열고 닫으며, RSS/CPU/스레드를 샘플링하고, 정리가 제대로 되는지 확인하고, 할당자 워밍업 뒤 유휴 RSS가 늦게 16 MiB 넘게 늘면 표시한다. H.264 점검은 파이프라인과 GL 자원뿐 아니라 디코더 정리도 시험한다.

측정 결과와 아직 남은 하드웨어 점검은 [docs/VALIDATION.md](docs/VALIDATION.md)를 본다.

## 구현 범위

- GPS 수신과 유실되지 않는 로컬 기록은 전용 워커에서 돌고, GPX 파일 작업은 따로 돈다. 기존 엣지 서비스는 다시 설정하거나 점유하지 않는다.
- 네이티브 MapLibre Qt 렌더링은 표시 기하 정보의 양을 제한하고 32 MiB 메모리 타일 캐시를 쓴다. 기본 OpenStreetMap 바탕 지도는 인터넷이 필요하다. `--demo`나 `--map offline`을 주면 내장된 가상 픽스처를 쓴다. 실제 오프라인 지역 지도에는 별도로 준비한, 라이선스를 갖춘 패키지가 필요하다.
- 인터페이스 기본 크기는 800×480이다. 물리 터치, 실제 GPS, 실제 영상, 중계 부하, Pi 성능은 기기 체크리스트로 확인해야 한다.
- 경로 탐색, 턴바이턴 내비게이션, 경로 재탐색, 고도, Komoot 계정, 지역 데이터 제작, 자동 시작/서비스 설치는 범위 밖이다.

유용한 진단 플래그: `--run-seconds N`, `--camera`, `--cycles N`, `--metrics PATH`, `--screenshot PATH`. 테스트 전용 `--expect-video`, `--expect-error`, `--expect-recovery` 플래그는 기대가 어긋나면 0이 아닌 종료 코드를 돌려준다. SIGINT/SIGTERM은 파이프라인을 순서대로 종료하도록 요청한다.

## 업스트림 참고 자료

- [임베디드 Linux에서의 Qt](https://doc.qt.io/qt-6/embedded-linux.html)
- [Qt와 GStreamer 연동](https://doc.qt.io/qt-6/qtmultimedia-gstreamer.html)
- [qml6glsink와 공유 GL 디스플레이 요구 사항](https://gstreamer.freedesktop.org/documentation/qml6/qml6glsink.html)

의존성은 각자의 업스트림 라이선스를 따른다. 이 비공개 프로토타입은 애플리케이션 소스에 재배포 라이선스를 부여하지 않는다. 바이너리를 배포하기 전에 의존성의 의무 사항을 검토한다.
