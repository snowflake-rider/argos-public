"""The HTTP layer: who may call each path, request validation and JSON replies.

Reads go through store.py, rides through sessions.py, ride history through
history.py and spoken lines through commentary.py and narration.py.
"""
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

from . import commentary, narration
from .devices import PI_BY_RIDER
from .google_auth import InvalidIdentity, IdentityUnavailable
from .history import History, instant
from .sessions import Sessions, SessionConflict


# ---- Who may call what ----------------------------------------------------
# Checked before routing, in `authenticate` below, so a caller without the
# right credential gets the same answer for existing and missing paths.
#
#   /health         no credential
#   rider paths     Google ID token of an active rider (the iOS app)
#   any other path  the shared ARGOS_API_TOKEN (Mac services); GET and HEAD only
#
# Rider path -> whether a rider may POST there. GET and HEAD always pass this
# check; a method the route itself lacks is then answered by Flask's own 405.
# '/v1/history' also stands for every path below it.
RIDER_PATHS = {
    '/v1/session': True,
    '/v1/session/points': True,
    '/v1/session/narration': True,
    '/v1/commentary': True,
    '/v1/team': False,
    '/v1/environment/latest': False,
    '/v1/history': False,
}

# Request bodies are small commands, except a batch of phone GPS points.
BODY_LIMIT_BYTES = 4096
PHONE_POINTS_BODY_LIMIT_BYTES = 65536

# /v1/gps/latest calls a point this old (by measurement time) stale.
STALE_AFTER_SECONDS = 10

PHONE_POINT_LIMIT = 200
# (name, required, low, high); speed is metres per second as Core Location reports it.
PHONE_POINT_FIELDS = (
    ("lat", True, -90, 90),
    ("lon", True, -180, 180),
    ("accuracy_m", True, 0, 10000),
    ("altitude_m", False, -1000, 20000),
    ("speed_mps", False, 0, 100),
    ("course_deg", False, 0, 360),
)
PHONE_POINT_KEYS = {"t_ms"} | {name for name, *_ in PHONE_POINT_FIELDS}


class InvalidRequest(ValueError):
    """The request is malformed (HTTP 400)."""


# ---- Request validation ---------------------------------------------------

def canonical_uuid(value):
    """Return `value` when it is a UUID in canonical text form, else raise InvalidRequest."""
    try:
        canonical = isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        canonical = False
    if not canonical:
        raise InvalidRequest("A canonical UUID is required.")
    return value


