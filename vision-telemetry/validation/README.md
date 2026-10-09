# Hardware validation — 2026-10-09 (Asia/Seoul)

- Nano: `nano08`, Tailscale `100.64.10.6`, original Jetson Nano 4 GB,
  L4T 32.7.6, existing pinned `cls-nano-yolo:jetpack4` container.
- USB capture: `HD 4MP WEBCAM`, USB `1f6c:0203`, `/dev/video0`, 640×480.
- Pi: `pi0805`, Tailscale `100.64.10.1`; receiver bound to this IP on TCP 8767.
- Model: existing YOLOv8n FP16 TensorRT engine, static 320×320, threshold 0.35.

## Observed results

The first bounded run processed 100 actual webcam frames. The Pi stored 22 live
reports from that run. Typical steady processing throughput was 6.5–6.7 FPS,
with approximately 15.3 ms inference time. Camera counts were zero in the scene
observed during validation. Zero observations alone were not used to establish
that the requested classes work.

`model-detections.json` records positive GPU inference using the existing
Ultralytics bus fixture (3 humans) and the upstream Darknet dog fixture
(1 bicycle, 1 car). Both messages were nanopb encoded on Nano, sent over
Tailscale, decoded and committed on Pi. Validation fixtures are tagged separately
and excluded from `/latest`.

An independent Google Protobuf decoder, generated from `counts.proto` using the
Pi's existing grpc-tools environment, decoded ten live messages and both positive
fixture messages from Pi's stored binary payloads. Every field matched the JSON
produced by the nanopb decoder. Initial live messages were 119 bytes; message
length varies with sequence numbers, identifiers and counts.

`recovery.json` records a seven-second receiver outage. The Nano's sequence
advanced from 45 to 97 while the receiver was stopped. After restart, the Pi
received sequence 109 from the same Nano session, with a 0.229-second capture
age at inspection. No detector restart was needed.

The three automated tests passed on the development Mac and the physical Pi:
class counting (including motorcycles in bikes), C nanopb encoding/decoding and
invalid input rejection, and HTTP/SQLite duplicate delivery, malformed payload,
restart persistence, and exclusion of validation data from live results.

Both services are enabled for startup; Pi's user-service linger is enabled.
This work verified running services and a receiver stop/start, not a full device
power cycle. Camera unplug/replug recovery is configured through systemd restart
but was not physically exercised. Detection accuracy in other lighting, crowded
scenes and vehicle distances has not been benchmarked. Counts are per-frame
estimates rather than unique-object tracking. Transient delivery outages discard
older pending reports in favor of the newest state.
