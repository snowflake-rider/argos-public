"""Where the other rider is, for the phone to speak: side, gap and speeds from GPS."""
from datetime import timedelta
import math


FRESH_SECONDS = 15
# The caller's direction of travel is taken from where they were this long ago.
HEADING_SECONDS = 20
COMPASS = ('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW')
WHERE = {'ahead': '앞쪽', 'behind': '뒤쪽', 'beside': '옆쪽', 'N': '북쪽', 'NE': '북동쪽', 'E': '동쪽',
         'SE': '남동쪽', 'S': '남쪽', 'SW': '남서쪽', 'W': '서쪽', 'NW': '북서쪽'}


def offset_m(a, b):
    """East and north metres from a to b; flat-earth is fine at riding distances."""
    north = (b['lat'] - a['lat']) * 110540
    east = math.remainder(b['lon'] - a['lon'], 360) * 111320 * math.cos(math.radians(a['lat']))
    return east, north


def at(rows, time, source=None):
    """Compare movement only within one receiver stream, including its boot ID."""
    for row in reversed(rows):
        if row['t'] > time:
            continue
        if source is None or (row.get('device') == source.get('device')
                              and row.get('source_session_id') == source.get('source_session_id')):
            return row
    return None


def speed(now, before):
    value = now['speed_kmh']
    if value is not None and math.isfinite(value) and value >= 0:
        return round(value)
    seconds = (now['t'] - before['t']).total_seconds() if before else 0
    return round(math.hypot(*offset_m(before, now)) / seconds * 3.6) if seconds > 0 else None


def facts(mine, theirs, now, uwb_m=None):
    """The other rider relative to the caller, or None unless both have a fresh fix."""
    me, other = at(mine, now), at(theirs, now)
    if not me or not other or min(me['t'], other['t']) < now - timedelta(seconds=FRESH_SECONDS):
        return None
    earlier = now - timedelta(seconds=HEADING_SECONDS)
    me_before, other_before = at(mine, earlier, me), at(theirs, earlier, other)
    east, north = offset_m(me, other)
    gap = math.hypot(east, north)
    # While the caller is moving the other rider is ahead or behind; otherwise a compass side.
    where = COMPASS[round(math.degrees(math.atan2(east, north)) / 45) % 8]
    if me_before:
        moved_east, moved_north = offset_m(me_before, me)
        moved = math.hypot(moved_east, moved_north)
        if moved >= 5:
            along = (east * moved_east + north * moved_north) / moved
            where = 'beside' if abs(along) < max(5, gap / 2) else 'ahead' if along > 0 else 'behind'
    return dict(gap_m=round(uwb_m if uwb_m is not None else gap), where=where,
                my_speed_kmh=speed(me, me_before), other_speed_kmh=speed(other, other_before))


def line(other, found):
    """The Korean sentence the phone speaks."""
    gap = found['gap_m']
    distance = f'{gap}미터' if gap < 1000 else f'{gap / 1000:.1f}킬로미터'
    text = f'{other}, {WHERE[found["where"]]} {distance}'
    if found['other_speed_kmh'] is not None:
        text += f', 시속 {found["other_speed_kmh"]}킬로미터'
    text += '.'
    if found['my_speed_kmh'] is not None:
        text += f' 나는 시속 {found["my_speed_kmh"]}킬로미터.'
    return text
