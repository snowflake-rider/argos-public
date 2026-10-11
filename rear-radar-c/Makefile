CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
# The BLE receiver runs inside jetstream/build/argos-sensor-stream (src/receiver.c).
all: build/test-protocol
build:
	mkdir -p $@
build/test-protocol: tests/test_protocol.c src/protocol.c src/protocol.h | build
	$(CC) $(CFLAGS) -Isrc tests/test_protocol.c src/protocol.c -o $@
test: build/test-protocol
	./build/test-protocol
clean:
	rm -rf build
.PHONY: all test clean
