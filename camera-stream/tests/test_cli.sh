#!/bin/sh
set -eu
binary=$1
expect_usage_error() {
    status=0
    "$binary" "$@" >/dev/null 2>&1 || status=$?
    if [ "$status" -ne 2 ]; then
        printf 'Expected usage error for %s, got %s\n' "$*" "$status" >&2
        exit 1
    fi
}
expect_usage_error --transport localcloud --check
expect_usage_error --transport nats --check
expect_usage_error --nats-url nats://127.0.0.1:14223 --check
expect_usage_error --transport unknown --check
printf 'PASS: retired transports and broker options are rejected before connecting\n'
