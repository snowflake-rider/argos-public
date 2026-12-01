# Optional isolated Debian 13 cloud validation

[한국어](README.md) · **English**

These images contain build/test tools, not dashboard services. They do not touch an existing Pi. The native stage validates x86_64 software rendering; the cross stage validates Linux ARM64 compilation/linking, not execution.

```sh
docker build --target native -f tests/container/Dockerfile -t argos-pi-validation .
# A managed environment may need its provided CA:
# docker build --secret id=proxy_ca,src="$CODEX_PROXY_CERT" ...
```

Mount the checkout at the same absolute path for all dependency and application builds (CMake embeds the prefix/rpath). Build MapLibre with `scripts/build-maplibre.sh` in a network-enabled native container; retain your configured proxy and CA trust. Then disable networking for application build/tests. Inside the native container:

```sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$PWD/.deps/maplibre"
cmake --build build --parallel 4
ctest --test-dir build --output-on-failure
export XDG_RUNTIME_DIR=/tmp/argos-runtime XDG_CACHE_HOME=/tmp/argos-cache QT_QPA_PLATFORM=xcb
mkdir -p "$XDG_RUNTIME_DIR" "$XDG_CACHE_HOME"
chmod 700 "$XDG_RUNTIME_DIR"
xvfb-run -a -s '-screen 0 1024x768x24' python3 tests/map_ui.py
xvfb-run -a -s '-screen 0 1024x768x24' python3 tests/integration.py
xvfb-run -a -s '-screen 0 1024x768x24' python3 scripts/benchmark.py --baseline-seconds 2 --phase-seconds 30
```

Use `docker run --rm --network none ...` for those commands. Only loopback remains available for RTSP fixtures. The UI mouse test expects an unadorned Xvfb desktop with the 800×480 app at the origin. The normal Pi launcher still defaults to Wayland; an explicit `QT_QPA_PLATFORM=xcb` is only a validation override.

For ARM64: build the `arm64-cross` image target and reuse the pinned MapLibre checkout in a **different build/prefix**. Pass the included absolute `tests/container/aarch64.cmake` path as `CMAKE_TOOLCHAIN_FILE`, `MLN_QT_WITH_LOCATION=OFF`, `MLN_QT_WITH_WIDGETS=ON`, and `MLN_WITH_WERROR=OFF` when configuring MapLibre. Build/install `MLNQtCore MLNQtWidgets` into the separate prefix. Configure the application in `build-arm64` with the same toolchain and `QMapLibre_DIR=ARM64_PREFIX/lib/cmake/QMapLibre`, `BUILD_TESTING=OFF`, then build. The toolchain selects Debian ARM64 Qt/ICU/GStreamer/SQLite libraries and x86_64 host Qt generators. Never mix native and ARM64 prefixes. `readelf -h build-arm64/argos-dashboard` must report AArch64.

The app still needs the native Pi instructions and checks in `docs/TRACKING.md`; copy neither this cloud validation image nor its x86_64 binaries to the Pi.
