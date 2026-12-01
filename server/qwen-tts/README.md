# Qwen voice service on the Mac

Synthesizes the Korean ride summary for “아르고스 도라에몽” using the same
16-second voice reference as the earlier experiment. The central Argos API
supplies the already composed summary and returns this service's WAV to the
iPhone. This service does not read the database, accept a session ID, or generate
the summary itself.

```text
iPhone → central Argos API → 127.0.0.1:18769 → resident Qwen3-TTS → WAV → API → iPhone
```

The model stays resident on Apple Silicon. Each call uses the reference audio
**and its matching transcript**, with the Base model's speaker encoder and
audio codec encoder. There is no fallback voice. The service writes neither
request text nor generated audio to disk, and its log omits request bodies.

## Install and control

Prerequisites already present on this Mac:

- Python environment: `~/.local/share/argos-qwen-tts/.venv`, Python 3.12;
  `mlx-audio==0.5.8`, `mlx==0.32.3`, `numpy==2.5.4`.
- Cached model: `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit`, revision
  `e7dd0585652209fa0d7783659aad4e8a324de11c`.
- Initial reference assets:
  `experiments/qwen-tts-lab/windows-agent/assets/reference-19-35.wav` and `.txt`.

From the Argos workspace:

```sh
python3 server/qwen-tts/setup.py --check
python3 server/qwen-tts/setup.py
server/qwen-tts/qwenttsctl start
server/qwen-tts/qwenttsctl status --json
server/qwen-tts/qwenttsctl stop
```

`--check` is read-only. Installation validates the cached weights and tested
runtime, copies the small service into `~/.local/share/argos/qwen-tts-service/`,
and copies the reference into `~/.config/argos/qwen-tts/`. Runtime has no
dependency on Downloads, Dropbox source access, or the temporary lab directory.
The existing environment and model cache are reused; installation downloads
no packages or weights. On later installs the private reference can be reused
if the lab asset has been removed.

Installation creates `~/Library/LaunchAgents/com.argos.qwen-tts.plist` in a
disabled, stopped state. `start` enables it at login and waits up to 60 seconds
for model readiness. Calling `start` on a healthy running service leaves it
running. `stop` disables login startup and unloads it. To deploy source updates,
run `stop`, rerun `setup.py`, then `start`.

The private, mode-0600 `~/.config/argos/qwen-tts/service.env` contains:

```text
ARGOS_TTS_TOKEN=<generated 32-byte random URL-safe token>
ARGOS_TTS_PORT=18769
```

Installation preserves an existing token. Give the central API the matching
`ARGOS_TTS_TOKEN` through its private server configuration; do not send this
internal token to the iPhone. No token is embedded in the LaunchAgent or printed
by the control commands. Operational log: `~/Library/Logs/Argos/qwen-tts.log`.

## HTTP contract

The listener binds **only to `127.0.0.1`**. The central API's Mac host access must
reach this listener; it is not an iPhone endpoint.

`GET /health` is public, does no generation, and returns:

```json
{"service":"argos-qwen-tts","ready":true,"busy":false,"model":"mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit"}
```

The listener starts after loading and validating the model/reference. Until
then there is no health response. Health includes no token, summary or paths.

`POST /synthesize` requires:

```text
Authorization: Bearer <ARGOS_TTS_TOKEN>
Content-Type: application/json
Content-Length: <bytes>
```

```json
{"text":"오늘은 5.2킬로미터를 달렸고, 이동 시간은 20분이야. 평균 속도는 시속 15.6킬로미터야."}
```

- Exactly one `text` field, 1–400 Unicode characters after trimming; no control
  characters. Body limit: 8,192 bytes. File paths, audio uploads, voice IDs and
  URLs are not accepted as parameters.
- Success: HTTP 200, `Content-Type: audio/wav`, PCM16 mono 24,000 Hz. Duration
  0.5–120 seconds; body at most 6,000,000 bytes. `Cache-Control: no-store`.
- Generation is serialized. An overlapping request immediately gets HTTP 503,
  `{"error":"busy"}`, and `Retry-After: 2`; requests are not queued for the GPU.
- Errors are JSON: 401 authorization, 400 invalid text/transfer, 408 body read
  timeout, 411 missing/duplicate length, 413 oversized body, 415 content type,
  502 synthesis failure. No partial WAV accompanies an error.
- Requests use 5-second socket read/write timeouts, and concurrent connections
  are bounded. The central API should allow 90 seconds for model generation.

Inference uses Korean, seed 42, temperature 0.7, and a 1,200-token ceiling. A
result that reaches the ceiling, is silent/non-finite, or exceeds the response
limits fails instead of returning truncated audio. Generation is not retried
with a larger token or memory budget. Waveform conversion attenuates peaks
above 0.99; it does not amplify quieter output.

## Verification

```sh
~/.local/share/argos-qwen-tts/.venv/bin/python -m unittest discover -s server/qwen-tts/tests -v
```

Eighteen tests cover authorization, body/schema limits, busy responses with
concurrent health access, failure recovery, exact text limits, literal config
parsing, token-limit rejection, PCM/WAV validation and asynchronous LaunchAgent
unloading. `stop` waits until launchd has removed the job before returning;
`start` also handles a previous job still finishing its shutdown.

Real isolated HTTP smoke on the M3 Max, **2026-10-12**:

- Model ready in 4.08 seconds; synthesis request completed in 6.65 seconds.
- Returned 9.52 seconds, 457,004 bytes, PCM16 mono 24 kHz.
- Cached Whisper large-v3-turbo transcribed:
  “오늘은 5.2km를 달렸고 이동시간은 20분이야 평균속도는 시속 15.6km야”.
  The complete expected content matches; spelling of the unit and whitespace
  differ. Successful synthesis also passed the natural-termination check.
- Evidence:
  `experiments/qwen-tts-lab/outputs/mac-service-smoke-20261012-142311/` contains the
  synthetic WAV, report and startup log. It contains no real ride data.
- The temporary port-18779 process was stopped before Whisper loaded. This
  smoke did not install or start the persistent LaunchAgent.

The persistent service was subsequently installed and enabled on this Mac.
Both API replicas reached it through `host.docker.internal:18769`; their
deployed Python files were checked against the source. An in-process endpoint
test inside the real API container used synthetic identity/session records
and the real TTS connection: HTTP 200 in 7.55 seconds, returning 13.04 seconds
of mono 24 kHz WAV. Whisper confirmed every metric in the generated line:

> 지금까지 5.2킬로미터 달렸어. 움직인 시간은 20분이야. 현재 속도는 시속 18킬로미터야. 최고 속도는 시속 28킬로미터야.

Evidence is in `experiments/qwen-tts-lab/outputs/argos-api-smoke-20261012/`.
The published API health returned 200, and an unauthenticated narration call
returned 401. No live ride was created or changed. The API suite passed
57 tests (19 database-only tests skipped). The iOS suite passed 34 tests;
the signed device build, bundled model and signature were verified, and the
app was installed on `kafka-iphone`. Spoken command classification and
playback on the physical iPhone still need a real voice test during a ride.

Reference SHA-256:
`b6b0e2763779d94bd73a56097baa1ffb34a39f8cb3a0ce1118ec994ecfcac217`.
Both audio and transcript hashes are checked before loading the model.

Implementation follows the existing `experiments/qwen-tts-lab/clone.py` inference path
and [MLX Audio's reference-conditioned Base model interface](https://github.com/Blaizzy/mlx-audio/blob/main/docs/guides/voice-cloning.md).
The service uses the [pinned MLX model](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit/tree/e7dd0585652209fa0d7783659aad4e8a324de11c).
