# 센서 소스

**한국어** · [English](README.en.md)

Pi 센서의 모든 C 소스다. 설계와 파일별 지도는
[../ARCHITECTURE.md](../ARCHITECTURE.md)를, 운용은
[../docs/STREAM.md](../docs/STREAM.md)를 읽는다.

## 여기서 빌드되는 것

| 바이너리 | 빌드 방법 | 용도 |
| --- | --- | --- |
| `build/argos-sensor-stream` | `make` | 실제 서비스: GPS는 JetStream으로, GPS·UWB·후방 레이더·LoRa는 라이더의 폰으로 |
| `build/find-modules` | `make` | GPS, UWB, LoRa 포트의 읽기 전용 목록(`--profile pi0805\|pi2304\|pi2305`) |
| `build/uwb-sensor` | `make` | 벤치 작업용 독립 UWB 리더([docs/UWB.md](../docs/UWB.md)) |

`Makefile` 하나가 이 모두를 빌드한다. 루트 `../Makefile`은 `argosctl`과
watchdog을 더한다.

## Pi에서 빌드와 테스트

ARM64 Linux, C 컴파일러, make, libgps(GPSD 3.25, API 14),
GLib(`gio-2.0`), nats.c 정적 라이브러리가 필요하다. 각각이 어디에 설치되는지는
[../docs/SENSORS-DEPLOY.md](../docs/SENSORS-DEPLOY.md)를 본다.
저장소 루트에서:

```sh
export PATH="$HOME/.local/bin:$PATH"
make sensors        # find-modules, uwb-sensor, the stream, argosctl, the watchdog
make test-sensors   # every test below
```

또는 이 디렉터리만:

```sh
make                # the stream, find-modules and uwb-sensor
make test           # every test in the table below
make test-host      # only the tests that need no Pi library; also runs on the Mac
```

| 테스트 | 다루는 것 | 필요한 것 |
| --- | --- | --- |
| `tests/test_sensor_stream.c` | 한 단위로 컴파일한 스트림 자체: 큐 넘침, 폰 데이터그램, 상태 스냅샷. 가짜 REYAX 모듈과 UWB를 의사 터미널에 둔다 | libgps, nats.c, GLib |
| `tests/test_lora_protocol.c`, `tests/test_radar_protocol.c` | 순수 패킷·프레임 디코더 | C 컴파일러만 |
| `tests/test_gps_protobuf.c` | Protobuf 인코딩, 디코딩, 검증 | C 컴파일러만 |
| `tests/test_uwb_sensor.c` | UWB 줄 파싱과 시리얼 조각화 | C 컴파일러만 |
| `tests/test_find_module.c`, `tests/test_gpsd.c` | 모듈 탐색, libgps 보고 변환과 유효성 마스크 | libgps |
| `tests/test_direct_pipeline.c` | 일회용 브로커를 상대로 한 종단 간 테스트. Mac 브로커에는 절대 쓰지 않는다([STREAM.md](../docs/STREAM.md)) | nats.c와 버릴 NATS 서버 |

실제 센서 포트를 여는 테스트는 없다. 하드웨어 수신과 USB 뽑기·다시 꽂기는
직접 점검한다([PI0805-CHECKLIST.md](../docs/PI0805-CHECKLIST.md)).

## GPS 리더

`gpsd_reader.c`가 유일한 GPS 수집 코드다. 로컬 GPSD 데몬의 libgps
클라이언트다. 그 동작(1초에 샘플 하나, 3초 만료,
재연결)은 [README-GPSD.md](README-GPSD.md)에 설명되어 있다. 공유
측정 타입은 `gps_data.h`의 `gps_data_point`다.

## Protobuf 스키마

`proto/gps.proto`는 `argos.GpsBatch`(스키마 버전 1)를 정의한다. 세션 ID,
사용자 ID, GPS 점들이다. `proto/gps.options`는 nanopb를 36자
세션 ID와 점 60개로 제한하고 정적 할당을 쓴다. 스트림은 메시지 하나에
점 하나를 보낸다.

유효하지 않은 위치, 고도, 속도, 방향, GPS 시각은 선택 필드에서 빠진다.
유효한 0 값은 그대로 남고, HDOP 0은 빠진다. GPS UTC
필드는 소수 초를 유지하며, 없는 GPS 타임스탬프를 시스템 시각으로 대신하지 않는다.

`encode_gps_protobuf()`는 호출자가 가진 메모리에 쓰고, 유한하지 않거나
범위를 벗어난 값을 거부한다. `decode_gps_protobuf()`는 메시지를 검증하고,
모르는 필드를 받아들이며, 지원하지 않는 스키마 버전을 거부한다. 호환되는 선택
필드는 새 필드 번호로 더한다. 번호를 다시 쓰지 않는다.

`proto/gps.proto`나 `proto/gps.options`를 고친 뒤에는
`generated/gps.pb.c`와 `.h`를 다시 생성해 커밋한다:

```sh
sh tools/generate-protobuf.sh
```

이 개발 단계에는 Git, venv와 pip를 갖춘 Python, 네트워크 접근이 필요하다.
고정된 nanopb 생성기는 무시되는 `build/` 저장소에 둔다. 일반
빌드는 체크인된 파일을 쓰며 Python이 필요 없다. Nanopb:
[업스트림](https://github.com/nanopb/nanopb),
[vendored 런타임](third_party/nanopb/README.md).
