CC ?= cc
.DEFAULT_GOAL := all
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
GPS = ../src
NP = $(GPS)/third_party/nanopb
NATS_ROOT ?= $(HOME)/.local/share/argos-stream-test
LORA = ../lora/src
RADAR = ../rear-radar-c/src
GIO_CFLAGS := $(shell pkg-config --cflags gio-2.0)
GIO_LIBS := $(shell pkg-config --libs gio-2.0)
CPPFLAGS += -Isrc -I$(GPS)/src -I$(LORA) -I$(RADAR) -I$(NP) -I$(GPS)/third_party/cjson -I$(NATS_ROOT)/nats.c/src $(GIO_CFLAGS)
LDLIBS += $(NATS_ROOT)/nats-build/lib/libnats_static.a $(GIO_LIBS) -lpthread -lm
HEADERS = $(wildcard src/*.h $(GPS)/src/*.h $(GPS)/src/generated/*.h $(NP)/*.h $(LORA)/*.h $(RADAR)/*.h)
GPSD_ROOT ?= $(HOME)/.local/share/argos-gps/gpsd/runtime
GPSD_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
# Current deployment: every sensor -> JetStream from one process, bounded RAM
# retry only; no disk state. LoRa and radar sources stay in their components.
DIRECT_SOURCES = src/sensor_stream.c src/gps_bus.c $(GPS)/src/gpsd_reader.c $(GPS)/src/uwb_sensor.c $(LORA)/link.c $(LORA)/protocol.c $(RADAR)/receiver.c $(RADAR)/protocol.c $(GPS)/src/gps_session.c $(GPS)/src/gps_protobuf.c $(GPS)/src/generated/gps.pb.c $(NP)/pb_common.c $(NP)/pb_encode.c $(NP)/pb_decode.c $(GPS)/third_party/cjson/cJSON.c
.PHONY: all test test-direct
all: build/argos-sensor-stream
build/argos-sensor-stream: $(DIRECT_SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) $(DIRECT_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-sensor-stream: tests/test_sensor_stream.c $(DIRECT_SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_sensor_stream.c $(filter-out src/sensor_stream.c,$(DIRECT_SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
test: all build/test-sensor-stream
	./build/test-sensor-stream
test-direct: build/argos-sensor-stream build/test-sensor-stream
	./build/test-sensor-stream

# Broker-backed runtime test; needs a disposable NATS server (see README).
build/test-direct-runtime: $(DIRECT_SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -DARGOS_STREAM_TEST $(DIRECT_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-direct-pipeline: tests/test_direct_pipeline.c $(GPS)/third_party/cjson/cJSON.c Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_direct_pipeline.c $(GPS)/third_party/cjson/cJSON.c -o $@ $(LDFLAGS) $(LDLIBS)
