"""Explicit opt-in for the preserved Python NATS experiment."""
import os

def require_legacy_nats():
    if os.environ.get('ARGOS_ENABLE_LEGACY_NATS') != '1':
        raise RuntimeError('Legacy NATS is disabled. Set ARGOS_ENABLE_LEGACY_NATS=1 to opt in. '
                           'For LocalCloud use build/argos-camera (see README.md).')
