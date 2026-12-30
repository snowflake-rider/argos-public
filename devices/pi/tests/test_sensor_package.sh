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
for file in src/uwb_sensor.c src/radar_receiver.c src/Makefile \
    cli/Makefile cli/schema.json cli/src/main.c cli/tests/test_argosctl.c \
    src/lora_link.c src/sensor_stream.c \
    config/systemd/argos-jetstream.service \
    src/fixtures/ilsan-100.json docs/TAILSCALE.md; do
    grep -Fxq "$file" "$temporary/actual"
done
# LoRa and radar run inside the one stream service; their old units are gone.
grep -q '^Environment=LORA_KEY_FILE=' config/systemd/argos-jetstream.service
! grep -q '^Conflicts=' config/systemd/argos-jetstream.service
# Every sensor source lives in src/; the former component directories are gone.
! grep -Eq 'argos-lora.service$|argos-rear-radar.service$|^(jetstream|lora|rear-radar-c)/' config/sensors-package.files
grep -q '^ExecStart=%h/argos-pi/src/build/argos-sensor-stream$' config/systemd/argos-jetstream.service
grep -Fxq 'ExecReload=/bin/kill -HUP $MAINPID' config/systemd/argos-gpsd.service
grep -Fxq 'NATS_URL=nats://127.0.0.1:14222' config/jetstream.env.example
printf 'Sensor package membership and exclusions passed.\n'
