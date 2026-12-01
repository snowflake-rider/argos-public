SENSOR_PACKAGE ?= dist/argos-pi-sensors.tar.gz

.PHONY: all sensors test-sensors test-host cli test-cli package-sensors test-package
all: sensors

# The stream, find-modules, uwb-sensor, argosctl and the watchdog.
sensors:
	$(MAKE) -C src all
	$(MAKE) -C cli all
	$(MAKE) -C watchdog all

# Read-only management tools. Linux also builds a private JSON discovery
# companion, without replacing the existing find-modules binary.
cli:
	$(MAKE) -C cli all

test-cli:
	$(MAKE) -C cli test

# Every unit test; needs the Pi's GPSD, NATS and GLib libraries.
test-sensors: sensors
	$(MAKE) -C src test
	$(MAKE) -C cli test
	$(MAKE) -C watchdog test

# The tests that need only a C compiler; runs on the Mac.
test-host:
	$(MAKE) -C src test-host
	$(MAKE) -C cli test
	$(MAKE) -C watchdog test

# An allowlist prevents recordings, credentials, caches, and unrelated apps
# from entering a release, even when they exist in the working tree.
package-sensors:
	mkdir -p "$(dir $(SENSOR_PACKAGE))"
	@set -eu; temporary=$$(mktemp "$(SENSOR_PACKAGE).XXXXXX"); \
	trap 'rm -f "$$temporary"' 0 1 2 3 15; \
	COPYFILE_DISABLE=1 tar --no-xattrs -czf "$$temporary" -T config/sensors-package.files; \
	mv "$$temporary" "$(SENSOR_PACKAGE)"
	@printf 'Sensor source package: %s\n' "$(SENSOR_PACKAGE)"

test-package: package-sensors
	sh tests/test_sensor_package.sh "$(SENSOR_PACKAGE)"
