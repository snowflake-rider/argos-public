CC ?= cc
CFLAGS ?= -O2 -g
WARN = -std=c11 -Wall -Wextra -Werror
# The radio runs inside jetstream/build/argos-sensor-stream (src/link.c).
.PHONY: all test
all: build/test-protocol
build:
	mkdir -p $@
build/test-protocol: tests/test_protocol.c src/protocol.c src/protocol.h | build
	$(CC) $(CFLAGS) $(WARN) -Isrc tests/test_protocol.c src/protocol.c -o $@ -lm
test: build/test-protocol
	./build/test-protocol
