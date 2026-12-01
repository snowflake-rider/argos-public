CC ?= cc
CFLAGS ?= -O2 -g
CPPFLAGS += -Isrc -I../src/third_party/cjson -Ibuild
WARNINGS = -std=c11 -Wall -Wextra -Werror
LDLIBS += -lm
SOURCES = src/inspect.c src/process.c ../src/third_party/cjson/cJSON.c
GPSD_ROOT ?= $(wildcard $(HOME)/.local/share/argos-gps/gpsd/runtime)
ifneq ($(GPSD_ROOT),)
GPS_FLAGS = -I$(GPSD_ROOT)/usr/include -L$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu -Wl,-rpath,$(GPSD_ROOT)/usr/lib/aarch64-linux-gnu
endif

.PHONY: all discovery test clean
all: build/argosctl
ifeq ($(shell uname -s),Linux)
all: discovery
endif

discovery: build/find-modules

build/find-modules: src/discovery.c ../src/find_module.c ../src/find_module.h ../src/third_party/cjson/cJSON.c | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -I../src $(GPS_FLAGS) src/discovery.c ../src/find_module.c ../src/third_party/cjson/cJSON.c $(LDFLAGS) -lgps -lm -o $@

build:
	mkdir -p $@

# Embed the same discoverable contract read by the Mac launcher. No code
# generator runtime is required on the Pi; od and awk are POSIX utilities.
build/schema.h: schema.json | build
	@{ printf 'static const unsigned char contract_json[] = {'; \
	  od -An -v -tu1 schema.json | awk '{for(i=1;i<=NF;i++) printf "%s,", $$i}'; \
	  printf '0};\n'; } > $@.tmp
	mv $@.tmp $@

build/argosctl: src/main.c src/argosctl.h $(SOURCES) build/schema.h
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) src/main.c $(SOURCES) $(LDFLAGS) $(LDLIBS) -o $@

build/test-argosctl: tests/test_argosctl.c src/argosctl.h $(SOURCES) build/schema.h
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -UNDEBUG tests/test_argosctl.c $(SOURCES) $(LDFLAGS) $(LDLIBS) -o $@

test: build/argosctl build/test-argosctl
	./build/test-argosctl
	./build/argosctl schema --json > /dev/null
	@set -e; for profile in pi0805 pi2304 pi2305; do \
	  ./build/argosctl --profile "$$profile" schema --json > /dev/null; done

clean:
	rm -rf build
