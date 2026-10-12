"""Versioned JSON endpoints for trusted Argos clients."""
import base64
import binascii
from datetime import datetime, timezone
import hmac
import json
import math
import re
from uuid import UUID

from flask import Flask, g, jsonify, request
import psycopg
from psycopg_pool import PoolTimeout, TooManyRequests
from werkzeug.exceptions import HTTPException
from .google_auth import InvalidIdentity, IdentityUnavailable
from .sessions import Sessions, SessionConflict
from .history import History, instant
from . import commentary


STALE_AFTER_SECONDS = 10



class InvalidRequest(ValueError):
    pass


PHONE_POINT_LIMIT = 200
# (name, required, low, high); speed is metres per second as Core Location reports it.
PHONE_POINT_FIELDS = (("lat", True, -90, 90), ("lon", True, -180, 180), ("accuracy_m", True, 0, 10000),
                      ("altitude_m", False, -1000, 20000), ("speed_mps", False, 0, 100),
                      ("course_deg", False, 0, 360))


def phone_points(data, now):
    """Validated iPhone GPS rows: (time, lat, lon, altitude_m, speed_kmh, course_deg, accuracy_m)."""
    if not isinstance(data, dict) or set(data) != {"session_id", "points"}:
        raise InvalidRequest("Expected session_id and points.")
    try:
        if not isinstance(data["session_id"], str) or str(UUID(data["session_id"])) != data["session_id"]:
            raise ValueError()
    except (ValueError, AttributeError):
        raise InvalidRequest("A canonical UUID is required.") from None
    points = data["points"]
    if not isinstance(points, list) or not 1 <= len(points) <= PHONE_POINT_LIMIT:
        raise InvalidRequest(f"points must hold 1 to {PHONE_POINT_LIMIT} items.")
    rows = []
    for point in points:
        allowed = {"t_ms"} | {name for name, *_ in PHONE_POINT_FIELDS}
        if not isinstance(point, dict) or set(point) - allowed or type(point.get("t_ms")) is not int:
            raise InvalidRequest("Invalid point fields.")
        values = {}
        for name, required, low, high in PHONE_POINT_FIELDS:
            value = point.get(name)
            if value is None and not required:
                values[name] = None
                continue
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise InvalidRequest("Invalid point " + name + ".")
            values[name] = float(value)
        try:
            stamp = datetime.fromtimestamp(point["t_ms"] / 1000, timezone.utc)
        except (ValueError, OverflowError, OSError):
            raise InvalidRequest("Invalid point time.") from None
        # A phone may upload a backlog after an outage, never a time from the future.
        if not -7 * 86400 <= (stamp - now).total_seconds() <= 120:
            raise InvalidRequest("Point time out of range.")
        speed = values["speed_mps"] * 3.6 if values["speed_mps"] is not None else None
        rows.append((stamp, values["lat"], values["lon"], values["altitude_m"], speed,
                     values["course_deg"], values["accuracy_m"]))
    return data["session_id"], rows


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


