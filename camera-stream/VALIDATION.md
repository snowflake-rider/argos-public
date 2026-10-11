# Camera cleanup validation

Current test command: `make -C camera-stream test`. Native tests exercise the
framed TCP ingress protocol against a disposable loopback server, including
fragmented replies, invalid ports, rejected handshakes, incomplete delivery
acknowledgements, and rejection of retired transport options before connection.

The 2026-10-11 cleanup preserves the ingress wire format. The active Mac recorder
is configured for filesystem storage and JetStream events. Retired prototype
containers remain stopped with restart disabled; their data volumes are kept.

The historical camera pilot covered different storage and messaging adapters;
those results do not validate this deployment. `--check` establishes ingress
connectivity only. Fresh physical capture, MP4 decoding, and durable JetStream
recording-event delivery require a separate live camera test.
