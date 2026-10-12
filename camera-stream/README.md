# Argos webcam capture launcher

The webcam path uses the Pi C publisher, the persistent SSH-over-Tailscale
connection, the Mac recorder, the local `argos-recordings` volume and
**JetStream clip events**. The camera's TCP frames are media transfer; the
message broker carries clip references.

From the workspace:

```sh
python3 camera-stream/run-jetstream.py --check
python3 camera-stream/run-jetstream.py --seconds 600 --size 640x480 --fps 30
```

Use the installed `com.argos.tailscale-ingest-tunnel` LaunchAgent. The Pi publisher
source is [argos-pi/camera-stream](../argos-pi/camera-stream/README.md).
See [primary messaging setup](../mac-server/nats/README.md) and
[the recorder](../mac-server/video-ingest/README.md).
