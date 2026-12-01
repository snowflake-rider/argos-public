#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=sha256:b8807dabbac0ab088ed1e358718a1bf374ecf88e49f3266eb65be9b203da1dc7
DIRECTORY="$HERE/artifacts/images"
ARCHIVE=argos-osrm-v26.10.0-arm64.tar.gz
mkdir -p "$DIRECTORY"
if [[ -f "$DIRECTORY/$ARCHIVE" && -f "$DIRECTORY/SHA256SUMS" ]]; then
  (cd "$DIRECTORY" && shasum -a 256 -c SHA256SUMS)
  echo "Image archive already verified: $DIRECTORY/$ARCHIVE"
  exit 0
fi
docker image inspect "$IMAGE" >/dev/null
trap 'rm -f "$DIRECTORY/$ARCHIVE.part"' EXIT
docker image save "$IMAGE" | gzip -1 > "$DIRECTORY/$ARCHIVE.part"
gzip -t "$DIRECTORY/$ARCHIVE.part"
mv "$DIRECTORY/$ARCHIVE.part" "$DIRECTORY/$ARCHIVE"
(cd "$DIRECTORY" && shasum -a 256 "$ARCHIVE" > SHA256SUMS)
docker image inspect "$IMAGE" > "$DIRECTORY/image-inspect.json"
echo "Saved image: $DIRECTORY/$ARCHIVE"