def integer(value, name, low, high):
    """Parse a decimal string within [low, high]."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,19}", value):
        raise InvalidRequest(f"{name} must be an integer between {low} and {high}")
    result = int(value)
    if not low <= result <= high:
        raise InvalidRequest(f"{name} must be between {low} and {high}")
    return result


def session_value(value):
    """A session ID as stored: 1 to 512 UTF-8 bytes without NUL."""
    try:
        valid = (isinstance(value, str) and bool(value) and "\x00" not in value
                 and len(value.encode()) <= 512)
    except UnicodeError:
        valid = False
    if not valid:
        raise InvalidRequest("session_id must contain 1–512 UTF-8 bytes and no NUL")
    return value


def phone_point(point, now):
    """One validated iPhone GPS row: (time, lat, lon, altitude_m, speed_kmh, course_deg, accuracy_m)."""
    if not isinstance(point, dict) or set(point) - PHONE_POINT_KEYS or type(point.get("t_ms")) is not int:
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
    speed_kmh = None
    if values["speed_mps"] is not None:
        speed_kmh = values["speed_mps"] * 3.6
    return (stamp, values["lat"], values["lon"], values["altitude_m"], speed_kmh,
            values["course_deg"], values["accuracy_m"])


def phone_points(data, now):
    """The session ID (None outside a ride) and validated rows of a POST /v1/session/points body."""
    if not isinstance(data, dict) or "points" not in data or set(data) - {"session_id", "points"}:
        raise InvalidRequest("Expected points and an optional session_id.")
    session_id = canonical_uuid(data["session_id"]) if "session_id" in data else None
    points = data["points"]
    if not isinstance(points, list) or not 1 <= len(points) <= PHONE_POINT_LIMIT:
        raise InvalidRequest(f"points must hold 1 to {PHONE_POINT_LIMIT} items.")
    return session_id, [phone_point(point, now) for point in points]


def session_command(data):
    """A validated POST /v1/session body."""
    if not isinstance(data, dict) or data.get('action') not in ('start', 'pause', 'resume', 'finish'):
        raise InvalidRequest('Expected start, pause, resume or finish.')
    if data['action'] == 'start':
        if set(data) != {'action', 'request_id'}:
            raise InvalidRequest('Invalid session command fields.')
        canonical_uuid(data['request_id'])
        return data
    if set(data) != {'action', 'session_id', 'revision'}:
        raise InvalidRequest('Invalid session command fields.')
    canonical_uuid(data['session_id'])
    if type(data['revision']) is not int or not 0 <= data['revision'] <= 2147483646:
        raise InvalidRequest('Invalid session revision.')
    return data


# ---- Paging cursors ---------------------------------------------------------
# A cursor is opaque to the client: URL-safe base64 of the JSON [1, scope, value].
# The scope ties it to one rider and one listing, so it cannot be replayed elsewhere.

def encode_cursor(scope, value):
    text = json.dumps([1, scope, value], separators=(",", ":"))
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def decode_cursor(value, scope):
    """The value of a cursor made by encode_cursor for the same scope."""
    try:
        if not value or len(value) > 4096 or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError()
        padded = value + "=" * (-len(value) % 4)
        data = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        if (not isinstance(data, list) or len(data) != 3
                or type(data[0]) is not int or data[0] != 1 or data[1] != scope):
            raise ValueError()
        return data[2]
    except (ValueError, TypeError, UnicodeError, binascii.Error, RecursionError):
        raise InvalidRequest("invalid cursor for this request") from None


def json_row(row):
    """A database row as JSON: timestamps as ISO 8601 UTC with Z.

    batch_id is sent as a decimal string because it can exceed what a JSON
    number holds exactly in some clients.
    """
    result = dict(row)
    for key, value in result.items():
        if isinstance(value, datetime):
            result[key] = value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if "batch_id" in result:
        result["batch_id"] = str(result["batch_id"])
    return result


# ---- The application --------------------------------------------------------

def create_app(store, token, google_auth=None, phone_feed=None):
    if not isinstance(token, str) or len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError("ARGOS_API_TOKEN must be at least 32 ASCII characters without whitespace")
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=BODY_LIMIT_BYTES)
    app.json.sort_keys = False
    journeys = Sessions(store)
    history = History(store)

    def error(code, message, status):
        return jsonify(error={"code": code, "message": message}), status

    # ---- Authentication ----

    @app.before_request
    def authenticate():
        """Refuse the request unless its credential fits the path (see RIDER_PATHS)."""
        if request.path == '/health':
            return None
        path = '/v1/history' if request.path.startswith('/v1/history/') else request.path
        if path in RIDER_PATHS:
            return check_rider(post_allowed=RIDER_PATHS[path])
        return check_token()

    def check_rider(post_allowed):
        """Google ID token of an active rider; sets g.rider. Returns an error reply or None."""
        if google_auth is None:
            return error('unavailable', 'iOS sign-in is not configured.', 503)
        authorization = request.headers.get('Authorization', '')
        id_token = authorization[7:] if authorization.startswith('Bearer ') else ''
        try:
            email = google_auth.verify(id_token)
        except InvalidIdentity:
            return error('unauthorized', 'Sign in to Argos with Google again.', 401)
        except IdentityUnavailable:
            return error('unavailable', 'Google sign-in verification temporarily unavailable.', 503)
        g.rider = store.rider_for_email(email)
        if g.rider is None or PI_BY_RIDER.get(g.rider['user_id']) != g.rider['userpi']:
            return error('forbidden', 'An active rider with an assigned Pi is required.', 403)
        if request.method == 'POST' and not post_allowed:
            return error('method_not_allowed', 'Use GET or POST.', 405)
        if request.method not in ('GET', 'HEAD', 'POST'):
            return error('method_not_allowed', 'Use GET or POST.', 405)
        return None

    def check_token():
        """The shared token, for reading only. Returns an error reply or None."""
        expected = ('Bearer ' + token).encode()
        if not hmac.compare_digest(request.headers.get('Authorization', '').encode(), expected):
            response, status = error('unauthorized', 'valid bearer token required', 401)
            response.headers['WWW-Authenticate'] = 'Bearer'
            return response, status
        if request.method not in ('GET', 'HEAD'):
            return error('method_not_allowed', 'This endpoint is read-only.', 405)
        return None

    # ---- Headers and errors ----

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(InvalidRequest)
    def invalid(exc):
        return error("invalid_request", str(exc), 400)

    @app.errorhandler(SessionConflict)
    def session_conflict(exc):
        return error('session_conflict', str(exc), 409)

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
        """Reject query parameters that are unknown or given more than once."""
        if any(key not in allowed or len(request.args.getlist(key)) != 1 for key in request.args):
            raise InvalidRequest("unknown or repeated query parameter")

    # ---- No credential ----

    @app.get("/health")
    def health():
        args(set())
        store.health()
        return jsonify(status="ok")

    # ---- Rider endpoints (Google ID token; g.rider is the signed-in rider) ----

    @app.route('/v1/session', methods=['GET', 'POST'])
    def session_control():
        """GET: the rider's latest ride. POST: start, pause, resume or finish."""
        args(set())
        if request.method != 'POST':
            return jsonify(session=journeys.current(g.rider))
        command = session_command(request.get_json(silent=True))
        result = journeys.change(g.rider, **command)
        if result is None:
            return error('not_found', 'Session not found.', 404)
        return jsonify(session=result)

    @app.post('/v1/session/points')
    def session_points():
        """Store a batch of phone GPS points: for one of the rider's rides, or
        without session_id the rider's position outside a ride."""
        args(set())
        # A batch of GPS points is larger than a session command.
        request.max_content_length = PHONE_POINTS_BODY_LIMIT_BYTES
        session_id, rows = phone_points(request.get_json(silent=True), datetime.now(timezone.utc))
        stored = journeys.add_phone_points(g.rider, session_id, rows)
        if stored is None:
            return error('not_found', 'Session not found.', 404)
        if phone_feed:
            # Subscribers show a current position: the newest point of the batch is enough.
            phone_feed.publish(g.rider['user_id'], session_id, max(rows, key=lambda row: row[0]))
        return jsonify(stored=stored)

    @app.get('/v1/environment/latest')
    def environment():
        """The fixed STM32 room sensor; shared by signed-in riders, not tied to a ride."""
        args(set())
        return jsonify(environment=store.environment())

    @app.post('/v1/session/narration')
    def session_narration():
        """Speak the phone's current ride totals using the Mac's reference voice."""
        args(set())
        try:
            data = narration.validate_payload(request.get_json(silent=True))
        except ValueError as exc:
            raise InvalidRequest(str(exc)) from None
        session_id = data['session_id']
        snapshot = journeys.active(g.rider, session_id)
        if snapshot is None:
            return error('session_conflict', 'An active session of this rider is required.', 409)
        line = narration.line(data, snapshot['status'])
        try:
            audio = narration.synthesize(line)
        except narration.SynthesisError as exc:
            response, status = error('narration_unavailable', str(exc), exc.status_code)
            if status == 503:
                response.headers['Retry-After'] = '5'
            return response, status
        current = journeys.active(g.rider, session_id)
        if current is None or current['revision'] != snapshot['revision']:
            return error('session_conflict', 'Session changed. Ask for a new summary.', 409)
        return jsonify(session_id=session_id, line=line,
                       audio_wav_base64=base64.b64encode(audio).decode('ascii'))

    @app.post('/v1/commentary')
    def live_commentary():
        """One spoken line about the other rider. Both riders always see each other
        here; this is not tied to Pi team sharing."""
        args(set())
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {'uwb_m'}:
            raise InvalidRequest('Expected an object with optional uwb_m.')
        uwb = data.get('uwb_m')
        if uwb is not None and (type(uwb) not in (int, float) or not math.isfinite(uwb)
                                or not 0 <= uwb <= 500):
            raise InvalidRequest('Invalid uwb_m.')
        # Recent fixes grouped by rider; a rider without fixes still gets an entry.
        riders = {}
        window = commentary.HEADING_SECONDS + commentary.FRESH_SECONDS + 10
        for row in store.recent_fixes(window):
            rider = riders.setdefault(row['user_id'], dict(name=row['username'], fixes=[]))
            if row['t'] is not None:
                rider['fixes'].append(row)
        me = riders.pop(g.rider['user_id'], None)
        # There is something to say only when exactly one other rider exists.
        other = next(iter(riders.values())) if me and len(riders) == 1 else None
        found = other and commentary.facts(me['fixes'], other['fixes'],
                                           datetime.now(timezone.utc), uwb)
        if not found:
            return jsonify(line=None, facts=None)
        return jsonify(line=commentary.line(other['name'], found), facts=found)

    @app.get('/v1/team')
    def team():
        """Where the other riders are now, from the Pi or the phone, whichever is newer.
        Like the commentary, riders always see each other here."""
        args(set())
        now = datetime.now(timezone.utc)
        newest = {}
        # Rows are oldest first, so the last row of a rider is the newest fix.
        for row in store.recent_fixes(commentary.FRESH_SECONDS):
            if row['user_id'] != g.rider['user_id']:
                newest[row['user_id']] = row
        return jsonify(members=[
            dict(id=f'rider{user_id}', name=row['username'],
                 position=dict(lat=row['lat'], lon=row['lon']) if row['t'] is not None else None,
                 sample_age_s=max(0.0, (now - row['t']).total_seconds()) if row['t'] is not None else None)
            for user_id, row in sorted(newest.items())])

    @app.get('/v1/history')
    def ride_history():
        """The rider's finished rides, newest first, one page at a time."""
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
        more = len(rows) > limit
        cursor = None
        if more:
            last = visible[-1]
            cursor = encode_cursor(scope, [last['started_at'].isoformat(), last['session_id']])
        return jsonify(sessions=[history.summary(row) for row in visible],
                       next_cursor=cursor, more=more)

    @app.get('/v1/history/<session_id>/points')
    def history_points(session_id):
        """The route of one finished ride of the rider, one page at a time."""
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
                cursor = (instant(value[0]),
                          integer(value[1], 'point id', 0, 9223372036854775807),
                          instant(value[2]),
                          value[3])
            except (ValueError, TypeError):
                raise InvalidRequest('Invalid history cursor.') from None
        try:
            result = history.route(g.rider['user_id'], session_id, cursor, limit)
        except ValueError:
            raise InvalidRequest('Invalid history cursor.') from None
        if result is None:
            return error('not_found', 'Ride not found.', 404)
        next_value = result.pop('next_value')
        result['next_cursor'] = encode_cursor(scope, next_value) if next_value else None
        return jsonify(result)

    # ---- Internal endpoint (shared token; read-only) ----

    @app.get("/v1/gps/latest")
    def latest():
        """A rider's newest measured position, in a ride or not, from the Pi or the phone."""
        args({"user_id"})
        user_id = integer(request.args.get("user_id"), "user_id", 1, 2147483647)
        row = store.latest(user_id)
        if row is None:
            return error("not_found", "User not found", 404)
        point = dict(row)
        point.pop("user_id")
        if point["batch_id"] is None:
            # A known rider without any point.
            return jsonify(user_id=user_id, point=None, has_fix=False,
                           age_seconds=None, stale=True)
        has_fix = point["latitude_deg"] is not None and point["longitude_deg"] is not None
        recorded_at = point["recorded_at"]
        age = None
        if recorded_at is not None:
            age = (datetime.now(timezone.utc) - recorded_at).total_seconds()
        # Unknown or future receiver time must never label a fix as current.
        stale = age is None or not 0 <= age < STALE_AFTER_SECONDS
        return jsonify(user_id=user_id, point=json_row(point), has_fix=has_fix,
                       age_seconds=round(age, 3) if age is not None else None, stale=stale)

    return app
