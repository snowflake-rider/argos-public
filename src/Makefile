# The sensor stream: GPS (via GPSD), UWB, LoRa and rear radar in one process.
# Every sensor source and header sits directly in this directory. xmake.lua
# builds find-modules, uwb-sensor and the older GPS tools from the same files.
CC ?= cc
.DEFAULT_GOAL := all
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
NP = third_party/nanopb
JSON = third_party/cjson
NATS_ROOT ?= $(HOME)/.local/share/argos-stream-test
GIO_CFLAGS := $(shell pkg-config --cflags gio-2.0)
GIO_LIBS := $(shell pkg-config --libs gio-2.0)
CPPFLAGS += -I. -I$(NP) -I$(JSON) -I$(NATS_ROOT)/nats.c/src $(GIO_CFLAGS)
LDLIBS += $(NATS_ROOT)/nats-build/lib/libnats_static.a $(GIO_LIBS) -lpthread -lm
HEADERS = $(wildcard *.h generated/*.h $(NP)/*.h)
GPSD_ROOT ?= $(HOME)/.local/share/argos-gps/gpsd/runtime
GPSD_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
# Every sensor -> JetStream from one process, bounded RAM retry only; no disk state.
SENSORS = gpsd_reader.c uwb_sensor.c lora_link.c lora_protocol.c radar_receiver.c radar_protocol.c
STREAM_SOURCES = sensor_stream.c gps_bus.c $(SENSORS) gps_session.c gps_protobuf.c generated/gps.pb.c $(NP)/pb_common.c $(NP)/pb_encode.c $(NP)/pb_decode.c $(JSON)/cJSON.c
.PHONY: all test
all: build/argos-sensor-stream
build/argos-sensor-stream: $(STREAM_SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) $(STREAM_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-sensor-stream: tests/test_sensor_stream.c $(STREAM_SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_sensor_stream.c $(filter-out sensor_stream.c,$(STREAM_SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-lora-protocol: tests/test_lora_protocol.c lora_protocol.c lora_protocol.h Makefile
	mkdir -p build
	$(CC) -I. $(CFLAGS) -UNDEBUG tests/test_lora_protocol.c lora_protocol.c -o $@ -lm
build/test-radar-protocol: tests/test_radar_protocol.c radar_protocol.c radar_protocol.h Makefile
	mkdir -p build
	$(CC) -I. $(CFLAGS) -UNDEBUG tests/test_radar_protocol.c radar_protocol.c -o $@
test: all build/test-sensor-stream build/test-lora-protocol build/test-radar-protocol
	./build/test-sensor-stream
	./build/test-lora-protocol
	./build/test-radar-protocol

# Broker-backed runtime test; needs a disposable NATS server, never the Mac
# broker (see docs/STREAM.md).
build/test-direct-runtime: $(STREAM_SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -DARGOS_STREAM_TEST $(STREAM_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-direct-pipeline: tests/test_direct_pipeline.c $(JSON)/cJSON.c Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_direct_pipeline.c $(JSON)/cJSON.c -o $@ $(LDFLAGS) $(LDLIBS)
