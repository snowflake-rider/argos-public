CC ?= cc
.DEFAULT_GOAL := all
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
GPS = ../src
NP = $(GPS)/third_party/nanopb
NATS_ROOT ?= $(HOME)/.local/share/argos-stream-test
CPPFLAGS += -Isrc -I$(GPS)/src -I$(NP) -I$(GPS)/third_party/cjson -I$(NATS_ROOT)/nats.c/src
LDLIBS += $(NATS_ROOT)/nats-build/lib/libnats_static.a -lpthread -lm
HEADERS = $(wildcard $(GPS)/src/*.h $(GPS)/src/generated/*.h $(NP)/*.h)
GPSD_ROOT ?= $(HOME)/.local/share/argos-gps/gpsd/runtime
GPSD_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
LIVE_SOURCES = src/gps_live.c src/gps_bus.c $(GPS)/src/gpsd_reader.c $(GPS)/third_party/cjson/cJSON.c
# Current deployment: sensor -> JetStream, bounded RAM retry only; no disk state.
DIRECT_SOURCES = src/sensor_stream.c src/match_event.c src/gps_match.c src/gps_bus.c $(GPS)/src/gpsd_reader.c $(GPS)/src/uwb_sensor.c $(GPS)/src/gps_session.c $(GPS)/src/osrm_client.c $(GPS)/src/gps_protobuf.c $(GPS)/src/generated/gps.pb.c $(NP)/pb_common.c $(NP)/pb_encode.c $(NP)/pb_decode.c $(GPS)/third_party/cjson/cJSON.c
.PHONY: all test test-direct
all: build/argos-sensor-stream build/argos-gps-live
build/argos-gps-live: $(LIVE_SOURCES) src/gps_bus.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) $(LIVE_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-live: tests/test_live.c $(LIVE_SOURCES) src/gps_bus.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_live.c $(filter-out src/gps_live.c,$(LIVE_SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-match: tests/test_match.c src/gps_match.c src/gps_match.h Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_match.c src/gps_match.c $(GPS)/third_party/cjson/cJSON.c -o $@ -lm
build/argos-sensor-stream: $(DIRECT_SOURCES) src/match_event.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) $(DIRECT_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-sensor-stream: tests/test_sensor_stream.c $(DIRECT_SOURCES) src/match_event.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_sensor_stream.c $(filter-out src/sensor_stream.c,$(DIRECT_SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
test: all build/test-match build/test-live build/test-sensor-stream
	./build/test-match
	./build/test-live
	./build/test-sensor-stream
test-direct: build/argos-sensor-stream build/test-sensor-stream
	./build/test-sensor-stream

# Broker-backed runtime test; needs a disposable NATS server (see README).
build/test-direct-runtime: $(DIRECT_SOURCES) src/match_event.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -DARGOS_STREAM_TEST $(DIRECT_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-direct-pipeline: tests/test_direct_pipeline.c $(GPS)/third_party/cjson/cJSON.c Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_direct_pipeline.c $(GPS)/third_party/cjson/cJSON.c -o $@ $(LDFLAGS) $(LDLIBS)
