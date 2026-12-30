"""Bicycle directions for the web planner, using the Mac's private OSRM graph."""
from contextlib import suppress
import http.client
from itertools import pairwise
import json
import math
import os
import re
import socket
import threading
import time
from urllib.parse import urlsplit


DEFAULT_OSRM_URL = 'http://host.docker.internal:15000'
LOCAL_HOSTS = {'host.docker.internal', 'localhost', '127.0.0.1', '::1'}
TIMEOUT_SECONDS = 10
MAX_OSRM_BYTES = 8_000_000
MAX_ROUTE_BYTES = 4_000_000
SNAP_METRES = 200
# OSRM can trim a sub-metre edge from a full overview near a waypoint.
VERTEX_TOLERANCE_M = 2
FIELDS = ('origin_lon', 'origin_lat', 'destination_lon', 'destination_lat')


class InvalidCoordinates(ValueError):
    """Missing, repeated, unknown or invalid query parameters."""


class NoRoute(RuntimeError):
    """The two points have no usable bicycle route on this graph."""


class RoutingUnavailable(RuntimeError):
    """Configuration, transport or OSRM response failure."""


def _coordinates(args):
    """Read a Flask query in OSRM longitude, latitude order."""
    if set(args) != set(FIELDS):
        raise InvalidCoordinates
    numbers = []
    for field in FIELDS:
        values = args.getlist(field)
        if len(values) != 1 or not isinstance(values[0], str) or len(values[0]) > 32:
            raise InvalidCoordinates
        raw = values[0].strip()
        if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', raw):
            raise InvalidCoordinates
        value = float(raw)
        if abs(value) > (90 if field.endswith('_lat') else 180):
            raise InvalidCoordinates
        numbers.append(value)
    points = (numbers[:2], numbers[2:])
    # Coarse country envelope. The graph and the snap radius decide actual coverage.
    if points[0] == points[1] or any(not (124 <= lon <= 132 and 32 <= lat <= 39) for lon, lat in points):
        raise NoRoute
    return points


def _request(coordinates):
    """Contact only the local engine, without redirects, proxies or caller headers."""
    coordinates = ';'.join(f'{lon:.7f},{lat:.7f}' for lon, lat in coordinates)
    path = (f'/route/v1/bike/{coordinates}?overview=full&geometries=geojson&steps=true'
            f'&alternatives=false&generate_hints=false&radiuses={SNAP_METRES};{SNAP_METRES}')
    connection = timer = None
    try:
        target = urlsplit(os.environ.get('ARGOS_OSRM_URL', DEFAULT_OSRM_URL))
        if (target.scheme != 'http' or target.hostname not in LOCAL_HOSTS or target.port == 0
                or target.username is not None or target.path not in ('', '/') or target.query or target.fragment):
            raise RoutingUnavailable
        connection = http.client.HTTPConnection(target.hostname, target.port, timeout=TIMEOUT_SECONDS)
        deadline = time.monotonic() + TIMEOUT_SECONDS
        connection.connect()
        transport = connection.sock

        def expire():
            # A socket timeout alone resets each time a slow server sends more data.
            with suppress(OSError):
                transport.shutdown(socket.SHUT_RDWR)

        timer = threading.Timer(deadline - time.monotonic(), expire)
        timer.daemon = True
        timer.start()
        connection.request('GET', path, headers={'Accept': 'application/json', 'Connection': 'close'})
        with connection.getresponse() as response:
            if response.status not in (200, 400):
                raise RoutingUnavailable
            header = response.getheader('Content-Length')
            length = int(header) if header is not None else None
            if length is not None and not 0 <= length <= MAX_OSRM_BYTES:
                raise RoutingUnavailable
            body = response.read(MAX_OSRM_BYTES + 1)
            if (time.monotonic() >= deadline or len(body) > MAX_OSRM_BYTES
                    or (length is not None and len(body) != length)):
                raise RoutingUnavailable
            data = json.loads(body)
            if isinstance(data, dict) and data.get('code') in ('NoRoute', 'NoSegment'):
                raise NoRoute
            if response.status != 200 or not isinstance(data, dict) or data.get('code') != 'Ok':
                raise RoutingUnavailable
            return data
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise RoutingUnavailable from None
    finally:
        if timer is not None:
            timer.cancel()
        if connection is not None:
            connection.close()


def _number(value, maximum=1e9):
    if type(value) not in (int, float) or not 0 <= value <= maximum:
        raise RoutingUnavailable
    return value


