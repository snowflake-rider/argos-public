CC ?= cc
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror
ENABLE_LEGACY_NATS ?= 0
SOURCES = src/main.c src/localcloud.c
BINARY = build/argos-camera
ifeq ($(ENABLE_LEGACY_NATS),1)
CPPFLAGS += -DARGOS_ENABLE_LEGACY_NATS $(NATS_CFLAGS)
LDLIBS += $(NATS_LIBS)
SOURCES += src/legacy_nats.c
BINARY = build/argos-camera-with-nats
endif
.PHONY: all clean test
all: $(BINARY)
$(BINARY): $(SOURCES) src/transport.h Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(SOURCES) -o $@ $(LDFLAGS) $(LDLIBS)
clean:
	rm -f build/argos-camera build/argos-camera-with-nats build/test-transport
build/test-transport: tests/test_transport.c src/localcloud.c src/transport.h Makefile
	mkdir -p build
	$(CC) $(CPPFLAGS) $(CFLAGS) -UNDEBUG tests/test_transport.c src/localcloud.c -o $@ $(LDFLAGS)
test: all build/test-transport
	./build/test-transport
	./$(BINARY) --help >/dev/null
