CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
GPS = ../gps-sensor-c
NP = $(GPS)/third_party/nanopb
NATS_ROOT ?= $(HOME)/.local/share/argos-stream-test
CPPFLAGS += -I$(GPS)/src -I$(NP) -I$(NATS_ROOT)/nats.c/src
LDLIBS += $(NATS_ROOT)/nats-build/lib/libnats_static.a -lsqlite3 -lpthread -lm
SOURCES = src/gps_forwarder.c $(GPS)/src/gps_protobuf.c $(GPS)/src/generated/gps.pb.c $(NP)/pb_common.c $(NP)/pb_encode.c $(NP)/pb_decode.c
HEADERS = $(wildcard $(GPS)/src/*.h $(GPS)/src/generated/*.h $(NP)/*.h)
.PHONY: all test
all: build/argos-gps-jetstream
build/argos-gps-jetstream: $(SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SOURCES) -o $@ $(LDFLAGS) $(LDLIBS)
build/test-forwarder: tests/test_forwarder.c $(SOURCES) $(HEADERS) Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_forwarder.c $(filter-out src/gps_forwarder.c,$(SOURCES)) -o $@ $(LDFLAGS) $(LDLIBS)
test: all build/test-forwarder
	./build/test-forwarder