def _location(point):
    if (not isinstance(point, list) or len(point) != 2
            or any(type(n) not in (int, float) for n in point)
            or not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90)):
        raise RoutingUnavailable
    return point


def _step(step):
    if not isinstance(step, dict) or step.get('mode') not in ('cycling', 'pushing bike'):
        raise RoutingUnavailable
    turn = step.get('maneuver')
    if not isinstance(turn, dict) or not turn.get('type'):
        raise RoutingUnavailable
    name, kind, modifier = step.get('name', ''), turn['type'], turn.get('modifier', '')
    # The web proxy's length limit counts UTF-16 code units.
    if not all(isinstance(s, str) and len(s.encode('utf-16-le', 'surrogatepass')) <= 512 * 2
               for s in (name, kind, modifier)):
        raise RoutingUnavailable
    exit_number = turn.get('exit', 0)
    if type(exit_number) is not int or not 0 <= exit_number <= 5000:
        raise RoutingUnavailable
    return dict(name=name, type=kind, mode=step['mode'], modifier=modifier, exit=exit_number,
                bearing=_number(turn.get('bearing_after'), 359),
                distance_m=_number(step.get('distance')), location=_location(turn.get('location')))


def _metres(a, b):
    """Local distance along one edge of the Korea bicycle graph (lon, lat)."""
    east = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return 111195 * math.hypot(east, b[1] - a[1])


def _check_path(requested, result):
    """Reject a well-formed reply for a different trip or inconsistent directions."""
    line, steps = result['geometry']['coordinates'], result['steps']
    if steps[0]['type'] != 'depart' or steps[-1]['type'] != 'arrive':
        raise RoutingUnavailable
    for i in (0, -1):
        waypoint = result['waypoints'][i]
        if (_metres(requested[i], waypoint) > SNAP_METRES + VERTEX_TOLERANCE_M
                or _metres(waypoint, line[i]) > VERTEX_TOLERANCE_M
                or _metres(waypoint, steps[i]['location']) > VERTEX_TOLERANCE_M):
            raise RoutingUnavailable
    # A full overview contains the maneuver vertices in travel order. Several
    # instructions can refer to one vertex. Walk the line only once.
    index = 0
    for step in steps:
        while index < len(line) and _metres(step['location'], line[index]) > VERTEX_TOLERANCE_M:
            index += 1
        if index == len(line):
            raise RoutingUnavailable
    length = sum(_metres(a, b) for a, b in pairwise(line))
    # Allow for rounded geometry and edge lengths, especially on short trips.
    distance = result['distance_m']
    if length == 0 or abs(length - distance) > max(5, 0.1 * distance):
        raise RoutingUnavailable


def bicycle_route(args):
    """Return just the route and instructions accepted by the web planner."""
    requested = _coordinates(args)
    data = _request(requested)
    routes, waypoints = data.get('routes'), data.get('waypoints')
    if routes == []:
        raise NoRoute
    if (not isinstance(routes, list) or len(routes) != 1 or not isinstance(routes[0], dict)
            or not isinstance(waypoints, list) or len(waypoints) != 2):
        raise RoutingUnavailable
    snapped = []
    for waypoint in waypoints:
        if not isinstance(waypoint, dict):
            raise RoutingUnavailable
        if _number(waypoint.get('distance')) > SNAP_METRES:
            raise NoRoute
        snapped.append(_location(waypoint.get('location')))
    route = routes[0]
    distance = _number(route.get('distance'))
    if distance == 0:
        raise NoRoute
    geometry, legs = route.get('geometry'), route.get('legs')
    if (not isinstance(geometry, dict) or geometry.get('type') != 'LineString'
            or not isinstance(geometry.get('coordinates'), list)
            or not 2 <= len(geometry['coordinates']) <= 100_000
            or not isinstance(legs, list) or len(legs) != 1 or not isinstance(legs[0], dict)):
        raise RoutingUnavailable
    steps = legs[0].get('steps')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 5000:
        raise RoutingUnavailable
    result = dict(profile='bicycle', source='mac-osrm', distance_m=distance,
                  duration_s=_number(route.get('duration')), waypoints=snapped,
                  geometry=dict(type='LineString', coordinates=[_location(p) for p in geometry['coordinates']]),
                  steps=[_step(step) for step in steps])
    _check_path(requested, result)
    # Match the proxy's byte cap, including Flask's trailing newline.
    if len(json.dumps(result, separators=(',', ':'))) >= MAX_ROUTE_BYTES:
        raise RoutingUnavailable
    return result
