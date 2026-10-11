.DEFAULT_GOAL := help
OSRM_ENV_FILE ?= $(CURDIR)/.env
COMPOSE = docker compose --project-name argos-osrm --env-file "$(OSRM_ENV_FILE)" -f "$(CURDIR)/compose.yaml"

.PHONY: help up status logs snapshot-logs stop config verify test-profile build-map backup-image restore-image
help:
	@printf '%s\n' 'make up             Start Mac OSRM and wait for health' 'make status         Show container status' 'make logs           Show the last 100 log lines' 'make stop           Stop Mac OSRM' 'make verify         Check Mac coverage, routes and matching' 'make test-profile   Test bicycle access rules on a tiny map' 'make build-map      Build the pinned map in data/build' 'make backup-image   Save the pinned Docker image in artifacts/images' 'make restore-image  Load the saved image on a Mac with Docker'

up:
	$(COMPOSE) up -d --wait --wait-timeout 120

status:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs --tail 100

snapshot-logs:
	mkdir -p runtime/logs
	$(COMPOSE) logs --no-color --timestamps --tail 1000 > runtime/logs/osrm-container.log

stop:
	$(COMPOSE) stop

config:
	$(COMPOSE) config --quiet

verify:
	node verify.mjs local 15000

test-profile:
	bash test-profile.sh

build-map:
	bash build-korea.sh

backup-image:
	bash backup-image.sh

restore-image:
	cd artifacts/images && shasum -a 256 -c SHA256SUMS
	docker image load --input artifacts/images/argos-osrm-v26.10.0-arm64.tar.gz
	docker image inspect sha256:b8807dabbac0ab088ed1e358718a1bf374ecf88e49f3266eb65be9b203da1dc7 >/dev/null
