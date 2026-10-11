.DEFAULT_GOAL := help
OSRM_ENV_FILE ?= $(CURDIR)/.env
COMPOSE = docker compose --project-name argos-osrm --env-file "$(OSRM_ENV_FILE)" -f "$(CURDIR)/compose.yaml"

.PHONY: help up status logs snapshot-logs stop config verify verify-pis test-profile build-map install-tunnels backup-image restore-image
help:
	@printf '%s\n' 'make up             Start Mac OSRM and wait for health' 'make status         Show container status' 'make logs           Show the last 100 log lines' 'make stop           Stop Mac OSRM' 'make verify         Check Mac coverage, routes and matching' 'make verify-pis     Check the same API through both Pi tunnels' 'make test-profile   Test bicycle access rules on a tiny map' 'make build-map      Build the pinned map in data/build' 'make install-tunnels  Reinstall both OSRM SSH LaunchAgents' 'make backup-image   Save the pinned Docker image in artifacts/images' 'make restore-image  Load the saved image on a Mac with Docker'

up:
	$(COMPOSE) up -d --wait --wait-timeout 120

status:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs --tail 100

snapshot-logs:
	mkdir -p runtime/logs
	$(COMPOSE) logs --no-color --timestamps --tail 1000 > runtime/logs/osrm-container.log
	launchctl print "gui/$$(id -u)/com.argos.osrm-pi0805-tunnel" > runtime/logs/pi0805-launchctl.txt
	launchctl print "gui/$$(id -u)/com.argos.osrm-pi2304-tunnel" > runtime/logs/pi2304-launchctl.txt
	/usr/bin/log show --last 30m --style compact --predicate 'process == "ssh" AND (eventMessage CONTAINS "pi0805" OR eventMessage CONTAINS "pi2304")' > runtime/logs/tunnels-system.log

stop:
	$(COMPOSE) stop

config:
	$(COMPOSE) config --quiet

verify:
	node verify.mjs local 15000

verify-pis:
	node verify.mjs pi0805 15000
	node verify.mjs pi2304 15000

test-profile:
	bash test-profile.sh

build-map:
	bash build-korea.sh

install-tunnels:
	python3 install-tunnels.py --include-legacy-port --backup-dir "$(CURDIR)/runtime/backups/tunnels-$$(date -u +%Y%m%dT%H%M%SZ)"

backup-image:
	bash backup-image.sh

restore-image:
	cd artifacts/images && shasum -a 256 -c SHA256SUMS
	docker image load --input artifacts/images/argos-osrm-v26.10.0-arm64.tar.gz
	docker image inspect sha256:b8807dabbac0ab088ed1e358718a1bf374ecf88e49f3266eb65be9b203da1dc7 >/dev/null
