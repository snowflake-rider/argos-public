# Argos Nano

[한국어](README.md) · **English**

Jetson Nano object counting using the existing YOLOv8n TensorRT FP16 model.
Inputs are a USB webcam, a validation image, or a paced HTTP replay from the Mac.
Nano publishes compact nanopb reports to the existing Raspberry Pi receiver.

```text
USB webcam ────────────────────────┐
                                  ├─ Nano YOLO → counts → Pi receiver
Mac video file → Ethernet replay ──┘
```

## Current rates and connections

| Stage | Configuration or measured result |
|---|---|
| Pi camera → Mac recorder | Configured default: 640×480 at 30 FPS; actual rate depends on camera and transport |
| Mac replay → Nano over Ethernet | H.264, 640×360 for the tested file, paced at 10 FPS |
| Nano YOLO on replay | Measured approximately 10 FPS, mean inference 20.8 ms |
| Nano YOLO on USB webcam | Measured approximately 6.5–7 FPS at 640×480 capture |
| Nano count reports → Pi | Default interval 0.5 seconds; approximately 2 reports/second |

The replay test processed 300 frames and Pi stored all 55 reports in about
30 seconds. Reporting follows completed inference frames, so the observed
report rate can be lower than 2 Hz. Inference time alone is not total frame time.

**Pi camera → Mac live relay → Nano over Ethernet is a proposed extension.**
The current Pi camera adapter records video on the Mac and publishes recording
references through JetStream. It does not expose the live HTTP relay consumed
by Nano. The verified Ethernet input used a recorded file on the Mac. Replay
is explicitly non-live; a future live relay also needs a deliberate source-kind
contract change with the receiver.

## Counts and protocol

- `humans`: COCO person, class 0.
- `cars`: class 2; excludes buses and trucks.
- `bicycles` and `motorcycles`: classes 1 and 3.
- `bikes`: bicycles plus motorcycles.

Counts describe each sampled frame, not unique objects over a whole journey.
The default confidence threshold is 0.35. The detector keeps the newest frame
when inference is slower than the input. Network retries keep one newest report,
so the pipeline favors current state over a lossless history.

Reports use `POST /v1/counts`, `application/x-protobuf`. The existing Pi receiver
is at `http://100.64.10.1:8767/v1/counts` over Tailscale. `--url` overrides it.
The shared schema supports at most 237 bytes; the replay test used 123–124 bytes.
`source_kind=validation` marks still-image and replay tests. Pi stores those
reports but excludes them from `/latest`, which is reserved for `webcam`.

For replay, `captured_at_ms` is when Nano decoded the frame, not the original
recording time or a measurement of Mac-to-Nano network latency.

## Provisioned Nano

The current device is `nano08`, original Nano 4 GB, L4T 32.7.6. It uses the
existing pinned JetPack 4 Docker image and static 320×320 TensorRT engine.
Repository code is deployed at:

```text
/home/nano08/workspace08/vision/argos-telemetry
```

The existing paths are intentionally retained so service paths and the uv
environment continue to work:

- Models: `/home/nano08/workspace08/vision/yolo/native-env/workspace`.
- Pinned image reference: `/home/nano08/workspace08/vision/yolo/docker-env/image-ref.txt`.
- Container environment: `/app/.venv`, backed by the deployment's `.venv`.
- Disposable runtime state: `state/`; native codec build: `build/`.

The launcher mounts its own checkout directory. `ARGOS_MODELS_DIR`,
`ARGOS_YOLO_IMAGE`, and `ARGOS_RUN_USER` override the provisioned defaults when
using another installation. Pass overrides to `sudo` explicitly if needed.
`--camera /dev/video2` (or `--camera=/dev/video2`) mounts that selected device.
Replay, image, validation, and help modes do not require a webcam mount.

Models, sample images, Docker images, and environments are not in Git. A fresh
checkout alone does not provision JetPack, CUDA, the model, or the pinned image.
Keep the existing native NVIDIA environment and Docker environment. If recreating
the container venv, run the following inside the pinned container, then compile
the codec on Nano with `sh build.sh`:

```sh
uv venv --system-site-packages --python /usr/bin/python3 .venv
```

Do not run an unrestricted dependency upgrade on this JetPack installation.

## Operation

```sh
sudo systemctl status argos-vision
sudo journalctl -u argos-vision -n 30 --no-pager
sudo systemctl restart argos-vision
cat /home/nano08/workspace08/vision/argos-telemetry/state/latest.json
```

Only run one GPU model process at a time. Stop `argos-vision` before a manual
test and restart it afterward. The launcher accepts:

```sh
sudo bash run-jetson.sh --max-frames 100
sudo bash run-jetson.sh --image /models/bus.jpg --max-frames 1
sudo bash run-jetson.sh --validate-model
sudo bash run-jetson.sh --replay-url http://192.168.2.1:8088/replay.ts --max-frames 300
```

The positive fixture test requires `/models/bus.jpg` and
`state/validation/dog.jpg` from the [Darknet fixture](https://github.com/AlexeyAB/darknet/blob/master/data/dog.jpg).
The replay sender is maintained outside this repository under
`mac-server/vision-replay/` in the shared Argos workspace. It converts MKV or MP4
while playing, with no saved converted copy. See its README for the sender and
service-restoration commands. USB power recovery and model startup can take
about a minute; a missing source is an error, not a zero-count observation.

## Build and tests

The codec and unit tests need a C compiler and standard Python, not a GPU.

```sh
sh build.sh
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --no-managed-python --python python3 \
  -m unittest discover -s tests -v
```

Nano inference additionally requires the existing container dependencies.
The Pi receiver (`argos-pi/vision-telemetry/`) was removed as unused on
2026-10-12 (commit `4982f2c`), so nothing currently consumes the Nano's counts.
`codec.py`, `bridge.c`, `proto/`, and the vendored nanopb runtime are kept here
so the Nano can still build its own native codec. If a receiver is added again,
keep its protocol in step with these files.

## Evidence and provenance

[Hardware validation](validation/README.en.md) records USB recovery, positive model
fixtures, and the successful Mac replay. [Cleanup review](REVIEW.en.md) explains
the extraction and which files are retained.

This repository was extracted from `argos-pi/vision-telemetry` on 2026-10-11,
including the tested, then-uncommitted replay implementation. The original
detector SHA-256 was `1a34c045a3b136cf13e81664d2f4a676826783ae5c1906b7b54500538d99ded6`.
Vendored nanopb is 0.4.9.2 with its upstream zlib license retained under `vendor/`.
