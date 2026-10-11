#!/usr/bin/env bash
set -euo pipefail

# Use the same ARM64 build as the installed Pi runtime, not a floating image tag.
IMAGE=sha256:b8807dabbac0ab088ed1e358718a1bf374ecf88e49f3266eb65be9b203da1dc7
SOURCE=https://download.geofabrik.de/asia/south-korea-261009.osm.pbf
DATA=${1:-"$HOME/Library/Caches/argos/osrm/south-korea-261009-bicycle"}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$DATA"
DATA=$(cd "$DATA" && pwd)
if [[ -e "$DATA/manifest.json" ]]; then
  profile_sha=$(shasum -a 256 "$HERE/bicycle.lua" | awk '{print $1}')
  [[ $(jq -er '.profile_sha256' "$DATA/manifest.json") == "$profile_sha" ]] || {
    echo "Profile changed; choose a fresh build directory or remove the generated manifest to rebuild" >&2
    exit 1
  }
  (cd "$DATA/runtime" && shasum -a 256 -c SHA256SUMS)
  echo "Already built and verified: $DATA"
  exit 0
fi

if [[ ! -f "$DATA/south-korea.osm.pbf" ]]; then
  curl --fail --location --retry 3 --connect-timeout 20 \
    "$SOURCE" -o "$DATA/south-korea.osm.pbf.part"
  mv "$DATA/south-korea.osm.pbf.part" "$DATA/south-korea.osm.pbf"
fi
curl --fail --silent --show-error --location --retry 3 \
  "$SOURCE.md5" -o "$DATA/source.md5"
expected=$(awk '{print $1}' "$DATA/source.md5")
actual=$(md5 -q "$DATA/south-korea.osm.pbf")
[[ "$actual" == "$expected" ]] || { echo 'Source checksum mismatch' >&2; exit 1; }

bash "$HERE/test-profile.sh"
version=$(docker run --rm --network none "$IMAGE" osrm-routed --version)
[[ "$version" == v26.10.0 ]] || { echo "Unexpected OSRM: $version" >&2; exit 1; }
cp "$HERE/bicycle.lua" "$DATA/bicycle.lua"
common=(--rm --network none --platform linux/arm64 --memory=6g --memory-swap=6g
  --cpus=4 -v "$DATA:/data")
docker run "${common[@]}" "$IMAGE" osrm-extract --threads 4 \
  -p /data/bicycle.lua /data/south-korea.osm.pbf 2>&1 | tee "$DATA/extract.log"
docker run "${common[@]}" "$IMAGE" osrm-partition --threads 4 \
  /data/south-korea.osrm 2>&1 | tee "$DATA/partition.log"
docker run "${common[@]}" "$IMAGE" osrm-customize --threads 4 \
  /data/south-korea.osrm 2>&1 | tee "$DATA/customize.log"

# Only package files needed for serving, not extraction/partition intermediates.
mkdir -p "$DATA/runtime"
docker run --rm --network none "$IMAGE" osrm-routed --algorithm mld --list-inputs \
  | awk '$1 == "required" {print $2}' > "$DATA/required-inputs.txt"
while IFS= read -r suffix; do
  cp "$DATA/south-korea$suffix" "$DATA/runtime/"
done < "$DATA/required-inputs.txt"
for suffix in cells cell_metrics mldgr partition; do
  cp "$DATA/south-korea.osrm.$suffix" "$DATA/runtime/"
done
for suffix in openareas openareas.ramIndex openareas.fileIndex; do
  [[ ! -f "$DATA/south-korea.osrm.$suffix" ]] || \
    cp "$DATA/south-korea.osrm.$suffix" "$DATA/runtime/"
done
docker run --rm --network none -v "$DATA/runtime:/data:ro" "$IMAGE" \
  osrm-routed --algorithm mld --threads 2 --trial=1 /data/south-korea.osrm
(cd "$DATA/runtime" && shasum -a 256 south-korea.osrm.* > SHA256SUMS)
pbf_sha=$(shasum -a 256 "$DATA/south-korea.osm.pbf" | awk '{print $1}')
profile_sha=$(shasum -a 256 "$DATA/bicycle.lua" | awk '{print $1}')
binary_sha=$(docker run --rm --network none --entrypoint sha256sum "$IMAGE" \
  /usr/local/bin/osrm-routed | awk '{print $1}')
jq -n --arg source "$SOURCE" --arg source_sha256 "$pbf_sha" \
  --arg profile_sha256 "$profile_sha" --arg image "$IMAGE" --arg version "$version" \
  --arg binary_sha256 "$binary_sha" --arg built_at "$(date -u +%FT%TZ)" \
  '{source: $source, source_sha256: $source_sha256, profile: "bicycle-no-transit",
    profile_sha256: $profile_sha256, image: $image, version: $version,
    binary_sha256: $binary_sha256, algorithm: "mld", built_at: $built_at,
    attribution: "OpenStreetMap contributors, ODbL 1.0; extract by Geofabrik"}' \
  > "$DATA/runtime/manifest.json"
cp "$DATA/runtime/manifest.json" "$DATA/manifest.json"
echo "Prepared map: $DATA/runtime"
du -sh "$DATA/runtime"
