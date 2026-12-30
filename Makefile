# Argos: one entry point for every check that runs without hardware.
# Each component keeps its own Makefile or test command; this file only calls them.
# Generated files go to build/ (ignored by Git).

PYTHON ?= python3
VENV := build/venv
ROOT := $(CURDIR)
# First available iPhone simulator; override with IOS_SIMULATOR=<udid>.
IOS_SIMULATOR ?= $(shell xcrun simctl list devices available 2>/dev/null | awk -F'[()]' '/iPhone/ {print $$2; exit}')

.PHONY: help test test-pi test-python test-web test-osrm ios check-links clean

help: ## List the targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  %-12s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

test: test-pi test-python test-web test-osrm check-links ## Every suite that needs no hardware

test-pi: ## Pi C tests that need only a C compiler, and the Pi release allowlist
	sh devices/esp32-radar/tests/test_radar_frames.sh
	$(MAKE) -C devices/pi test-host
	$(MAKE) -C devices/pi test-package SENSOR_PACKAGE=../../build/argos-pi-sensors.tar.gz

# One virtual environment per Python service: their pinned versions differ.
$(VENV)/ingest/.ok: server/ingest/requirements.txt
	$(PYTHON) -m venv $(@D)
	$(@D)/bin/pip install --quiet --disable-pip-version-check -r server/ingest/requirements.txt
	touch $@

$(VENV)/api/.ok: server/api/requirements-dev.txt server/api/requirements.txt server/ingest/requirements.txt
	$(PYTHON) -m venv $(@D)
	$(@D)/bin/pip install --quiet --disable-pip-version-check -r server/api/requirements-dev.txt
	touch $@

$(VENV)/reverse-geocoding/.ok: server/reverse-geocoding/requirements.txt
	$(PYTHON) -m venv $(@D)
	$(@D)/bin/pip install --quiet --disable-pip-version-check -r server/reverse-geocoding/requirements.txt
	touch $@

test-python: $(VENV)/ingest/.ok $(VENV)/api/.ok $(VENV)/reverse-geocoding/.ok ## Python services, Pi API, Jetson codec and tools
	cd devices/pi-gps-api && $(PYTHON) -m unittest discover -s tests
	cd devices/jetson-vision && sh build.sh && $(PYTHON) -m unittest discover -s tests
	cd server/ingest && "$(ROOT)/$(VENV)/ingest/bin/python" -m unittest discover -s tests
	cd server/api && env -u ARGOS_TEST_ADMIN_DSN PYTHONPATH=.:../ingest "$(ROOT)/$(VENV)/api/bin/python" -m unittest discover -s tests
	cd server/reverse-geocoding && "$(ROOT)/$(VENV)/reverse-geocoding/bin/python" -m unittest discover -s tests
	cd server/light && $(PYTHON) -m unittest discover -s tests
	cd tools/argosctl && $(PYTHON) -m unittest discover -s tests
	cd tools/sensor-sim && $(PYTHON) -m unittest discover -s tests
	cd tools/ble && $(PYTHON) -m unittest test_device_links

test-web: ## Web app: unit tests, lint, production build
	cd apps/web && npm ci --no-audit --no-fund && npm test && npm run lint && npm run build

test-osrm: ## OSRM fixture generator tests (no map data needed)
	cd server/osrm && node --test tests/fixture.test.mjs

ios: ## Build the iPhone app for the simulator (macOS with Xcode)
	@test -n "$(IOS_SIMULATOR)" || { echo "No iPhone simulator found; set IOS_SIMULATOR=<udid>." >&2; exit 1; }
	cd apps/ios && xcodebuild -project Argos.xcodeproj -scheme Argos \
		-destination 'platform=iOS Simulator,id=$(IOS_SIMULATOR)' \
		-derivedDataPath "$(ROOT)/build/ios" build CODE_SIGNING_ALLOWED=NO

check-links: ## Every relative link and heading anchor in the Markdown files
	$(PYTHON) tools/check-links.py

clean: ## Remove build/ (virtual environments, packages, iOS build)
	rm -rf build
