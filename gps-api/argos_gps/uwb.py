"""Read the recorder's last committed UWB range without opening its serial port."""
from contextlib import closing
import math
import re
import sqlite3
import time
from pathlib import Path

# Recorder commits at most every five seconds. Allow one poll/network interval.
MAX_AGE_S = 8


def range_snapshot(database, peer, wall_clock=time.time, monotonic_clock=time.monotonic):
    empty = dict(status='unavailable', distance_m=None, sample_age_s=None)
    if not database or not isinstance(peer, str) or not re.fullmatch('[0-9A-Fa-f]{4}', peer):
        return empty
    try:
        path = Path(database).expanduser().resolve()
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=.15)) as db:
            row = db.execute('SELECT distance_m, received_at_ms, monotonic_ms FROM uwb_range '
                             'WHERE peer_address=? ORDER BY rowid DESC LIMIT 1', (peer.upper(),)).fetchone()
        if row is None:
            return dict(empty, status='waiting')
        distance, received, monotonic = row
        if not all(type(x) in (int, float) and math.isfinite(x) for x in row) or distance < 0:
            return empty
        wall_age = wall_clock() - received / 1000
        monotonic_age = monotonic_clock() - monotonic / 1000
        # Both clocks are local to this Pi. Wall time excludes previous boots;
        # monotonic time prevents a clock adjustment making old samples fresh.
        if not 0 <= wall_age <= MAX_AGE_S or not 0 <= monotonic_age <= MAX_AGE_S:
            return dict(empty, status='stale')
        return dict(status='live', distance_m=distance, sample_age_s=max(wall_age, monotonic_age))
    except (OSError, ValueError, TypeError, sqlite3.Error):
        return empty
