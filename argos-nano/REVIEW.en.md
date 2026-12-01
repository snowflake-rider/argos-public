# Repository and cleanup review — 2026-10-11

[한국어](REVIEW.md) · **English**

The working detector and its two asynchronous buffers are small enough to read
directly. Retaining the newest camera frame prevents inference backlog; retaining
the newest pending count report prevents network outages from blocking detection.
Removing either would change behavior, so neither was simplified away.

## Separation

- `argos-nano` owns `detector.py`, `validate_model.py`, the Nano launcher/service,
  Nano tests, and hardware validation records.
- `argos-pi/vision-telemetry` owns the existing Pi receiver, receiver service,
  and HTTP/storage tests.
- `mac-server/vision-replay` owns the FFmpeg sender and host instructions.

The C bridge, codec wrapper, generated protocol, and licensed nanopb sources
remain on both devices. They are required build inputs, not unused duplicates.
Sharing them through a separate package would add another release dependency
without simplifying this small prototype. Check compatibility whenever changing
the wire contract.

## Removable artifacts

Temporary replay previews, staged deployment copies, backup copies, and run logs
were already removed after their results were archived. Build output, `.venv`,
runtime state, model binaries, databases, and videos are ignored by Git. Runtime
builds and environments are still needed on the deployed Nano and are preserved.

The saved validation JSON is small and provides evidence that USB capture,
positive detections, protobuf delivery, and recorded-video inference worked.
It is retained. The native NVIDIA environment, pinned Docker image, `.pt`, ONNX,
and TensorRT engine are retained for execution and rebuilding the engine.

## Launcher fixes

The old launcher always mounted the original deployment directory and always
passed `/dev/video0` to Docker. That could run a different checkout from the one
being edited, and `--camera /dev/video2` would not expose the requested device.
The launcher now resolves its own directory and honors the camera selection.
Replay, fixture, and help modes do not mount a webcam. Targeted tests capture the
Docker arguments without running Docker or opening a camera.

## Follow-up limitation

The Pi camera's 30 FPS setting does not imply that a live Mac-to-Nano relay exists.
That connection still needs an adapter from the Mac recorder's live frames to a
paced HTTP video stream, plus explicit live-source labeling on both devices.
The verified file replay runs at 10 FPS and publishes counts about twice a second.
