# Hardware validation

[한국어](README.md) · **English**

## Mac video replay — 2026-10-11 (Asia/Seoul)

The supplied `cycling through central park & times square.mkv` was streamed
from the Mac to Nano over direct Ethernet, starting at 50:00. The source is
1280×720 AV1 video in Matroska, with a duration of 3868.746 seconds. The Mac
converted it while playing to H.264 MPEG-TS, 640×360 at 10 FPS, without audio
or a saved converted video. The established HTTP connection was
`192.168.2.1:8088 → 192.168.2.2`; Nano's replay container had no webcam device
mounted.

The existing TensorRT engine processed a bounded 300-frame run successfully.
The Pi received all 55 published reports from session
`71fa15d2-ef8e-4fd4-9172-bcae2a835d7b`. Every decoded field matched Nano's
output (float32 measurements compared within 0.0001). The final reported
throughput was 10.05 FPS, matching the 10 FPS input rather than establishing
the Nano's maximum throughput. Mean reported inference time was 20.79 ms.

Reported per-frame maxima were 6 cars, 3 humans, and 1 motorcycle, with zero
bicycles. The combined `bikes` count therefore reached 1. These are model
outputs from approximately 30 seconds of footage, not cumulative object counts
or an accuracy benchmark. Reports were 123–124 bytes and all were marked
`validation`, leaving Pi's live `/latest` reading separate.

Five local tests passed, including replay labeling, mutually exclusive inputs,
latest-frame delivery to a slow consumer, and an error on stream disconnect.
The webcam service was restored afterward; an independent Pi check confirmed
a new webcam session with `stale: false` and a 0.131-second frame age. FFmpeg
ended when the bounded replay disconnected. The full source video stayed on
the Mac, and no video was forwarded to Pi or iPhone.

After archiving the results, temporary preview images, Nano staging copies,
backup copies, and replay logs were removed. The deployed replay input and Mac
sender script were retained, and the webcam service was enabled and running.

See [video-replay-2026-10-11.json](video-replay-2026-10-11.json) for the recorded
results. The replay instructions are in `mac-server/vision-replay/README.md`
in the shared Argos workspace.

## Recheck — 2026-10-11 (Asia/Seoul)

The external webcam and existing YOLO service passed a live hardware recheck.
Moving the webcam from USB path `1-2.2` to `1-2.4` restored `/dev/video0` after
USB enumeration timeouts. Capture resumed at 640×480; the service remained
running without further restarts during the observed session. This establishes
recovery after the port move, not the underlying cause of the earlier USB fault.

The live human count changed from 0 to 1 when the user entered the webcam's
view. The Pi stored the positive report in live session
`154404cb-a17f-4f5f-a1b1-053d37662691`, sequence 1080. Its capture-to-commit
interval was 120 ms; this single sample is not a latency benchmark.
Separate saved-image checks detected 3 humans in `bus.jpg` and 1 bicycle plus
1 car in `dog.jpg`. Both fixture reports were independently verified in Pi's
SQLite database and remained separate from live readings.

At 14:15 KST, the Pi had stored 641 live reports over approximately 6.6 minutes.
Mean reported processing throughput was 7.00 FPS and mean inference time was
20.95 ms. The positive human report was 120 bytes; fixture reports were
123 bytes. Report size varies with field values. Initial `/latest` sample ages
were 0.26–1.54 seconds; a later sample reached 4.946 seconds, close to the
five-second stale threshold. The final check was fresh at 0.856 seconds. Its
last 100 deliveries had a mean capture-to-commit interval of 728 ms and a maximum
of 2.303 seconds. The current routed connection therefore showed variable
delivery delay despite the detector continuing to run normally.

The verified route was **Nano → Ethernet → Mac Internet Sharing → Tailscale →
Pi**. Nano's Ethernet link negotiated 1 Gbit/s and its shared-network address
was `192.168.2.2`. Pi's Ethernet interface was down: direct Nano-to-Pi Ethernet
and the Pi-hotspot-to-iPhone path were not tested. Only object counts and
metadata were sent; camera video streaming remained off.

Both existing services were enabled and running. No runtime code, model,
USB power configuration, or iPhone integration was changed. Evidence is saved
in [hardware-recheck-2026-10-11.json](hardware-recheck-2026-10-11.json), including
the Nano fixture output and the independently retrieved Pi records.

After checking the archive, the generated Nano file
`vision/argos-telemetry/state/validation/result.json` was removed. The reusable
fixtures, model files, runtime environments, and existing experiments were kept.

## Original validation — 2026-10-09 (Asia/Seoul)

- Nano: `nano08`, Tailscale `100.64.10.6`, original Jetson Nano 4 GB,
  L4T 32.7.6, existing pinned `cls-nano-yolo:jetpack4` container.
- USB capture: `HD 4MP WEBCAM`, USB `1f6c:0203`, `/dev/video0`, 640×480.
- Pi: `pi0805`, Tailscale `100.64.10.1`; receiver bound to this IP on TCP 8767.
- Model: existing YOLOv8n FP16 TensorRT engine, static 320×320, threshold 0.35.

### Observed results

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
