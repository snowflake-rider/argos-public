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
for file in src/src/uwb_sensor.c rear-radar-c/src/receiver.c \
    cli/Makefile cli/schema.json cli/src/main.c cli/tests/test_argosctl.c \
    lora/src/link.c jetstream/src/sensor_stream.c \
    config/systemd/argos-jetstream.service \
    jetstream/fixtures/ilsan-100.json docs/TAILSCALE.md docs/OSRM.md; do
    grep -Fxq "$file" "$temporary/actual"
done
# LoRa and radar run inside the one stream service; their old units are gone.
grep -q '^Environment=LORA_KEY_FILE=' config/systemd/argos-jetstream.service
grep -q '^Conflicts=.*argos-lora.service argos-rear-radar.service' config/systemd/argos-jetstream.service
! grep -Eq 'argos-lora.service$|argos-rear-radar.service$|rear-radar-c/src/main.c|lora/src/main.c' config/sensors-package.files
grep -Fxq 'NATS_URL=nats://127.0.0.1:14222' config/jetstream.env.example
printf 'Sensor package membership and exclusions passed.\n'
