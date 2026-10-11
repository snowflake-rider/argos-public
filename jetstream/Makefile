CC ?= cc
.DEFAULT_GOAL := all
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
GPS = ../src
NP = $(GPS)/third_party/nanopb
NATS_ROOT ?= $(HOME)/.local/share/argos-stream-test
CPPFLAGS += -Isrc -I$(GPS)/src -I$(NP) -I$(GPS)/third_party/cjson -I$(NATS_ROOT)/nats.c/src
LDLIBS += $(NATS_ROOT)/nats-build/lib/libnats_static.a -lsqlite3 -lpthread -lm
SOURCES = src/gps_forwarder.c $(GPS)/src/gps_protobuf.c $(GPS)/src/generated/gps.pb.c $(NP)/pb_common.c $(NP)/pb_encode.c $(NP)/pb_decode.c
HEADERS = $(wildcard $(GPS)/src/*.h $(GPS)/src/generated/*.h $(NP)/*.h)
MATCH_SOURCES = src/gps_matcher.c src/gps_match.c src/gps_bus.c $(GPS)/src/osrm_client.c $(GPS)/third_party/cjson/cJSON.c
GPSD_ROOT ?= $(HOME)/.local/share/argos-gps/gpsd/runtime
GPSD_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
LIVE_SOURCES = src/gps_live.c src/gps_bus.c $(GPS)/src/gpsd_reader.c $(GPS)/third_party/cjson/cJSON.c
.PHONY: all test test-pipeline
build/test-pipeline: tests/test_pipeline.c $(GPS)/third_party/cjson/cJSON.c Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_pipeline.c $(GPS)/third_party/cjson/cJSON.c -o $@ $(LDFLAGS) $(LDLIBS)
test-pipeline: all build/test-pipeline
	./build/test-pipeline
all: build/argos-gps-jetstream build/argos-gps-matcher build/argos-gps-live
build/argos-gps-live: $(LIVE_SOURCES) src/gps_bus.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) $(LIVE_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/test-live: tests/test_live.c $(LIVE_SOURCES) src/gps_bus.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(GPSD_FLAGS) $(CFLAGS) -UNDEBUG tests/test_live.c $(filter-out src/gps_live.c,$(LIVE_SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS) -lgps
build/argos-gps-matcher: $(MATCH_SOURCES) src/gps_match.h src/gps_bus.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(MATCH_SOURCES) -o $@ $(LDFLAGS) $(LDLIBS)
build/test-match: tests/test_match.c src/gps_match.c src/gps_match.h Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_match.c src/gps_match.c $(GPS)/third_party/cjson/cJSON.c -o $@ -lm
build/test-matcher: tests/test_matcher.c $(MATCH_SOURCES) src/gps_match.h src/gps_bus.h $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_matcher.c $(filter-out src/gps_matcher.c,$(MATCH_SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS)
build/argos-gps-jetstream: $(SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SOURCES) -o $@ $(LDFLAGS) $(LDLIBS)
build/test-forwarder: tests/test_forwarder.c $(SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_forwarder.c $(filter-out src/gps_forwarder.c,$(SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS)
test: all build/test-forwarder build/test-match build/test-matcher build/test-live
	./build/test-forwarder
	./build/test-match
	./build/test-matcher
	./build/test-live
