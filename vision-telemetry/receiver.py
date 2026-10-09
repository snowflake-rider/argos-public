"""Tailnet-only nanopb receiver with durable, bounded count history."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import sqlite3
import time

from codec import Codec


def open_database(path):
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS counts (
        id INTEGER PRIMARY KEY, received_at_ms INTEGER NOT NULL,
        source_id TEXT NOT NULL, session_id TEXT NOT NULL, sequence TEXT NOT NULL,
        source_kind TEXT NOT NULL, json TEXT NOT NULL, protobuf BLOB NOT NULL,
        UNIQUE(source_id, session_id, sequence))""")
    db.execute("CREATE INDEX IF NOT EXISTS counts_received ON counts(received_at_ms)")
    db.commit()
    return db


class Receiver(HTTPServer):
    allow_reuse_address = True

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(3)
        return conn, address


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, value):
        body = json.dumps(value, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # A retry is safe: inserts are idempotent.

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"status": "ok", "schema_version": 1})
        elif self.path == "/latest":
            row = self.server.db.execute(
                "SELECT received_at_ms, json FROM counts WHERE source_kind='webcam' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                self.reply(200, {"stale": True, "counts": None})
                return
            data = json.loads(row[1])
            age = (time.time() * 1000 - data["captured_at_ms"]) / 1000
            self.reply(200, {"stale": age > 5 or age < -5,
                             "age_seconds": round(age, 3),
                             "received_at_ms": row[0], "counts": data})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/v1/counts":
            self.reply(404, {"error": "not found"})
            return
        if self.client_address[0] != self.server.sender_ip:
            self.reply(403, {"error": "sender not allowed"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024 or self.headers.get("Transfer-Encoding"):
                raise ValueError("invalid body length")
            if self.headers.get_content_type() != "application/x-protobuf":
                raise ValueError("expected application/x-protobuf")
            payload = self.rfile.read(size)
            if len(payload) != size:
                raise ValueError("incomplete body")
            data = self.server.codec.decode(payload)
            if data["source_id"] != "nano08":
                raise ValueError("unexpected source_id")
            if abs(data["captured_at_ms"] - time.time() * 1000) > 60000:
                raise ValueError("capture timestamp outside 60-second window")
        except (ValueError, KeyError, TypeError, UnicodeError, socket.timeout) as exc:
            self.reply(400, {"error": str(exc)})
            return
        now = int(time.time() * 1000)
        try:
            with self.server.db:
                self.server.db.execute(
                    "INSERT OR IGNORE INTO counts(received_at_ms,source_id,session_id,sequence,source_kind,json,protobuf) VALUES(?,?,?,?,?,?,?)",
                    (now, data["source_id"], data["session_id"], str(data["sequence"]),
                     data["source_kind"], json.dumps(data, separators=(",", ":")), payload))
                if time.monotonic() >= self.server.next_cleanup:
                    self.server.db.execute("DELETE FROM counts WHERE received_at_ms < ?",
                                           (now - 24 * 3600 * 1000,))
                    self.server.next_cleanup = time.monotonic() + 60
        except sqlite3.Error as exc:
            self.server.db.rollback()
            print("database error: {}".format(exc), flush=True)
            self.reply(503, {"error": "storage unavailable"})
            return
        self.reply(200, {"stored": True, "sequence": data["sequence"]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="100.64.10.1")
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--sender-ip", default="100.64.10.6")
    parser.add_argument("--database", type=Path, default=Path("data/counts.sqlite3"))
    args = parser.parse_args()
    args.database.parent.mkdir(parents=True, exist_ok=True)
    server = Receiver((args.bind, args.port), Handler)
    server.db = open_database(args.database)
    server.codec = Codec()
    server.sender_ip = args.sender_ip
    server.next_cleanup = 0
    print("Listening on {}:{}; accepting {}".format(args.bind, args.port, args.sender_ip), flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        server.db.close()


if __name__ == "__main__":
    main()
