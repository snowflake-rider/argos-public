"""Read the existing loopback radar receiver through the authenticated Pi API."""
import json
from urllib.request import urlopen


class RadarUnavailable(Exception):
    pass


def rear_radar_snapshot():
    try:
        # Fixed local destination. Never forward the caller's bearer token.
        with urlopen('http://127.0.0.1:8768/v1/rear-radar', timeout=1) as response:
            data = response.read(16385)
        if len(data) > 16384:
            raise ValueError('oversized radar response')
        value = json.loads(data)
        if not isinstance(value, dict) or value.get('schema_version') != 1 or value.get('source') != 'rear-radar':
            raise ValueError('unexpected radar response')
        return value
    except (OSError, ValueError) as error:
        raise RadarUnavailable('rear radar service unavailable') from error
