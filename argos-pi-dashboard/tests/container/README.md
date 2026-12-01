# 선택 사항: 격리된 Debian 13 클라우드 검증

**한국어** · [English](README.en.md)

이 이미지에는 빌드/테스트 도구만 있고 대시보드 서비스는 없다. 기존 Pi는 건드리지 않는다. native 단계는 x86_64 소프트웨어 렌더링을 검증하고, cross 단계는 Linux ARM64 컴파일/링크를 검증하며 실행은 검증하지 않는다.

```sh
docker build --target native -f tests/container/Dockerfile -t argos-pi-validation .
# A managed environment may need its provided CA:
# docker build --secret id=proxy_ca,src="$CODEX_PROXY_CERT" ...
```

모든 의존성과 애플리케이션 빌드에서 체크아웃을 같은 절대 경로에 마운트한다(CMake가 prefix/rpath를 박아 넣는다). 네트워크가 켜진 native 컨테이너에서 `scripts/build-maplibre.sh`로 MapLibre를 빌드한다. 설정한 프록시와 CA 신뢰는 그대로 둔다. 그다음 애플리케이션 빌드/테스트에서는 네트워크를 끈다. native 컨테이너 안에서:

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

이 명령들에는 `docker run --rm --network none ...`을 쓴다. RTSP 픽스처에는 루프백만 남는다. UI 마우스 테스트는 장식 없는 Xvfb 데스크톱의 원점에 800×480 앱이 있다고 가정한다. 일반 Pi 런처는 여전히 기본으로 Wayland를 쓴다. 명시적인 `QT_QPA_PLATFORM=xcb`는 검증용 재정의일 뿐이다.

ARM64의 경우: `arm64-cross` 이미지 대상을 빌드하고, 고정한 MapLibre 체크아웃을 **다른 build/prefix**에서 재사용한다. MapLibre를 구성할 때 포함된 절대 경로 `tests/container/aarch64.cmake`를 `CMAKE_TOOLCHAIN_FILE`로 넘기고, `MLN_QT_WITH_LOCATION=OFF`, `MLN_QT_WITH_WIDGETS=ON`, `MLN_WITH_WERROR=OFF`도 넘긴다. `MLNQtCore MLNQtWidgets`를 별도 prefix에 빌드/설치한다. 애플리케이션은 `build-arm64`에서 같은 툴체인과 `QMapLibre_DIR=ARM64_PREFIX/lib/cmake/QMapLibre`, `BUILD_TESTING=OFF`로 구성한 뒤 빌드한다. 툴체인은 Debian ARM64 Qt/ICU/GStreamer/SQLite 라이브러리와 x86_64 호스트 Qt 생성기를 고른다. native와 ARM64 prefix를 절대 섞지 않는다. `readelf -h build-arm64/argos-dashboard`는 AArch64를 보고해야 한다.

앱에는 여전히 `docs/TRACKING.md`의 네이티브 Pi 안내와 확인이 필요하다. 이 클라우드 검증 이미지도, 그 x86_64 바이너리도 Pi에 복사하지 않는다.
