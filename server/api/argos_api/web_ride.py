"""The web recorder is a view of the native ride, including iOS pauses.

Page by arrival ID so a late fix or road match appears on the next poll.
The rider lock serializes the writers of that rider's points and transitions.
"""
from datetime import datetime, timedelta, timezone
import re

from .history import MAX_MATCH_GAP
from .sessions import milliseconds, session_json
from .store import STALE_AFTER_SECONDS


PAGE_SIZE = 500
MAX_ID = 2**63 - 1


def summary(row):
    if row is None:
        return None
    result = session_json(row)
    if result['status'] == 'finished':
        result['status'] = 'saved'
    result.pop('paused_at_ms')
    end = row['stopped_at'] or row['paused_at'] or datetime.now(timezone.utc)
    elapsed = end - row['started_at']
    for pause in row['pauses']:
        elapsed -= pause.upper - pause.lower
    result['elapsed_s'] = max(0, elapsed.total_seconds())
    return result


def validate_cursor(value):
    """The last point plus the position within a potentially split match."""
    if isinstance(value, list) and len(value) == 5:
        ride, revision, after, segment, index = value
        if (isinstance(ride, str) and 0 < len(ride) <= 512
                and type(revision) is int and 0 <= revision <= 2147483647
                and type(after) is int and 0 <= after <= MAX_ID
                and isinstance(segment, str) and re.fullmatch(r'(?:[0-9]{1,19}:[0-9]{1,19})?', segment)
                and type(index) is int and 0 <= index <= 20000):
            return value
    raise ValueError('Invalid ride cursor.')


def _pair(row):
    first, second = row['a'], row['b']
    if (type(first) is int and type(second) is int and 0 < first < second <= MAX_ID):
        return first, second
    return None


def _endpoints(conn, ride, rows):
    """Validate matched endpoints even if they arrived on an earlier page."""
    ids = {key for p in rows if not p['is_raw'] for key in (_pair(p) or ())}
    if not ids:
        return {}
    points = conn.execute(
        """SELECT point_id, point_time, source_session_id
           FROM app.gps_points
           WHERE session_id=%s AND user_id=%s AND device=%s AND is_raw
             AND point_id=ANY(%s::bigint[]) AND fix_quality>0
             AND point_time IS NOT NULL AND lat IS NOT NULL
             AND point_time < received_at + %s * interval '1 second'
             AND details->>'synthetic' IS DISTINCT FROM 'true'""",
        (ride['session_id'], ride['user_id'], ride['device'], list(ids), STALE_AFTER_SECONDS)).fetchall()
    return {p['point_id']: p for p in points}


def _segment(row, endpoints, pauses):
    pair = _pair(row)
    if not pair or not all(i in endpoints for i in pair):
        return None
    a, b = (endpoints[key] for key in pair)
    if a['source_session_id'] != row['source_session_id'] or b['source_session_id'] != row['source_session_id']:
        return None
    start, end = a['point_time'], b['point_time']
    if start >= end or end - start > MAX_MATCH_GAP or any(p.lower < end and p.upper > start for p in pauses):
        return None
    # Older matches rounded endpoints to the nearest millisecond.
    if not start - timedelta(milliseconds=1) <= row['point_time'] <= end + timedelta(milliseconds=1):
        return None
    return f'{pair[0]}:{pair[1]}'


def page(sessions, rider, cursor):
    user = rider['user_id']
    with sessions.store.connection(write=True) as conn:
        ride = sessions.latest_locked(conn, user)
        result = dict(device=rider['userpi'], ride=summary(ride), raw=[], matched=[],
                      more=False, reset=True, cursor='', window_start_ms=0)
        if ride is None:
            return result
        identity = [ride['session_id'], ride['revision']]
        result['window_start_ms'] = milliseconds(ride['started_at'])
        result['reset'] = cursor is None or cursor[:2] != identity
        after, previous, index = (0, '', 0) if result['reset'] else cursor[2:]
        rows = conn.execute(
            """SELECT point_id, point_time, source_session_id, lat, lon, is_raw,
                      details->'after_row' AS a, details->'before_row' AS b
               FROM app.gps_points
               WHERE session_id=%s AND user_id=%s AND device=%s AND point_id>%s
                 AND point_time IS NOT NULL AND lat IS NOT NULL
                 -- A fixed receipt-based cutoff keeps arrival pagination stable.
                 AND point_time < received_at + %s * interval '1 second'
                 AND (NOT is_raw OR fix_quality>0)
                 AND details->>'synthetic' IS DISTINCT FROM 'true'
               ORDER BY point_id LIMIT %s""",
            (ride['session_id'], user, ride['device'], after, STALE_AFTER_SECONDS, PAGE_SIZE+1)).fetchall()
        result['more'] = len(rows) > PAGE_SIZE
        rows = rows[:PAGE_SIZE]
        endpoints = _endpoints(conn, ride, rows)
    for row in rows:
        after = row['point_id']
        point = dict(id=str(after), lat=row['lat'], lng=row['lon'],
                     recorded_at_ms=milliseconds(row['point_time']))
        if row['is_raw']:
            result['raw'].append(point)
            continue
        segment = _segment(row, endpoints, ride['pauses'])
        if segment is None:
            continue
        index = index + 1 if segment == previous else 0
        previous = segment
        result['matched'].append(dict(point, segment=segment, index=index, inferred=True))
    result['cursor'] = [*identity, after, previous, index]
    return result
