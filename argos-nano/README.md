# Argos Nano

**한국어** · [English](README.en.md)

기존 YOLOv8n TensorRT FP16 모델로 객체 수를 세는 Jetson Nano 프로그램이다.
입력은 USB 웹캠, 검증용 이미지, Mac에서 속도를 맞춰 보내는 HTTP 재생 중 하나다.
Nano는 작은 nanopb 리포트를 기존 Raspberry Pi 수신부로 보낸다.

```text
USB webcam ────────────────────────┐
                                  ├─ Nano YOLO → counts → Pi receiver
Mac video file → Ethernet replay ──┘
```

## 현재 속도와 연결

| 단계 | 설정 또는 측정 결과 |
|---|---|
| Pi 카메라 → Mac 녹화기 | 기본 설정: 640×480, 30 FPS. 실제 속도는 카메라와 전송 방식에 따라 다르다 |
| Mac 재생 → Ethernet으로 Nano | H.264, 시험한 파일은 640×360, 10 FPS로 속도 조절 |
| 재생 입력에서 Nano YOLO | 측정값 약 10 FPS, 평균 추론 20.8 ms |
| USB 웹캠에서 Nano YOLO | 640×480 캡처에서 측정값 약 6.5–7 FPS |
| Nano 개수 리포트 → Pi | 기본 간격 0.5초, 초당 약 2개 |

재생 시험에서 프레임 300장을 처리했고, Pi는 약 30초 동안 리포트 55개를 모두
저장했다. 리포트는 추론이 끝난 프레임을 따라가므로 실제 리포트 빈도는 2 Hz보다
낮을 수 있다. 추론 시간만으로는 전체 프레임 처리 시간이 되지 않는다.

**Pi 카메라 → Mac 실시간 중계 → Ethernet으로 Nano 경로는 제안 단계의 확장이다.**
현재 Pi 카메라 어댑터는 Mac에서 영상을 녹화하고 녹화 참조를 JetStream으로
발행한다. Nano가 받아 쓰는 실시간 HTTP 중계는 제공하지 않는다. 검증된 Ethernet
입력은 Mac에 녹화된 파일을 썼다. 재생은 명시적으로 실시간이 아니다. 앞으로 실시간
중계를 만들려면 수신부와 맞춘 source-kind 계약도 의도적으로 바꿔야 한다.

## 개수와 프로토콜

- `humans`: COCO person, 클래스 0.
- `cars`: 클래스 2. 버스와 트럭은 제외한다.
- `bicycles`와 `motorcycles`: 클래스 1과 3.
- `bikes`: 자전거와 오토바이의 합.

개수는 샘플링한 각 프레임을 기준으로 하며, 이동 전체에서 서로 다른 객체 수가 아니다.
기본 신뢰도 임계값은 0.35다. 추론이 입력보다 느리면 검출기는 가장 새로운 프레임을
남긴다. 네트워크 재시도는 가장 새로운 리포트 하나만 유지하므로, 파이프라인은
손실 없는 기록보다 현재 상태를 우선한다.

리포트는 `POST /v1/counts`, `application/x-protobuf`를 쓴다. 기존 Pi 수신부는
Tailscale을 통해 `http://100.64.10.1:8767/v1/counts`에 있다. `--url`로 바꿀 수 있다.
공유 스키마는 최대 237바이트까지 지원하며, 재생 시험에서는 123–124바이트를 썼다.
`source_kind=validation`은 정지 이미지와 재생 시험을 표시한다. Pi는 이 리포트를
저장하지만 `webcam` 전용인 `/latest`에서는 제외한다.

재생에서 `captured_at_ms`는 Nano가 프레임을 디코딩한 시각이다. 원래 녹화 시각이나
Mac에서 Nano까지의 네트워크 지연 측정값이 아니다.

## 프로비저닝된 Nano

현재 장치는 `nano08`이며, 초기형 Nano 4 GB, L4T 32.7.6이다. 기존에 고정한
JetPack 4 Docker 이미지와 정적 320×320 TensorRT 엔진을 쓴다.
저장소 코드는 다음 위치에 배포되어 있다.

```text
/home/nano08/workspace08/vision/argos-telemetry
```

서비스 경로와 uv 환경이 계속 동작하도록 기존 경로를 일부러 그대로 두었다.

- 모델: `/home/nano08/workspace08/vision/yolo/native-env/workspace`.
- 고정 이미지 참조: `/home/nano08/workspace08/vision/yolo/docker-env/image-ref.txt`.
- 컨테이너 환경: `/app/.venv`. 배포 위치의 `.venv`가 실제 내용이다.
- 지워도 되는 실행 상태: `state/`. 네이티브 코덱 빌드: `build/`.

