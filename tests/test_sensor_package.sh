#!/bin/sh
set -eu
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' 0 1 2 3 15
tar -tzf "$1" | LC_ALL=C sort > "$temporary/actual"
LC_ALL=C sort config/sensors-package.files > "$temporary/expected"
diff -u "$temporary/expected" "$temporary/actual"
while IFS= read -r file; do
    case "$file" in
        *.db|*.db-*|*.sqlite3*|*.env|*/private.json|*/received/*|*/build/*|*/.venv/*|.git/*|archived/*|refactor-bin/*|camera-stream/*|video-relay/*|vision-telemetry/*|iphone-stream-ai/*|src/third_party/libtailscale/*)
            printf 'Unexpected deployment input: %s\n' "$file" >&2
            exit 1 ;;
    esac
done < "$temporary/actual"
for file in src/src/recorder.c src/tests/test_recorder_streaming.c src/src/uwb_sensor.c rear-radar-c/src/main.c \
    cli/Makefile cli/schema.json cli/src/main.c cli/tests/test_argosctl.c \
    lora/src/main.c jetstream/src/gps_forwarder.c config/systemd/argos-lora.service \
    jetstream/src/gps_live.c jetstream/src/gps_matcher.c \
    config/systemd/argos-gps-live.service config/systemd/argos-gps-matcher.service \
    config/systemd/argos-gps-matcher-remote.service \
    jetstream/fixtures/ilsan-100.json docs/TAILSCALE.md docs/OSRM.md; do
    grep -Fxq "$file" "$temporary/actual"
done
grep -q '^ExecStart=.*argos-lora .*--key-file .*--configure$' config/systemd/argos-lora.service
grep -Fxq 'NATS_URL=nats://127.0.0.1:14222' config/jetstream.env.example
printf 'Sensor package membership and exclusions passed.\n'
