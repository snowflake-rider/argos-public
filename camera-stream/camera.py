#!/usr/bin/env python3
"""Compatibility entry point for the explicitly enabled legacy NATS experiment."""
import runpy
import sys
from features import require_legacy_nats

if __name__ == '__main__':
    try:
        require_legacy_nats()
    except RuntimeError as error:
        print(f'Error: {error}', file=sys.stderr)
        sys.exit(2)
    runpy.run_module('camera_nats', run_name='__main__')