런처는 자기 체크아웃 디렉터리를 마운트한다. 다른 설치에서 쓸 때는 `ARGOS_MODELS_DIR`,
`ARGOS_YOLO_IMAGE`, `ARGOS_RUN_USER`로 프로비저닝 기본값을 바꾼다. 필요하면
`sudo`에 이 값들을 명시적으로 넘긴다.
`--camera /dev/video2`(또는 `--camera=/dev/video2`)는 선택한 장치를 마운트한다.
재생, 이미지, 검증, 도움말 모드에는 웹캠 마운트가 필요 없다.

모델, 샘플 이미지, Docker 이미지, 환경은 Git에 없다. 새로 체크아웃한 것만으로는
JetPack, CUDA, 모델, 고정 이미지가 준비되지 않는다.
기존 네이티브 NVIDIA 환경과 Docker 환경을 유지한다. 컨테이너 venv를 다시 만들 때는
고정 컨테이너 안에서 다음을 실행한 뒤, Nano에서 `sh build.sh`로 코덱을 컴파일한다.

```sh
uv venv --system-site-packages --python /usr/bin/python3 .venv
```

이 JetPack 설치에서는 제한 없는 의존성 업그레이드를 실행하지 않는다.

## 운영

```sh
sudo systemctl status argos-vision
sudo journalctl -u argos-vision -n 30 --no-pager
sudo systemctl restart argos-vision
cat /home/nano08/workspace08/vision/argos-telemetry/state/latest.json
```

GPU 모델 프로세스는 한 번에 하나만 실행한다. 수동 시험 전에는 `argos-vision`을
멈추고, 끝나면 다시 시작한다. 런처는 다음 옵션을 받는다.

```sh
sudo bash run-jetson.sh --max-frames 100
sudo bash run-jetson.sh --image /models/bus.jpg --max-frames 1
sudo bash run-jetson.sh --validate-model
sudo bash run-jetson.sh --replay-url http://192.168.2.1:8088/replay.ts --max-frames 300
```

양성 fixture 시험에는 `/models/bus.jpg`와
[Darknet fixture](https://github.com/AlexeyAB/darknet/blob/master/data/dog.jpg)의 `state/validation/dog.jpg`가 필요하다.
재생 송신기는 이 저장소 밖, 공유 Argos 작업 공간의 `mac-server/vision-replay/`에서
관리한다. 재생하면서 MKV나 MP4를 변환하며, 변환본은 저장하지 않는다. 송신기와
서비스 복구 명령은 그쪽 README를 본다. USB 전원 복구와 모델 시작에는 1분 정도
걸릴 수 있다. 입력이 없으면 개수 0으로 관측된 것이 아니라 오류다.

## 빌드와 테스트

코덱과 단위 테스트에는 C 컴파일러와 표준 Python만 있으면 되며, GPU는 필요 없다.

```sh
sh build.sh
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --no-managed-python --python python3 \
  -m unittest discover -s tests -v
```

Nano 추론에는 기존 컨테이너 의존성이 추가로 필요하다.
Pi 수신부(`argos-pi/vision-telemetry/`)는 쓰이지 않아 2026-10-12에 제거되었으므로
(커밋 `4982f2c`), 지금은 Nano의 개수를 받아 쓰는 곳이 없다.
`codec.py`, `bridge.c`, `proto/`, vendored nanopb 런타임은 Nano가 자기 네이티브
코덱을 계속 빌드할 수 있도록 여기에 남겨 두었다. 수신부를 다시 추가하면 그
프로토콜을 이 파일들과 맞춘다.

## 근거와 출처

[하드웨어 검증](validation/README.md)에는 USB 복구, 모델 양성 fixture, 성공한 Mac
재생이 기록되어 있다. [정리 검토](REVIEW.md)는 분리 과정과 남겨 둔 파일을 설명한다.

이 저장소는 2026-10-11에 `argos-pi/vision-telemetry`에서 분리했으며, 시험을 마쳤지만
당시 커밋하지 않았던 재생 구현도 포함한다. 원래 검출기의 SHA-256은
`1a34c045a3b136cf13e81664d2f4a676826783ae5c1906b7b54500538d99ded6`이었다.
Vendored nanopb는 0.4.9.2이며, 업스트림 zlib 라이선스를 `vendor/` 아래에 그대로 두었다.
