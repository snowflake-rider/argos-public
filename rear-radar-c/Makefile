CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
all: build/argos-radar
build:
	mkdir -p $@
build/argos-radar: src/main.c src/protocol.c src/protocol.h | build
	$(CC) $(CFLAGS) -Isrc $$(pkg-config --cflags gio-2.0) src/main.c src/protocol.c -o $@ $$(pkg-config --libs gio-2.0)
build/test-protocol: tests/test_protocol.c src/protocol.c src/protocol.h | build
	$(CC) $(CFLAGS) -Isrc tests/test_protocol.c src/protocol.c -o $@
test: build/test-protocol
	./build/test-protocol
clean:
	rm -rf build
.PHONY: all test clean
