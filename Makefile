XMAKE ?= xmake
UV ?= uv
GPSD_ROOT ?= $(wildcard $(HOME)/.local/share/argos-gps/gpsd/runtime)
SENSOR_PACKAGE ?= dist/argos-pi-sensors.tar.gz
SENSOR_TESTS = test-find-module test-uwb-recorder test-uwb-sensor test-gpsd test-db-writer test-gps-protobuf test-osrm-client

.PHONY: all sensors configure sensor-deps test-sensors cli test-cli package-sensors test-package
all: sensors

# Build only the production sensor path, without the legacy Tailscale transport.
configure:
	cd src && $(XMAKE) f -m release --ccache=n --gpsd_root="$(GPSD_ROOT)"

sensors: configure
	cd src && $(XMAKE) build gps-recorder find-modules uwb-sensor
	$(MAKE) -C jetstream all
	$(MAKE) -C cli all
	$(MAKE) -C lora all
	$(MAKE) -C watchdog all

# Read-only management tools. Linux also builds a private JSON discovery
# companion, without replacing the existing recorder or find-modules binary.
cli:
	$(MAKE) -C cli all

test-cli:
	$(MAKE) -C cli test

# Preserve the existing receivers and their locked dependencies.
sensor-deps:
	cd rear-radar && $(UV) sync --locked --extra lora

test-sensors: sensors
	cd src && $(XMAKE) build $(SENSOR_TESTS)
	@set -eu; cd src; for target in $(SENSOR_TESTS); do $(XMAKE) run $$target; done
	$(MAKE) -C jetstream test
	$(MAKE) -C cli test
	$(MAKE) -C lora test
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
