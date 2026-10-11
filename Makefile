.DEFAULT_GOAL := help
OSRM_ENV_FILE ?= $(HOME)/.config/argos/osrm/compose.env
COMPOSE = docker compose --project-name argos-osrm --env-file "$(OSRM_ENV_FILE)" -f "$(CURDIR)/compose.yaml"

.PHONY: help up status logs stop config verify verify-pis test-profile build-map install-tunnels
help:
	@printf '%s\n' 'make up             Start Mac OSRM and wait for health' 'make status         Show container status' 'make logs           Show the last 100 log lines' 'make stop           Stop Mac OSRM' 'make verify         Check Mac coverage, routes and matching' 'make verify-pis     Check the same API through both Pi tunnels' 'make test-profile   Test bicycle access rules on a tiny map' 'make build-map      Build the pinned South Korea map outside Dropbox' 'make install-tunnels  Reinstall both OSRM SSH LaunchAgents'

up:
	$(COMPOSE) up -d --wait --wait-timeout 120

status:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs --tail 100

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
	python3 install-tunnels.py --include-legacy-port --backup-dir "$(HOME)/.local/state/argos-osrm/backups/tunnels-$$(date -u +%Y%m%dT%H%M%SZ)"