def create_app(store, token, google_auth=None):
    if not isinstance(token, str) or len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError("ARGOS_API_TOKEN must be at least 32 ASCII characters without whitespace")
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=4096)
    app.json.sort_keys = False
    journeys = Sessions(store)
    history = History(store)

    def error(code, message, status):
        return jsonify(error={"code": code, "message": message}), status

    @app.before_request
    def authenticate():
        is_history = request.path == '/v1/history' or request.path.startswith('/v1/history/')
        if request.path in ('/v1/session', '/v1/session/points', '/v1/environment/latest',
                            '/v1/commentary') or is_history:
            if google_auth is None:
                return error('unavailable', 'iOS sign-in is not configured.', 503)
            try:
                authorization = request.headers.get('Authorization', '')
                email = google_auth.verify(authorization[7:] if authorization.startswith('Bearer ') else '')
            except InvalidIdentity:
                return error('unauthorized', 'Sign in to Argos with Google again.', 401)
            except IdentityUnavailable:
                return error('unavailable', 'Google sign-in verification temporarily unavailable.', 503)
            g.rider = store.rider_for_email(email)
            if g.rider is None or {1:'pi0805',2:'pi2304'}.get(g.rider['user_id']) != g.rider['userpi']:
                return error('forbidden', 'An active rider with an assigned Pi is required.', 403)
            if request.method not in ('GET', 'HEAD', 'POST') or (
                    request.method == 'POST' and (request.path == '/v1/environment/latest' or is_history)):
                return error('method_not_allowed', 'Use GET or POST.', 405)
            if request.path == '/v1/session/points':
                # A batch of GPS points is larger than a session command.
                request.max_content_length = 65536
        elif request.path != '/health':
            expected = ('Bearer ' + token).encode()
            if not hmac.compare_digest(request.headers.get('Authorization', '').encode(), expected):
                response, status = error('unauthorized', 'valid bearer token required', 401)
                response.headers['WWW-Authenticate'] = 'Bearer'
                return response, status
            if request.method not in ('GET', 'HEAD'):
                return error('method_not_allowed', 'This endpoint is read-only.', 405)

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

    @app.errorhandler(SessionConflict)
    def session_conflict(exc):
        return error('session_conflict', str(exc), 409)

    @app.route('/v1/session', methods=['GET', 'POST'])
    def session_control():
        args(set())
        if request.method != 'POST':
            return jsonify(session=journeys.current(g.rider))
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get('action') not in ('start', 'pause', 'resume', 'finish'):
            raise InvalidRequest('Expected start, pause, resume or finish.')
        action = data['action']
        fields = {'action', 'request_id'} if action == 'start' else {'action', 'session_id', 'revision'}
        if set(data) != fields:
            raise InvalidRequest('Invalid session command fields.')
        name = 'request_id' if action == 'start' else 'session_id'
        try:
            if not isinstance(data[name], str) or str(UUID(data[name])) != data[name]:
                raise ValueError()
        except (ValueError, AttributeError):
            raise InvalidRequest('A canonical UUID is required.') from None
        if action != 'start' and (type(data['revision']) is not int or not 0 <= data['revision'] <= 2147483646):
            raise InvalidRequest('Invalid session revision.')
        result = journeys.change(g.rider, **data)
        if result is None:
            return error('not_found', 'Session not found.', 404)
        return jsonify(session=result)

    @app.post('/v1/session/points')
    def session_points():
        args(set())
        session_id, rows = phone_points(request.get_json(silent=True), datetime.now(timezone.utc))
        stored = journeys.add_phone_points(g.rider, session_id, rows)
        if stored is None:
            return error('not_found', 'Session not found.', 404)
        return jsonify(stored=stored)

    @app.get('/v1/environment/latest')
    def environment():
        # Fixed STM32 room sensor; shared by signed-in riders, not tied to a ride.
        args(set())
        return jsonify(environment=store.environment())

    @app.post('/v1/commentary')
    def live_commentary():
        # Both riders always see each other here; this is not tied to Pi team sharing.
        args(set())
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {'uwb_m'}:
            raise InvalidRequest('Expected an object with optional uwb_m.')
        uwb = data.get('uwb_m')
        if uwb is not None and (type(uwb) not in (int, float) or not math.isfinite(uwb) or not 0 <= uwb <= 500):
            raise InvalidRequest('Invalid uwb_m.')
        riders = {}
        for row in store.recent_fixes(commentary.HEADING_SECONDS + commentary.FRESH_SECONDS + 10):
            rider = riders.setdefault(row['user_id'], dict(name=row['username'], fixes=[]))
            if row['t'] is not None:
                rider['fixes'].append(row)
        me = riders.pop(g.rider['user_id'], None)
        other = next(iter(riders.values())) if me and len(riders) == 1 else None
        found = other and commentary.facts(me['fixes'], other['fixes'], datetime.now(timezone.utc), uwb)
        return jsonify(line=commentary.line(other['name'], found) if found else None, facts=found or None)

    @app.get('/v1/history')
    def ride_history():
        args({'cursor', 'limit'})
        limit = integer(request.args.get('limit', '30'), 'limit', 1, 100)
        scope = ['history', g.rider['user_id']]
        after = None
        if 'cursor' in request.args:
            value = decode_cursor(request.args['cursor'], scope)
            try:
                if not isinstance(value, list) or len(value) != 2:
                    raise ValueError()
                after = (instant(value[0]), session_value(value[1]))
            except (ValueError, TypeError):
                raise InvalidRequest('Invalid history cursor.') from None
        rows = history.sessions(g.rider['user_id'], after, limit)
        visible = rows[:limit]
        cursor = (encode_cursor(scope, [visible[-1]['started_at'].isoformat(), visible[-1]['session_id']])
                  if len(rows) > limit else None)
        return jsonify(sessions=[history.summary(row) for row in visible],
                       next_cursor=cursor, more=len(rows) > limit)

    @app.get('/v1/history/<session_id>/points')
    def history_points(session_id):
        args({'cursor', 'limit'})
        session_id = session_value(session_id)
        limit = integer(request.args.get('limit', '2000'), 'limit', 1, 2000)
        scope = ['history-points', g.rider['user_id'], session_id]
        cursor = None
        if 'cursor' in request.args:
            value = decode_cursor(request.args['cursor'], scope)
            try:
                if not isinstance(value, list) or len(value) != 4 or not isinstance(value[3], str):
                    raise ValueError()
                cursor = (instant(value[0]), integer(value[1], 'point id', 0, 9223372036854775807),
                          instant(value[2]), value[3])
            except (ValueError, TypeError):
                raise InvalidRequest('Invalid history cursor.') from None
        try:
            result = history.route(g.rider['user_id'], session_id, cursor, limit)
        except ValueError:
            raise InvalidRequest('Invalid history cursor.') from None
        if result is None:
            return error('not_found', 'Ride not found.', 404)
        value = result.pop('next_value')
        result['next_cursor'] = encode_cursor(scope, value) if value else None
        return jsonify(result)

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
        if point["batch_id"] is None:
            return jsonify(user_id=user_id, point=None, has_fix=False,
                           age_seconds=None, stale=True)
        has_fix = point["latitude_deg"] is not None and point["longitude_deg"] is not None
        recorded_at = point["recorded_at"]
        age = (datetime.now(timezone.utc) - recorded_at).total_seconds() if recorded_at is not None else None
        # Unknown or future receiver time must never label a fix as current.
        stale = age is None or not 0 <= age < STALE_AFTER_SECONDS
        return jsonify(user_id=user_id, point=json_row(point), has_fix=has_fix,
                       age_seconds=round(age, 3) if age is not None else None, stale=stale)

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
