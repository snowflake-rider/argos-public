"""Synthetic OSRM replies and a disposable loopback server. No country graph needed."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import unittest
from unittest.mock import patch

from werkzeug.datastructures import MultiDict

from argos_api import routing


QUERY = dict(origin_lat='37.650984', origin_lon='126.770795',
             destination_lat='37.657503', destination_lon='126.766874')
POINTS = [[126.770795, 37.650984], [126.770795, 37.655], [126.770795, 37.657503], [126.766874, 37.657503]]


def reply():
    def step(index, kind, name, bearing, distance, mode='cycling', **turn):
        return dict(name=name, mode=mode, distance=distance, intersections=['private'],
                    maneuver=dict(type=kind, location=POINTS[index], bearing_after=bearing, **turn))

    steps = [step(0, 'depart', '자전거길', 0, 440),
             step(1, 'roundabout', 'North Road', 5, 230, exit=2),
             step(2, 'turn', 'Lake Road', 270, 345.5, mode='pushing bike', modifier='left'),
             step(3, 'arrive', '', 0, 0)]
    return dict(code='Ok', waypoints=[dict(location=p, distance=2, hint='private') for p in (POINTS[0], POINTS[-1])],
                routes=[dict(geometry=dict(type='LineString', coordinates=POINTS, metadata='private'),
                             legs=[dict(steps=steps)], distance=1015.5, duration=263)])


@contextmanager
def engine(body, status=200, *, stall=False):
    """Serve one OSRM fixture, recording the requests that actually reach it."""
    requests = []
    ready = threading.Event()
    payload = body if isinstance(body, bytes) else json.dumps(body).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers))
            self.send_response(status)
            self.send_header('Content-Length', str(len(payload)))
            if status == 302:
                self.send_header('Location', '/redirected')
            self.end_headers()
            if stall:
                ready.wait(timeout=2)
                return
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, ARGOS_OSRM_URL=f'http://127.0.0.1:{server.server_port}/'):
                yield requests
        finally:
            ready.set()
            server.shutdown()
            thread.join(timeout=1)


class RoutingTests(unittest.TestCase):
    def test_geojson_and_turns_follow_the_web_contract(self):
        with engine(reply()) as requests:
            result = routing.bicycle_route(MultiDict(QUERY))
        [(path, headers)] = requests
        self.assertTrue(path.startswith('/route/v1/bike/126.7707950,37.6509840;126.7668740,37.6575030?'))
        for option in ('steps=true', 'overview=full', 'geometries=geojson', 'radiuses=200;200'):
            self.assertIn(option, path)
        self.assertNotIn('Authorization', headers)
        self.assertEqual((result['profile'], result['source']), ('bicycle', 'mac-osrm'))
        self.assertEqual((result['distance_m'], result['duration_s']), (1015.5, 263))
        self.assertEqual(result['waypoints'], [POINTS[0], POINTS[-1]])
        self.assertEqual(result['geometry'], dict(type='LineString', coordinates=POINTS))
        self.assertNotIn('private', json.dumps(result))
        start, circle, turn, end = result['steps']
        self.assertEqual((start['name'], start['modifier'], start['type']), ('자전거길', '', 'depart'))
        self.assertEqual((circle['type'], circle['exit']), ('roundabout', 2))
        self.assertEqual([step['mode'] for step in result['steps']],
                         ['cycling', 'cycling', 'pushing bike', 'cycling'])
        self.assertEqual(turn, dict(type='turn', mode='pushing bike', name='Lake Road', modifier='left', exit=0,
                                    bearing=270, distance_m=345.5, location=POINTS[2]))
        self.assertEqual((end['type'], end['distance_m']), ('arrive', 0))

    def test_invalid_coordinates_never_reach_the_engine(self):
        with patch.object(routing, '_request') as request:
            for fields in ({}, dict(QUERY, url='https://example.invalid'), dict(QUERY, destination_lon='181'),
                           *(dict(QUERY, origin_lat=x) for x in
                             ('', 'nan', 'inf', '1e500', '-91', '1_2', '1' * 33, ['37', '37']))):
                with self.subTest(fields=fields), self.assertRaises(routing.InvalidCoordinates):
                    routing.bicycle_route(MultiDict(fields))
            for lat, lon in [('48.85', '2.35'), (QUERY['origin_lat'], QUERY['origin_lon'])]:
                with self.assertRaises(routing.NoRoute):
                    routing.bicycle_route(MultiDict(dict(QUERY, destination_lat=lat, destination_lon=lon)))
            request.assert_not_called()

    def test_no_route_or_segment_is_distinct_from_an_outage(self):
        for code in ('NoRoute', 'NoSegment'):
            with engine({'code': code, 'message': 'private'}, 400), self.assertRaises(routing.NoRoute):
                routing.bicycle_route(MultiDict(QUERY))
        far, same = reply(), reply()
        far['waypoints'][0]['distance'] = 201
        same['routes'][0]['distance'] = 0
        for data in (far, same, {'code': 'Ok', 'routes': []}):
            with patch.object(routing, '_request', return_value=data), self.assertRaises(routing.NoRoute):
                routing.bicycle_route(MultiDict(QUERY))

    def test_turns_and_geometry_must_describe_the_requested_trip(self):
        wrong = [127.1, 38.1]
        for case in ('waypoint', 'start', 'end', 'detour', 'off_route_turn', 'reversed_turns',
                     'wrong_trip', 'missing_arrival', 'invented_distance'):
            data = reply()
            route = data['routes'][0]
            route['geometry']['coordinates'] = path = POINTS.copy()
            steps = route['legs'][0]['steps']
            query = MultiDict(QUERY)
            if case == 'waypoint':
                data['waypoints'][1]['location'] = wrong
            elif case == 'start':
                path[0] = wrong
            elif case == 'end':
                path[-1] = wrong
            elif case == 'detour':
                path.insert(2, wrong)
            elif case == 'off_route_turn':
                steps[1]['maneuver']['location'] = wrong
            elif case == 'reversed_turns':
                steps[1], steps[2] = steps[2], steps[1]
            elif case == 'wrong_trip':
                query['destination_lat'] = '38.1'
            elif case == 'missing_arrival':
                steps.pop()
            elif case == 'invented_distance':
                route['distance'] = 1000000
            with self.subTest(case=case), patch.object(routing, '_request', return_value=data), \
                    self.assertRaises(routing.RoutingUnavailable):
                routing.bicycle_route(query)

    def test_tiny_endpoint_rounding_and_repeated_turn_coordinates_are_supported(self):
        data = reply()
        route = data['routes'][0]
        route['geometry']['coordinates'] = [[POINTS[0][0], POINTS[0][1] + 0.000007], *POINTS[1:]]
        steps = route['legs'][0]['steps']
        steps.insert(1, dict(steps[1], distance=0))
        with patch.object(routing, '_request', return_value=data):
            result = routing.bicycle_route(MultiDict(QUERY))
        self.assertEqual(len(result['steps']), 5)

    def test_unusable_osrm_replies_are_rejected(self):
        for field, value in [('geometry', {}), ('distance', -1), ('duration', float('nan')),
                             ('legs', []), ('legs', [dict(steps=[])]),
                             ('geometry', dict(type='LineString', coordinates=[[127, 37], [900, 35]]))]:
            data = reply()
            data['routes'][0][field] = value
            with self.subTest(field=field), patch.object(routing, '_request', return_value=data), \
                    self.assertRaises(routing.RoutingUnavailable):
                routing.bicycle_route(MultiDict(QUERY))
        for changes in (dict(mode='ferry'), dict(name='x' * 513), dict(name='🚴' * 257),
                        dict(distance=True), dict(maneuver=None)):
            data = reply()
            data['routes'][0]['legs'][0]['steps'][0].update(changes)
            with self.subTest(changes=changes), patch.object(routing, '_request', return_value=data), \
                    self.assertRaises(routing.RoutingUnavailable):
                routing.bicycle_route(MultiDict(QUERY))

        for changes in (dict(exit=10**400), dict(bearing_after=360), dict(location=[False, 37])):
            data = reply()
            data['routes'][0]['legs'][0]['steps'][1]['maneuver'].update(changes)
            with self.subTest(field=next(iter(changes))), patch.object(routing, '_request', return_value=data), \
                    self.assertRaises(routing.RoutingUnavailable):
                routing.bicycle_route(MultiDict(QUERY))

    def test_redirects_engine_errors_and_size_limits(self):
        for status, body in [(302, reply()), (500, {'code': 'NoRoute'}), (400, {'code': 'InvalidQuery'}),
                             (200, b'not json'), (200, {'code': 'Unexpected'})]:
            with self.subTest(status=status), engine(body, status) as requests:
                with self.assertRaises(routing.RoutingUnavailable):
                    routing.bicycle_route(MultiDict(QUERY))
                self.assertEqual(len(requests), 1)
        for limit in ('MAX_OSRM_BYTES', 'MAX_ROUTE_BYTES'):
            with engine(reply()), patch.object(routing, limit, 100), self.assertRaises(routing.RoutingUnavailable):
                routing.bicycle_route(MultiDict(QUERY))

    def test_stalled_response_times_out(self):
        with engine(reply(), stall=True), patch.object(routing, 'TIMEOUT_SECONDS', 0.1):
            with self.assertRaises(routing.RoutingUnavailable):
                routing.bicycle_route(MultiDict(QUERY))

    def test_nonlocal_and_malformed_destinations_are_disabled(self):
        with patch.object(routing.http.client, 'HTTPConnection') as connect:
            for url in ('http://example.invalid', 'http://localhost:99999', 'http://user@localhost',
                        'http://localhost/path', 'http://localhost?redirect=1', 'file:///tmp/route'):
                with self.subTest(url=url), patch.dict(os.environ, ARGOS_OSRM_URL=url), \
                        self.assertRaises(routing.RoutingUnavailable):
                    routing.bicycle_route(MultiDict(QUERY))
            connect.assert_not_called()
