"""Bounded metadata service; MediaMTX relays H.264 video separately."""
import argparse
import hmac
import json
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

latest = None
lock = threading.Lock()
stats = {'published': 0, 'received_by_clients': 0, 'results': 0}
metadata_cache = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data=b'', content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        return hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer '+self.server.token)

    def do_GET(self):
        if not self.authorized():
            return self.reply(401)
        if self.path == '/health':
            with lock:
                value = dict(stats, latest_age_ms=(time.monotonic()-latest[1])*1000 if latest else None,
                             latest_sequence=json.loads(latest[0])['sequence'] if latest else None)
            return self.reply(200, json.dumps(value).encode())
        if self.path.startswith('/metadata/'):
            try: sequence=int(self.path.rsplit('/',1)[1])
            except ValueError: return self.reply(400)
            with lock: item=metadata_cache.get(sequence)
            if item is None or time.monotonic()-item[1]>3: return self.reply(404)
            stats['received_by_clients'] += 1
            return self.reply(200,item[0])
        return self.reply(404)

    def do_POST(self):
        global latest
        if not self.authorized():
            return self.reply(401)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 2_000_000:
                return self.reply(413)
            self.connection.settimeout(5)
            payload = self.rfile.read(size)
            if len(payload) != size:
                return self.reply(400)
            if self.path == '/metadata':
                value=json.loads(payload)
                assert value['source_id']=='nano08'
                assert 0<=value['sequence']<2**24
                with lock:
                    metadata_cache[value['sequence']] = (payload,time.monotonic())
                    while len(metadata_cache)>120: metadata_cache.pop(next(iter(metadata_cache)))
                    latest=(payload,time.monotonic())
                    stats['published']+=1
                return self.reply(200,b'{"accepted":true}')
            if self.path == '/result':
                result = json.loads(payload)
                result['pi_received_at_ms'] = time.time()*1000
                with lock:
                    if stats['results'] >= 2000:
                        return self.reply(507)
                    with self.server.results.open('a') as f:
                        f.write(json.dumps(result, allow_nan=False)+'\n')
                    stats['results'] += 1
                return self.reply(200, b'{"accepted":true}')
            self.reply(404)
        except (ValueError, KeyError, AssertionError, struct.error):
            self.reply(400)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--config', required=True)
    p.add_argument('--results', default='results.jsonl')
    p.add_argument('--seconds', type=int, default=2400)
    args = p.parse_args()
    config = json.loads(Path(args.config).read_text())
    server = ThreadingHTTPServer(('0.0.0.0', 8770), Handler)
    server.token = config['token']
    server.results = Path(args.results)
    threading.Timer(args.seconds, server.shutdown).start()
    print('experiment relay listening on 8770', flush=True)
    server.serve_forever()
    print(json.dumps(stats), flush=True)
