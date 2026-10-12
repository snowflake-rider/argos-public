"""Small HTTP server for the rider's phone: team sharing and the rear radar snapshot. No storage."""
import hmac
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit
from .team import Team
from .radar import rear_radar_snapshot, RadarUnavailable


def create_server(host='127.0.0.1', port=8766, token=None, team=None):
    team = team or Team()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never put coordinates or bearer tokens in access logs.

        def reply(self, status, body):
            data = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if urlsplit(self.path).path == '/v1/team/position':
                if not team.authorized_peer(self.headers.get('Authorization', '')):
                    return self.reply(401, dict(error='Team credential required'))
                return self.reply(200, team.position())
            if token and not hmac.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer '+token).encode()):
                return self.reply(401, dict(error='API token required'))
            try:
                path = [unquote(p) for p in urlsplit(self.path).path.strip('/').split('/')]
                if path == ['v1','team']:
                    result = team.snapshot()
                elif path == ['v1','rear-radar']:
                    result = rear_radar_snapshot()
                else:
                    return self.reply(404, dict(error='endpoint not found'))
                self.reply(200, result)
            except RadarUnavailable:
                self.reply(503, dict(error='rear radar service unavailable', status='unavailable',
                                     warning='UNKNOWN', targets=[]))
            except Exception:
                logging.exception('API request failed')
                self.reply(500, dict(error='service unavailable'))

        def do_POST(self):
            if not token or not hmac.compare_digest(self.headers.get('Authorization', '').encode(), ('Bearer '+token).encode()):
                return self.reply(401, dict(error='API token required'))
            if self.path != '/v1/team':
                return self.reply(405, dict(error='read-only endpoint'))
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1024 or self.headers.get('Transfer-Encoding'):
                    raise ValueError('invalid body length')
                self.connection.settimeout(3)
                self.reply(200, team.update(json.loads(self.rfile.read(size))))
            except (ValueError, OSError):
                self.reply(400, dict(error='invalid or unavailable team sharing request'))

        def do_PUT(self):
            self.reply(405, dict(error='method not allowed'))

        do_DELETE = do_PATCH = do_PUT

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server
