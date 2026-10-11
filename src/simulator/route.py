"""Cached, source-backed bicycle route; replay table has exactly lat and lon."""
import json
import math
from pathlib import Path
import sqlite3
from contextlib import closing
from datetime import datetime

SCENARIO = Path(__file__).parent / 'scenarios/jamsil.json'
EARTH_M = 6371000


def distance(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2)**2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2)**2
    return 2 * EARTH_M * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dl = math.radians(b[1] - a[1])
    return math.degrees(math.atan2(math.sin(dl) * math.cos(p2),
        math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) % 360


def resample(polyline, spacing):
    """Keep exact endpoints; intermediate samples follow cumulative path distance."""
    result = [polyline[0]]
    walked, next_at = 0.0, spacing
    for a, b in zip(polyline, polyline[1:]):
        length = distance(a, b)
        while length > 0 and next_at <= walked + length:
            f = (next_at - walked) / length
            result.append([a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])])
            next_at += spacing
        walked += length
    if distance(result[-1], polyline[-1]) > 0.001:
        result.append(polyline[-1])
    return result, walked


def make_route(hz=1.0, speed_kmh=18.0, stop_seconds=15):
    if not (math.isfinite(hz) and 1 <= hz <= 10 and math.isfinite(speed_kmh)
            and 1 <= speed_kmh <= 50 and 0 <= stop_seconds <= 300):
        raise ValueError('Use frequency 1–10 Hz, speed 1–50 km/h, stop 0–300 seconds.')
    meta = json.loads(SCENARIO.read_text())
    origin = [meta['origin']['lat'], meta['origin']['lon']]
    stop = [meta['stop']['lat'], meta['stop']['lon']]
    out, out_m = resample([origin] + meta['legs'][0]['points'] + [stop], speed_kmh / 3.6 / hz)
    back, back_m = resample([stop] + meta['legs'][1]['points'] + [origin], speed_kmh / 3.6 / hz)
    stop_index = len(out) - 1
    dwell = round(stop_seconds * hz)
    points = out + [stop] * dwell + back[1:]
    return points, {**meta, 'hz': hz, 'speed_kmh': speed_kmh, 'stop_seconds': stop_seconds,
                    'stop_index': stop_index, 'resume_index': stop_index + dwell,
                    'point_count': len(points), 'distance_m': out_m + back_m,
                    'duration_seconds': (len(points) - 1) / hz}


def seed_database(path, points):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS gps_sim '
                   '(lat REAL NOT NULL CHECK(lat BETWEEN -90 AND 90), '
                   'lon REAL NOT NULL CHECK(lon BETWEEN -180 AND 180))')
        columns = [row[1] for row in db.execute('PRAGMA table_info(gps_sim)')]
        if columns != ['lat', 'lon']:
            raise ValueError('gps_sim must contain exactly lat and lon columns')
        db.execute('DELETE FROM gps_sim')
        db.executemany('INSERT INTO gps_sim(lat, lon) VALUES (?, ?)', points)


def load_database(path):
    # Query rowid to retain insertion order without adding a third table column.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        return [list(row) for row in db.execute('SELECT lat, lon FROM gps_sim ORDER BY rowid')]


def sentence(body):
    checksum = 0
    for byte in body.encode('ascii'):
        checksum ^= byte
    return f'${body}*{checksum:02X}\r\n'


def coordinate(value, latitude):
    absolute = abs(value)
    degrees = int(absolute)
    text = f'{degrees:0{2 if latitude else 3}d}{(absolute-degrees)*60:09.6f}'
    return text, ('N' if value >= 0 else 'S') if latitude else ('E' if value >= 0 else 'W')


def nmea(point, previous, stamp: datetime, hz):
    lat, ns = coordinate(point[0], True)
    lon, ew = coordinate(point[1], False)
    speed = distance(previous, point) * hz * 3.6 if previous else 0
    course = bearing(previous, point) if previous and speed > 0 else 0
    utc = stamp.strftime('%H%M%S.') + f'{stamp.microsecond // 1000:03d}'
    date = stamp.strftime('%d%m%y')
    rmc = f'GNRMC,{utc},A,{lat},{ns},{lon},{ew},{speed/1.852:.3f},{course:.3f},{date},,,A'
    gga = f'GNGGA,{utc},{lat},{ns},{lon},{ew},1,12,0.8,20.0,M,0.0,M,,'
    return (sentence(rmc) + sentence(gga)).encode('ascii')


def gpsd_reports(point, previous, stamp: datetime, hz):
    """Synthetic GPSD JSON for exercising the production C/libgps reader."""
    speed = distance(previous, point) * hz if previous else 0
    tpv = {'class': 'TPV', 'device': '/dev/simulator', 'mode': 3, 'status': 8,
           'time': stamp.isoformat().replace('+00:00', 'Z'),
           'lat': point[0], 'lon': point[1], 'altMSL': 20.0, 'speed': speed,
           'track': bearing(previous, point) if previous and speed > 0 else 0}
    sky = {'class': 'SKY', 'device': '/dev/simulator', 'hdop': 0.8, 'nSat': 12,
           'satellites': [{'PRN': n, 'used': True} for n in range(1, 13)]}
    return ''.join(json.dumps(report, separators=(',', ':')) + '\n'
                   for report in (tpv, sky)).encode('ascii')
