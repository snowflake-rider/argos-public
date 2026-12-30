# Everything built from this directory:
#
#   build/argos-sensor-stream   the live program: GPS (via GPSD), UWB, LoRa and
#                               rear radar in one process
#   build/find-modules          read-only inventory of the sensor ports
#   build/uwb-sensor            standalone UWB reader for bench work
#   build/test-*                unit tests
#
#   make            the stream and the two tools
#   make test       every unit test (needs the Pi's libraries)
#   make test-host  the tests that need only a C compiler; runs on any machine
CC ?= cc
.DEFAULT_GOAL := all
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
NP = third_party/nanopb
JSON = third_party/cjson
NANOPB = generated/gps.pb.c $(NP)/pb_common.c $(NP)/pb_encode.c $(NP)/pb_decode.c
HEADERS = $(wildcard *.h generated/*.h $(NP)/*.h)
# Two older tests were never built with -Wextra; keep them as they were.
PLAIN_CFLAGS = $(filter-out -Wextra,$(CFLAGS))

# Libraries the stream needs. GPSD is a user-local build on the Pis.
NATS_ROOT ?= $(HOME)/.local/share/argos-stream-test
GIO_CFLAGS := $(shell pkg-config --cflags gio-2.0 2>/dev/null)
GIO_LIBS := $(shell pkg-config --libs gio-2.0 2>/dev/null)
GPSD_ROOT ?= $(HOME)/.local/share/argos-gps/gpsd/runtime
GPSD_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
STREAM_CPPFLAGS = $(CPPFLAGS) -I. -I$(NP) -I$(JSON) -I$(NATS_ROOT)/nats.c/src $(GIO_CFLAGS)
STREAM_LIBS = $(LDLIBS) $(NATS_ROOT)/nats-build/lib/libnats_static.a $(GIO_LIBS) -lpthread -lm -lgps

# Every sensor -> JetStream from one process, bounded RAM retry only; no disk state.
SENSORS = gpsd_reader.c uwb_sensor.c lora_link.c lora_protocol.c radar_receiver.c radar_protocol.c
STREAM_SOURCES = sensor_stream.c gps_bus.c $(SENSORS) gps_session.c gps_protobuf.c $(NANOPB) $(JSON)/cJSON.c

HOST_TESTS = test-lora-protocol test-radar-protocol test-uwb-sensor test-gps-protobuf
PI_TESTS = test-sensor-stream test-find-module test-gpsd

.PHONY: all tools test test-host
all: build/argos-sensor-stream tools
tools: build/find-modules build/uwb-sensor

build:
	mkdir -p $@

# --- The stream ---
build/argos-sensor-stream: $(STREAM_SOURCES) $(HEADERS) Makefile | build
	$(CC) $(STREAM_CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) $(STREAM_SOURCES) -o $@ $(LDFLAGS) $(STREAM_LIBS)

# --- The two tools ---
build/find-modules: find_module_main.c find_module.c find_module.h Makefile | build
	$(CC) -I. $(GPSD_FLAGS) $(CFLAGS) find_module_main.c find_module.c -o $@ $(LDFLAGS) -lgps -lm
build/uwb-sensor: uwb_main.c uwb_sensor.c uwb_sensor.h Makefile | build
	$(CC) -I. $(CFLAGS) uwb_main.c uwb_sensor.c -o $@ $(LDFLAGS)

# --- Tests that need only a C compiler ---
build/test-lora-protocol: tests/test_lora_protocol.c lora_protocol.c lora_protocol.h Makefile | build
	$(CC) -I. $(CFLAGS) -UNDEBUG tests/test_lora_protocol.c lora_protocol.c -o $@ -lm
build/test-radar-protocol: tests/test_radar_protocol.c radar_protocol.c radar_protocol.h Makefile | build
	$(CC) -I. $(CFLAGS) -UNDEBUG tests/test_radar_protocol.c radar_protocol.c -o $@
build/test-uwb-sensor: tests/test_uwb_sensor.c uwb_sensor.c uwb_sensor.h Makefile | build
	$(CC) -I. $(CFLAGS) -UNDEBUG tests/test_uwb_sensor.c uwb_sensor.c -o $@
build/test-gps-protobuf: tests/test_gps_protobuf.c gps_protobuf.c $(NANOPB) $(HEADERS) Makefile | build
	$(CC) -I. -I$(NP) $(PLAIN_CFLAGS) -UNDEBUG tests/test_gps_protobuf.c gps_protobuf.c $(NANOPB) -o $@ -lm

# --- Tests that need the Pi's libraries (libgps; the stream test also NATS and GIO) ---
build/test-sensor-stream: tests/test_sensor_stream.c $(STREAM_SOURCES) $(HEADERS) Makefile | build
	$(CC) $(STREAM_CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_sensor_stream.c $(filter-out sensor_stream.c,$(STREAM_SOURCES)) -o $@ $(LDFLAGS) $(STREAM_LIBS)
build/test-find-module: tests/test_find_module.c find_module.c find_module.h Makefile | build
	$(CC) -I. $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_find_module.c find_module.c -o $@ $(LDFLAGS) -lgps -lm
build/test-gpsd: tests/test_gpsd.c gpsd_reader.c find_module.c $(HEADERS) Makefile | build
	$(CC) -I. $(GPSD_FLAGS) $(PLAIN_CFLAGS) -UNDEBUG tests/test_gpsd.c gpsd_reader.c find_module.c -o $@ $(LDFLAGS) -lgps -lm

test-host: $(HOST_TESTS:%=build/%)
	@set -e; for t in $(HOST_TESTS); do ./build/$$t; done
test: all test-host $(PI_TESTS:%=build/%)
	@set -e; for t in $(PI_TESTS); do ./build/$$t; done

# --- Broker-backed runtime test; needs a disposable NATS server, never the Mac
# broker (see docs/STREAM.md). Not part of `make test`.
build/test-direct-runtime: $(STREAM_SOURCES) $(HEADERS) Makefile | build
	$(CC) $(STREAM_CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -DARGOS_STREAM_TEST $(STREAM_SOURCES) -o $@ $(LDFLAGS) $(STREAM_LIBS)
build/test-direct-pipeline: tests/test_direct_pipeline.c lora_protocol.c lora_protocol.h $(JSON)/cJSON.c Makefile | build
	$(CC) $(STREAM_CPPFLAGS) $(CFLAGS) -UNDEBUG $(filter %.c,$^) -o $@ $(LDFLAGS) $(LDLIBS) $(NATS_ROOT)/nats-build/lib/libnats_static.a $(GIO_LIBS) -lpthread -lm
