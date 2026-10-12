"""Opt-in, short-lived GPS sharing between explicitly paired Tailscale Pis."""
import hmac
import json
import math
import socket
from datetime import datetime
import threading
import time
from pathlib import Path
from .uwb import range_snapshot
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Team:
    lease_seconds = 15

    def __init__(self, config=None, clock=time.monotonic):
        self.config, self.clock = config or {}, clock
        self.lock = threading.Lock()
        self.until = 0
        self.sequences = {}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    @classmethod
    def load(cls):
        path = Path.home()/'.config/argos-gps/team.json'
        return cls(json.loads(path.read_text()) if path.exists() else None)

    def authorized_peer(self, authorization):
        secret = self.config.get('peer_token')
        return bool(secret and hmac.compare_digest(authorization.encode(), ('Bearer '+secret).encode()))

    def enabled(self):
        with self.lock:
            return self.clock() < self.until

    def update(self, body):
        if not self.config:
            raise ValueError('Team pairing is not configured on this Pi')
        if (not isinstance(body, dict) or type(body.get('enabled')) is not bool
                or not isinstance(body.get('session'), str) or not 1 <= len(body['session']) <= 64
                or type(body.get('sequence')) is not int or not 0 <= body['sequence'] < 2**53):
            raise ValueError('invalid sharing request')
        with self.lock:
            session, sequence = body['session'], body['sequence']
            if sequence > self.sequences.get(session, -1):
                if session not in self.sequences and len(self.sequences) >= 128:
                    raise ValueError('too many sharing sessions; restart API')
                self.sequences[session] = sequence
                self.until = self.clock() + self.lease_seconds if body['enabled'] else 0
        return dict(enabled=self.enabled(), lease_seconds=self.lease_seconds)

    def position(self):
        result = dict(sharing=self.enabled(), position=None, sample_age_s=None)
        if not result['sharing']:
            return result
        state = gpsd_state()
        p, age = state.get('position'), state.get('sample_age_s')
        if (not state.get('stale', True) and state.get('fix_valid')
                and p and self.valid_position(p, age)):
            result.update(position=dict(lat=p['lat'], lon=p['lon']), sample_age_s=age)
        # A concurrent off must not publish a position fetched before it.
        if not self.enabled():
            return dict(sharing=False, position=None, sample_age_s=None)
        return result

    @staticmethod
    def valid_position(p, age):
        def finite(value):
            return type(value) in (int, float) and math.isfinite(value)
        return (isinstance(p, dict) and finite(age) and 0 <= age <= 3
                and finite(p.get('lat')) and -90 <= p['lat'] <= 90
                and finite(p.get('lon')) and -180 <= p['lon'] <= 180)

    def snapshot(self):
        result = dict(configured=bool(self.config), enabled=self.enabled(), members=[])
        if not self.config or not result['enabled']:
            return result
        member = dict(id=self.config['peer_id'], name=self.config['peer_name'],
                      status='unavailable', position=None, sample_age_s=None)
        started = self.clock()
        try:
            request = Request(self.config['peer_url']+'/v1/team/position',
                              headers={'Authorization': 'Bearer '+self.config['peer_token']})
            with self.opener.open(request, timeout=1) as response:
                raw = response.read(4097)
                if len(raw) > 4096:
                    raise ValueError('oversized response')
                peer = json.loads(raw)
            if peer.get('sharing') is True:
                member['status'] = 'waiting_for_gps'
                age = peer.get('sample_age_s')
                age = age + self.clock()-started if type(age) in (int, float) else None
                if self.valid_position(peer.get('position'), age):
                    member.update(status='live', position=peer['position'], sample_age_s=age)
            else:
                member['status'] = 'not_sharing'
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        member['uwb'] = range_snapshot(self.config.get('uwb_db'), self.config.get('peer_uwb_address'))
        result['enabled'] = self.enabled()
        if result['enabled']:
            result['members'] = [member]
        return result


def gpsd_fix(report, now):
    """Read only an unambiguous current fix; never infer a position from ranging."""
    empty = dict(stale=True, fix_valid=False, position=None, sample_age_s=None)
    if not isinstance(report, dict) or report.get('class') != 'POLL':
        return empty
    points = report.get('tpv')
    if not isinstance(points, list) or len(points) != 1 or not isinstance(points[0], dict):
        return empty
    point = points[0]
    try:
        stamp = datetime.fromisoformat(point['time'].replace('Z', '+00:00'))
        if stamp.tzinfo is None or point.get('mode') not in (2, 3):
            return empty
        age = now - stamp.timestamp()
        position = dict(lat=point.get('lat'), lon=point.get('lon'))
        if not Team.valid_position(position, age):
            return empty
        return dict(stale=False, fix_valid=True, position=position, sample_age_s=age)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return empty


def gpsd_state():
    """Read the current fix from the Pi's local GPSD feed.

    Protocol: https://gpsd.io/gpsd_json.html#_poll
    No serial ownership or configuration changes; GPSD supports multiple clients.
    """
    try:
        with socket.create_connection(('127.0.0.1', 2947), timeout=.5) as connection:
            connection.settimeout(.5)
            connection.sendall(b'?WATCH={"enable":true,"json":false};\n?POLL;\n')
            with connection.makefile('rb') as stream:
                for _ in range(6):
                    line = stream.readline(16385)
                    if not line or len(line) > 16384:
                        break
                    report = json.loads(line)
                    if isinstance(report, dict) and report.get('class') == 'POLL':
                        return gpsd_fix(report, time.time())
    except (OSError, ValueError):
        pass
    return dict(stale=True, fix_valid=False, position=None, sample_age_s=None)
