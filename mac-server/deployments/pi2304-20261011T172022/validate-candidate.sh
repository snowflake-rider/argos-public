set -eu
cd /home/pi/.local/state/argos-deployments/pi2304-20261011T172022/candidate
sha256sum -c validation/SHA256SUMS > validation/checksums.log
ldd src/build/linux/arm64/release/gps-recorder
ldd jetstream/build/argos-gps-live
gcc -std=c11 -O2 -Wall -Wextra -Werror -UNDEBUG -Ivalidation/include -Isrc/third_party/cjson src/tests/test_recorder_streaming.c src/third_party/cjson/cJSON.c -o validation/test-recorder-streaming -l:libsqlite3.so.0 -lm
for test in test-find-module test-uwb-recorder test-uwb-sensor test-gpsd test-db-writer test-gps-protobuf test-osrm-client; do
  src/build/linux/arm64/release/$test
done
validation/test-recorder-streaming "$PWD/src/build/linux/arm64/release/gps-recorder"
for test in test-forwarder test-match test-matcher test-live; do
  jetstream/build/$test
done
cli/build/test-argosctl
cli/build/argosctl schema --json > validation/schema.json
cli/build/find-modules --json
