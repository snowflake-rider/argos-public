#!/bin/sh
set -eu
sudo apt-get update
sudo apt-get install -y cmake ninja-build pkg-config g++ python3 git libicu-dev libsqlite3-dev libqt6sql6-sqlite qt6-base-dev qt6-declarative-dev qt6-wayland qml6-module-qtquick qml6-module-qtquick-controls qml6-module-qtquick-layouts qml6-module-qtquick-window qml6-module-qtqml-workerscript qml6-module-qtquick-templates gstreamer1.0-qt6 gstreamer1.0-gl libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev gstreamer1.0-tools gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav
# Optional loopback RTSP validation tools (not part of the dashboard runtime).
if [ "${1:-}" = --tests ]; then
  sudo apt-get install -y libgstrtspserver-1.0-dev gstreamer1.0-plugins-ugly
fi
