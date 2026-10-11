CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
SOURCES = src/main.c src/tcp_ingest.c
BINARY = build/argos-camera
.PHONY: all clean test
all: $(BINARY)
$(BINARY): $(SOURCES) src/transport.h Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SOURCES) -o $@ $(LDFLAGS) $(LDLIBS)
clean:
	rm -f build/argos-camera build/test-transport
build/test-transport: tests/test_transport.c src/tcp_ingest.c src/transport.h Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_transport.c src/tcp_ingest.c -o $@ $(LDFLAGS)
test: all build/test-transport
	./build/test-transport
	./$(BINARY) --help >/dev/null
	sh tests/test_cli.sh ./$(BINARY)
