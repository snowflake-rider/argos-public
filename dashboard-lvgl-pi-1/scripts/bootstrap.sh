#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p vendor
checkout() {
  local name="$1" url="$2" revision="$3"
  if [ ! -d "vendor/$name" ]; then
    git init -q "vendor/$name"
    git -C "vendor/$name" remote add origin "$url"
    git -C "vendor/$name" fetch --depth 1 origin "$revision"
    git -C "vendor/$name" checkout -q --detach FETCH_HEAD
  fi
  if [ "$(git -C "vendor/$name" rev-parse HEAD)" != "$revision" ]; then
    echo "vendor/$name is not at the pinned revision; leaving it untouched." >&2
    exit 1
  fi
}
checkout lvgl https://github.com/lvgl/lvgl.git c033a98afddd65aaafeebea625382a94020fe4a7
checkout map_tiles https://github.com/0015/map_tiles.git e4cc58c6869d4c8ad32efbaf01905425c56b402b
./scripts/build.sh
python3 scripts/prepare_tiles.py
