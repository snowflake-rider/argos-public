# Video replay from Mac to Jetson Nano

The Mac plays a local video over its shared Ethernet interface. Nano decodes the
stream and runs its existing YOLOv8n TensorRT engine; only counts go onward to Pi.
MP4 and MKV inputs work through FFmpeg. The original video stays on the Mac.

The Nano implementation is maintained in
[argos-nano](https://github.com/snowflake-rider/argos-nano). The Pi count receiver
remains in `argos-pi/vision-telemetry`. This sender stays with the Mac services.

The sender converts video to H.264 MPEG-TS, 640 pixels wide at 10 FPS, without
audio. Input playback is paced at normal speed. No converted video file is saved.
Nano keeps the newest decoded frame when inference cannot keep up. This is a
real-time replay test, not analysis of every original frame.

## Run a replay

With Mac Internet Sharing enabled for Ethernet, the tested addresses are Mac
`192.168.2.1` and Nano `192.168.2.2`. Check them if the network changes. FFmpeg must
be installed on the Mac; the Nano uses its existing pinned JetPack container.

On the Mac, from this directory:

```sh
bash stream-video.sh '/absolute/path/to/video.mkv' 30
```

The optional second argument is the starting offset in seconds. The sender waits
for one HTTP client. It binds only to `192.168.2.1:8088`; override with
`ARGOS_STREAM_BIND` and `ARGOS_STREAM_PORT` if needed. Do not consume the stream
with a browser or curl before Nano connects. Stop it with Ctrl-C after the test;
it also exits when its single client disconnects or the video ends. A broken-pipe
message on the Mac is expected if a bounded Nano test finishes first.

On Nano, use one GPU detector at a time. Stop the webcam service and arrange for
it to restart even if the bounded replay fails:

```sh
cd /home/nano08/workspace08/vision/argos-telemetry
sudo systemctl stop argos-vision
bash -c '
  trap "sudo systemctl start argos-vision" EXIT
  sudo bash run-jetson.sh \
    --replay-url http://192.168.2.1:8088/replay.ts \
    --max-frames 300
'
```

Model warmup happens before Nano connects, so allow about a minute for startup.
Watch the detector output for counts and Pi acknowledgements. Stream open and
read operations have timeouts; a stopped stream is an error, not a zero-count
scene. The webcam device is not mounted for replay mode.

## Results and limits

Every replay report has `source_kind=validation`. Pi stores it in the existing
SQLite history but excludes it from `/latest`, which is reserved for the webcam.
During a replay the webcam service is stopped, so `/latest` will become stale;
after the service restarts, it becomes fresh again. Use the replay's session ID
from its JSON output to query the stored test reports on Pi:

```sh
sqlite3 -readonly /home/pi/argos-pi/vision-telemetry/data/counts.sqlite3 \
  "SELECT json FROM counts WHERE session_id='REPLAY_SESSION_ID' ORDER BY id;"
```

`captured_at_ms` is the time Nano decoded the frame, not the original recording
time or a measurement of transport latency from the Mac. Counts are objects in
each sampled frame, not cumulative unique objects. There is no video forwarding
to Pi or iPhone in this workflow.

References: [FFmpeg HTTP streaming](https://ffmpeg.org/ffmpeg-protocols.html#http),
[OpenCV capture timeouts](https://docs.opencv.org/4.x/d4/d15/group__videoio__flags__base.html).
