# Optional local validation environment. Does not manage production services.
FROM debian:trixie-slim AS native
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then ca='-o Acquire::https::CaInfo=/run/secrets/proxy_ca'; else ca=''; fi; \
    apt-get $ca update && apt-get $ca install -y --no-install-recommends \
    ca-certificates cmake ninja-build pkg-config g++ git python3 fonts-dejavu-core \
    qt6-base-dev qt6-declarative-dev qt6-wayland qml6-module-qtquick \
    qml6-module-qtquick-controls qml6-module-qtquick-layouts qml6-module-qtquick-window \
    qml6-module-qtqml-workerscript qml6-module-qtquick-templates \
    gstreamer1.0-qt6 gstreamer1.0-gl libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
    gstreamer1.0-tools gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
    gstreamer1.0-libav libgstrtspserver-1.0-dev gstreamer1.0-plugins-ugly \
    libsqlite3-dev libicu-dev libqt6sql6-sqlite libgl1-mesa-dri \
    xvfb xauth xdotool weston && rm -rf /var/lib/apt/lists/*
ENV LANG=C.UTF-8

FROM native AS arm64-cross
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then ca='-o Acquire::https::CaInfo=/run/secrets/proxy_ca'; else ca=''; fi; \
    dpkg --add-architecture arm64 && apt-get $ca update && \
    apt-get $ca install -y --no-install-recommends \
    g++-aarch64-linux-gnu qt6-base-dev:arm64 qt6-declarative-dev:arm64 libicu-dev:arm64 \
    libsqlite3-dev:arm64 libgstreamer1.0-dev:arm64 libgstreamer-plugins-base1.0-dev:arm64 \
    && rm -rf /var/lib/apt/lists/*
