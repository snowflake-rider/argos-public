CC ?= cc
CFLAGS ?= -O2 -g
WARN = -std=c11 -Wall -Wextra -Werror
GPSD_ROOT ?= $(HOME)/.local/share/argos-gps/gpsd/runtime
GPS_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
JSON = ../src/third_party/cjson
.PHONY: all test
all: build/argos-lora
build:
	mkdir -p $@
build/argos-lora: src/main.c src/protocol.c src/protocol.h ../src/src/gpsd_reader.c | build
	$(CC) $(CFLAGS) $(WARN) $(GPS_FLAGS) -I../src/src -I$(JSON) src/main.c src/protocol.c ../src/src/gpsd_reader.c $(JSON)/cJSON.c -o $@.tmp -lgps -lpthread -lm
	mv $@.tmp $@
build/test-protocol: tests/test_protocol.c src/protocol.c src/protocol.h | build
	$(CC) $(CFLAGS) $(WARN) -Isrc tests/test_protocol.c src/protocol.c -o $@ -lm
test: build/test-protocol
	./build/test-protocol
