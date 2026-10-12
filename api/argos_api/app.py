"""Versioned JSON endpoints for trusted Argos clients."""
import base64
import binascii
from datetime import datetime, timezone
import hmac
import json
import re

from flask import Flask, jsonify, request
import psycopg
from psycopg_pool import PoolTimeout, TooManyRequests
from werkzeug.exceptions import HTTPException


STALE_AFTER_SECONDS = 10


class InvalidRequest(ValueError):
    pass


def integer(value, name, low, high):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value):
        raise InvalidRequest(f"{name} must be an integer between {low} and {high}")
    result = int(value)
    if not low <= result <= high:
        raise InvalidRequest(f"{name} must be between {low} and {high}")
    return result


def session_value(value):
    try:
        valid = isinstance(value, str) and bool(value) and "\x00" not in value and len(value.encode()) <= 512
    except UnicodeError:
        valid = False
    if not valid:
        raise InvalidRequest("session_id must contain 1–512 UTF-8 bytes and no NUL")
    return value


def encode_cursor(scope, value):
    return base64.urlsafe_b64encode(json.dumps([1, scope, value], separators=(",", ":")).encode()).decode().rstrip("=")


def decode_cursor(value, scope):
    try:
        if not value or len(value) > 4096 or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError()
        data = json.loads(base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True))
        if not isinstance(data, list) or len(data) != 3 or type(data[0]) is not int or data[0] != 1 or data[1] != scope:
            raise ValueError()
        return data[2]
    except (ValueError, TypeError, UnicodeError, binascii.Error, RecursionError):
        raise InvalidRequest("invalid cursor for this request") from None


def json_row(row):
    result = dict(row)
    for key, value in result.items():
        if isinstance(value, datetime):
            result[key] = value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if "batch_id" in result:
        result["batch_id"] = str(result["batch_id"])
    return result


def create_app(store, token):
    if not isinstance(token, str) or len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError("ARGOS_API_TOKEN must be at least 32 ASCII characters without whitespace")
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=4096)
    app.json.sort_keys = False

    def error(code, message, status):
        return jsonify(error={"code": code, "message": message}), status

    @app.before_request
    def authenticate():
        if request.path != "/health":
            expected = ("Bearer " + token).encode()
            if not hmac.compare_digest(request.headers.get("Authorization", "").encode(), expected):
                response, status = error("unauthorized", "valid bearer token required", 401)
                response.headers["WWW-Authenticate"] = "Bearer"
                return response, status
        if request.method not in ("GET", "HEAD"):
            response, status = error("method_not_allowed", "this API is read-only", 405)
            response.headers["Allow"] = "GET, HEAD"
            return response, status

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(InvalidRequest)
    def invalid(exc):
        return error("invalid_request", str(exc), 400)

    def unavailable(exc):
        # Do not log connection strings, query arguments, or database errors.
        app.logger.warning("database request failed (%s)", type(exc).__name__)
        response, status = error("database_unavailable", "database temporarily unavailable", 503)
        response.headers["Retry-After"] = "5"
        return response, status

    for exception in (psycopg.Error, PoolTimeout, TooManyRequests):
        app.register_error_handler(exception, unavailable)

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return error("not_found" if exc.code == 404 else "http_error", exc.name, exc.code)

    @app.errorhandler(Exception)
    def unexpected(exc):
        app.logger.error("API request failed (%s)", type(exc).__name__)
        return error("internal_error", "internal server error", 500)

    def args(allowed):
        if any(key not in allowed or len(request.args.getlist(key)) != 1 for key in request.args):
            raise InvalidRequest("unknown or repeated query parameter")

    def page(rows, limit, scope, key, collection):
        visible = rows[:limit]
        cursor = encode_cursor(scope, key(visible[-1])) if visible else request.args.get("cursor")
        return jsonify({collection: [json_row(row) for row in visible],
                        "next_cursor": cursor, "more": len(rows) > limit})

    @app.get("/health")
    def health():
        args(set())
        store.health()
        return jsonify(status="ok")

    @app.get("/v1/users")
    def users():
        args({"cursor", "limit"})
        limit = integer(request.args.get("limit", "100"), "limit", 1, 500)
        after = decode_cursor(request.args["cursor"], "users") if "cursor" in request.args else "0"
        after = integer(after, "cursor user_id", 0, 2147483647)
        return page(store.users(after, limit), limit, "users", lambda r: str(r["user_id"]), "users")

    @app.get("/v1/gps/sessions")
    def sessions():
        args({"user_id", "cursor", "limit"})
        user_id = integer(request.args["user_id"], "user_id", 1, 2147483647) if "user_id" in request.args else None
        limit = integer(request.args.get("limit", "100"), "limit", 1, 500)
        scope = ["sessions", user_id]
        after = session_value(decode_cursor(request.args["cursor"], scope)) if "cursor" in request.args else None
        return page(store.sessions(user_id, after, limit), limit, scope, lambda r: r["session_id"], "sessions")

    @app.get("/v1/gps/latest")
    def latest():
        args({"user_id"})
        user_id = integer(request.args.get("user_id"), "user_id", 1, 2147483647)
        row = store.latest(user_id)
        if row is None:
            return error("not_found", "User not found", 404)
        point = dict(row)
        point.pop("user_id")
        address = point.pop("address", None)
        if point["batch_id"] is None:
            return jsonify(user_id=user_id, point=None, has_fix=False,
                           age_seconds=None, stale=True, address={"status": "no_data"})
        has_fix = point["latitude_deg"] is not None and point["longitude_deg"] is not None
        if not has_fix:
            address = {"status": "no_fix"}
        elif address is None:
            address = {"status": "not_loaded"}
        recorded_at = point["recorded_at"]
        age = (datetime.now(timezone.utc) - recorded_at).total_seconds() if recorded_at is not None else None
        # Unknown or future receiver time must never label a fix as current.
        stale = age is None or not 0 <= age < STALE_AFTER_SECONDS
        return jsonify(user_id=user_id, point=json_row(point), has_fix=has_fix,
                       age_seconds=round(age, 3) if age is not None else None, stale=stale,
                       address=address)

    @app.get("/v1/gps/points")
    def points():
        args({"session_id", "cursor", "limit"})
        session_id = session_value(request.args.get("session_id"))
        limit = integer(request.args.get("limit", "500"), "limit", 1, 500)
        scope = ["points", session_id]
        after = (0, -1)
        if "cursor" in request.args:
            value = decode_cursor(request.args["cursor"], scope)
            if not isinstance(value, list) or len(value) != 2:
                raise InvalidRequest("invalid points cursor")
            after = (integer(value[0], "cursor batch_id", 1, 9223372036854775807),
                     integer(value[1], "cursor point_index", 0, 2147483647))
        rows = store.points(session_id, after, limit)
        if rows is None:
            return error("not_found", "GPS session not found", 404)
        return page(rows, limit, scope, lambda r: [str(r["batch_id"]), str(r["point_index"])], "points")

    return app
