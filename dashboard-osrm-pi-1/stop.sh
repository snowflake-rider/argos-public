#!/usr/bin/env bash
set -euo pipefail
systemctl --user stop argos-osrm-browser.service argos-osrm-frontend.service
