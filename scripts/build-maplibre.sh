#!/bin/sh
# Reproducible native dependency; no install outside this checkout and no services.
set -eu
cd "$(dirname "$0")/.."
root="$(pwd)"
revision=d929c783737120787b43417d9ef05da88da75dfd
mkdir -p .deps
if [ ! -d .deps/maplibre-native-qt/.git ]; then
  git clone --no-checkout https://github.com/maplibre/maplibre-native-qt.git .deps/maplibre-native-qt
fi
git -C .deps/maplibre-native-qt checkout --detach "$revision"
git -C .deps/maplibre-native-qt submodule update --init --recursive
# v3.0.0 tests unconditionally reference Qt::OpenGLWidgets. Enable widgets to
# configure upstream, but the dashboard only links QMapLibre::Core.
cmake -S .deps/maplibre-native-qt -B .deps/maplibre-build -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$root/.deps/maplibre" \
  -DMLN_QT_WITH_LOCATION=OFF -DMLN_QT_WITH_WIDGETS=ON -DMLN_WITH_WERROR=OFF
cmake --build .deps/maplibre-build --target MLNQtCore MLNQtWidgets --parallel "${ARGOS_BUILD_JOBS:-2}"
cmake --install .deps/maplibre-build
