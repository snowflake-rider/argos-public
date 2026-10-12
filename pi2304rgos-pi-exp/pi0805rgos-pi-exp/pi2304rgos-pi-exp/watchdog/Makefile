CC ?= cc
CFLAGS ?= -O2 -g
CPPFLAGS += -Isrc -I../cli/src -I../src/third_party/cjson
WARNINGS = -std=c11 -Wall -Wextra -Werror
JSON = ../src/third_party/cjson/cJSON.c
.PHONY: all test clean
all: build/argos-watchdog
build:
	mkdir -p $@
build/argos-watchdog: src/main.c src/policy.c src/policy.h ../cli/src/process.c ../cli/src/argosctl.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) src/main.c src/policy.c ../cli/src/process.c $(JSON) -lm -o $@.tmp
	mv $@.tmp $@
build/test-policy: tests/test_policy.c src/policy.c src/policy.h | build
	$(CC) $(CPPFLAGS) $(CFLAGS) $(WARNINGS) -UNDEBUG tests/test_policy.c src/policy.c $(JSON) -lm -o $@
test: build/test-policy
	./build/test-policy
clean:
	rm -rf build
