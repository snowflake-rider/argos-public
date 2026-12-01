# The Pi's stream binary, built unmodified from argos-pi, plus synthetic sensor inputs.
# Build context: the argos-pi directory.
FROM debian:trixie-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake git ca-certificates pkg-config libgps-dev libglib2.0-dev \
    && rm -rf /var/lib/apt/lists/*
# Same nats.c commit as the Pis (devices/pi/docs/SENSORS-DEPLOY.md).
RUN git clone https://github.com/nats-io/nats.c.git /deps/nats.c \
    && git -C /deps/nats.c checkout d3c6691edd6d8ca355e3bdc9f63059b2e3bb83fa \
    && cmake -S /deps/nats.c -B /deps/nats-build -DCMAKE_BUILD_TYPE=Release \
        -DNATS_BUILD_LIB_SHARED=OFF -DNATS_BUILD_LIB_STATIC=ON -DNATS_BUILD_EXAMPLES=OFF \
        -DNATS_BUILD_STREAMING=OFF -DNATS_BUILD_WITH_TLS=OFF \
    && cmake --build /deps/nats-build --target nats_static -j4
COPY src/Makefile src/*.c src/*.h /argos-pi/src/
COPY src/generated /argos-pi/src/generated
COPY src/third_party/nanopb /argos-pi/src/third_party/nanopb
COPY src/third_party/cjson /argos-pi/src/third_party/cjson
RUN make -C /argos-pi/src build/argos-sensor-stream NATS_ROOT=/deps GPSD_FLAGS=

FROM debian:trixie-slim
# dbus-daemon and python3-gi carry the fake BlueZ that the radar thread connects to.
RUN apt-get update && apt-get install -y --no-install-recommends libgps30t64 libglib2.0-0t64 \
        python3 python3-gi gir1.2-glib-2.0 dbus-daemon \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /argos-pi/src/build/argos-sensor-stream /usr/local/bin/argos-sensor-stream
COPY --from=sim feeder.py route.json bus.conf /sim/
ENV PYTHONUNBUFFERED=1
USER nobody
ENTRYPOINT ["python3", "/sim/feeder.py", "/usr/local/bin/argos-sensor-stream"]
