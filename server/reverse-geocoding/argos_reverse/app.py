from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
import hmac
import re
import threading
import time

from flask import Flask, Response, jsonify, request
from google.protobuf.json_format import MessageToDict
from werkzeug.exceptions import HTTPException

from .clients import UpstreamError
from .model import POLL_AFTER_MS, enrich, location_from_gps, refresh_age
from . import location_pb2 as pb


def reading(args):
    """Optional STM32 sensor values: t10 is tenths of a degree Celsius; light is absent after an ADC failure."""
    if not {"t10", "rh", "light"} & set(args):
        return None
    values = {}
    for name, low, high in (("t10", -400, 800), ("rh", 0, 100), ("light", 0, 100)):
        text = args.get(name)
        if text is None and name == "light":
            values[name] = None
            continue
        if text is None or not re.fullmatch(r"-?[0-9]{1,3}", text) or not low <= int(text) <= high:
            raise ValueError(name)
        values[name] = int(text)
    return Decimal(values["t10"]) / 10, values["rh"], values["light"]


def create_app(gps, naver, token, minimum_interval=1.0, environment=None, phone=None):
    if not token or len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise ValueError("dedicated API token required")
    app = Flask(__name__)
    app.json.ensure_ascii = False
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="reverse")
    lock, last_request = threading.Lock(), [float("-inf")]

    def error(code, message, status):
        return jsonify(error={"code": code, "message": message}), status

    @app.before_request
    def authorize():
        if request.path != "/health":
            supplied = request.headers.get("Authorization", "").encode("utf-8")
            if not hmac.compare_digest(supplied, ("Bearer " + token).encode()):
                return error("unauthorized", "Bearer token required", 401)
        if request.method not in ("GET", "HEAD"):
            return error("method_not_allowed", "Read-only API", 405)

    @app.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(HTTPException)
    def http_error(exception):
        return error("not_found" if exception.code == 404 else "invalid_request", exception.name, exception.code)

    @app.errorhandler(Exception)
    def internal_error(exception):
        # Do not log raw exceptions: upstream errors may contain URLs/keys.
        return error("internal_error", "Request could not be completed", 500)

    @app.get("/health")
    def health():
        return jsonify(status="ok", naver_configured=naver.credentials() is not None,
                       phone_subscriber=("connected" if phone.connected else "disconnected") if phone else "disabled")

    @app.get("/v1/locations/latest")
    def latest():
        if (set(request.args) - {"user_id", "format", "t10", "rh", "light"}
                or any(len(values) != 1 for _, values in request.args.lists())):
            return error("invalid_request", "Unknown or repeated query parameter", 400)
        user, format_ = request.args.get("user_id"), request.args.get("format", "json")
        if user not in (None, "1", "2") or format_ not in ("json", "protobuf"):
            return error("invalid_request", "user_id must be 1 or 2; format must be json or protobuf", 400)
        try:
            sample = reading(request.args)
        except ValueError:
            return error("invalid_request", "t10, rh and light must be integers in range", 400)
        if request.method == "HEAD":
            return Response(content_type="application/x-protobuf" if format_ == "protobuf" else "application/json")
        # One device; reject overlapping/rapid requests without caching a result.
        if not lock.acquire(blocking=False):
            return error("busy", "Retry later", 429)
        try:
            now_monotonic = time.monotonic()
            if now_monotonic - last_request[0] < minimum_interval:
                return error("rate_limited", "Retry later", 429)
            last_request[0] = now_monotonic
            if sample and environment:
                try:
                    environment.record(*sample)
                except UpstreamError:
                    # A storage failure must not blank the GPS display.
                    app.logger.warning("Environment reading not stored")
            now = datetime.now(timezone.utc)
            users = (int(user),) if user else (1, 2)
            def fetch(user_id):
                payload = gps.latest(user_id)
                if phone:
                    payload = phone.latest(user_id, payload)
                return enrich(location_from_gps(user_id, payload, now), naver)
            futures = [pool.submit(fetch, user_id) for user_id in users]
            locations, failed = [], False
            for future in futures:
                try:
                    locations.append(future.result())
                except UpstreamError:
                    failed = True
            if failed:
                return error("gps_unavailable", "GPS API unavailable", 503)
            now = datetime.now(timezone.utc)
            for location in locations:
                refresh_age(location, now)
            packet = pb.LocationResponse(schema_version=1, generated_at=now.isoformat().replace("+00:00", "Z"),
                                          locations=locations, poll_after_ms=POLL_AFTER_MS)
            if format_ == "protobuf":
                return Response(packet.SerializeToString(), content_type="application/x-protobuf")
            return jsonify(MessageToDict(packet, preserving_proto_field_name=True))
        finally:
            lock.release()

    return app
