#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$project_dir"
tools_dir=build/nanopb-tools
nanopb_commit=160d4f09e5fabb2b66aa2dea32d4f38ace2c4b3f

# Code generation is explicit; ordinary xmake builds use checked-in C files.
mkdir -p "$tools_dir"
if [ ! -d "$tools_dir/source/.git" ]; then
    git clone --depth 1 --branch nanopb-0.4.9.2 \
        https://github.com/nanopb/nanopb.git "$tools_dir/source"
fi
if [ "$(git -C "$tools_dir/source" rev-parse HEAD)" != "$nanopb_commit" ]; then
    echo "Unexpected nanopb generator version in $tools_dir/source" >&2
    exit 1
fi
if [ ! -x "$tools_dir/venv/bin/python" ]; then
    python3 -m venv "$tools_dir/venv"
fi
"$tools_dir/venv/bin/python" -m pip install -r tools/protobuf-requirements.txt
"$tools_dir/venv/bin/python" "$tools_dir/source/generator/nanopb_generator.py" \
    -I proto -D src/generated proto/gps.proto
