"""Short-lived web sensor readings. The Pi's direct iPhone feed remains independent."""
from threading import Lock
import time

from .devices import PI_BY_RIDER


# Sensor name, public unit, freshness limit in milliseconds.
SENSORS = {
    'gps': ('GPS', 'satellites', 5000),
    'uwb': ('UWB', 'm', 8000),
    'radar': ('Rear radar', 'targets', 2000),
    'lora': ('LoRa', None, 15000),
}
MAX_AGE = max(v[2] for v in SENSORS.values())
PHONE_SENSORS = ('uwb', 'radar', 'lora')
# Phone send times tolerate minor clock skew. GPS measurement times stay strict.
CLOCK_SKEW_MS = 250


def now_ms():
    return time.time_ns() // 1_000_000


def monotonic_ms():
    return time.monotonic_ns() // 1_000_000


def valid(user, data):
    """Allow just the phone's three validated summaries, never raw frames or location."""
    if (not isinstance(data, dict) or user not in PI_BY_RIDER or data.get('device') != PI_BY_RIDER[user]
            or set(data) - {'device', 'sent_at_ms', *PHONE_SENSORS}
            or type(data.get('sent_at_ms')) is not int
            or not -CLOCK_SKEW_MS <= now_ms() - data['sent_at_ms'] < MAX_AGE):
        return False
    for kind in PHONE_SENSORS:
        item = data.get(kind)
        if item is None:
            continue
        if (not isinstance(item, dict) or type(item.get('age_ms')) is not int
                or not 0 <= item['age_ms'] < SENSORS[kind][2]):
            return False
        if kind == 'uwb':
            distance = item.get('distance_m')
            if set(item) != {'age_ms', 'distance_m'} or type(distance) not in (int, float) or not 0 <= distance <= 500:
                return False
        elif kind == 'radar':
            count = item.get('targets')
            if set(item) != {'age_ms', 'targets'} or type(count) is not int or not 0 <= count <= 10:
                return False
        elif set(item) != {'age_ms'}:
            return False
    return True


class Latest:
    """One in-memory snapshot per rider. A delayed packet cannot restore a cleared reading."""

    def __init__(self):
        self._lock = Lock()
        self._readings = {}

    def accept(self, user, data):
        if not valid(user, data):
            return False
        with self._lock:
            # Order by the sender's clock, but never let clock skew add lifetime.
            sent = data['sent_at_ms']
            now = now_ms()
            previous = self._readings.get(user)
            # An entry from before a server clock correction can be beyond
            # the allowed skew. Do not wait for a browser read to evict it.
            if previous and sent <= previous[0] <= now + CLOCK_SKEW_MS:
                return False
            # Translate the phone's send time to a monotonic origin, including
            # transit before receipt. A fast phone gets no extra lifetime.
            origin = monotonic_ms() - max(0, now - sent)
            self._readings[user] = (sent, dict(data, sent_at_ms=min(sent, now)), origin)
        return True

    def get(self, user):
        """Return a snapshot with each reading's age at the time of this read."""
        with self._lock:
            reading = self._readings.get(user)
            if not reading:
                return None
            sent, data, origin = reading
            elapsed = now_ms() - data['sent_at_ms']
            tick = monotonic_ms()
            # Wall time can advance faster during sleep or a clock correction.
            # Keep the greatest observed age even if the clock later rolls back.
            origin = min(origin, tick - elapsed)
            age = tick - origin
            if elapsed < 0 or age >= MAX_AGE:
                del self._readings[user]
                return None
            self._readings[user] = (sent, data, origin)
            current = data.copy()
            for kind in PHONE_SENSORS:
                if item := data.get(kind):
                    current[kind] = dict(item, age_ms=item['age_ms'] + age)
            return current


def _reading(kind, age=None, value=None, status='Live'):
    name, unit, limit = SENSORS[kind]
    current = age is not None and 0 <= age < limit
    return dict(id=kind, name=name, unit=unit, available=current, age_ms=age,
                stale_after_ms=limit, value=value if current else None,
                status=status if current else 'No recent reading')


def _gps(row, now):
    if row['batch_id'] is None:
        return _reading('gps')
    sats = row['satellites_used']
    if type(sats) is not int or sats < 0:
        return _reading('gps')
    times = [row['received_at']]
    fixed = (row['fix_quality'] or 0) > 0
    if row['recorded_at'] is not None:
        times.append(row['recorded_at'])
    elif fixed:
        return _reading('gps')
    ages = [now - int(stamp.timestamp() * 1000) for stamp in times]
    if min(ages) < 0:
        return _reading('gps')
    fixed = fixed and row['latitude_deg'] is not None and row['longitude_deg'] is not None
    return _reading('gps', max(ages), sats, 'Fix acquired' if fixed else 'Waiting for satellites')


def panel(rider, row, snapshot):
    """Use GPS from PostgreSQL even when phone sharing is off or the broker is down."""
    now = now_ms()
    readings = [_gps(row, now)]
    for kind in PHONE_SENSORS:
        item = snapshot.get(kind) if snapshot else None
        if not item or snapshot['sent_at_ms'] > now:
            readings.append(_reading(kind))
            continue
        age = item['age_ms']
        if kind == 'lora':
            status = 'Position sent' if rider['user_id'] == 1 else 'Packet received'
            readings.append(_reading(kind, age, status=status))
        else:
            value = item['distance_m'] if kind == 'uwb' else item['targets']
            readings.append(_reading(kind, age, value))
    return dict(device=rider['userpi'], observed_at_ms=now, sensors=readings)
