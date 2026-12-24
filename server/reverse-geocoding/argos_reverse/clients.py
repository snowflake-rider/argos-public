"""Bounded reads; no response bodies, coordinates or credentials in logs."""
import http.client
import json
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

import psycopg

from .config import read_env
from . import location_pb2 as pb


class UpstreamError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward credentials to a redirected endpoint.


def read_json(request, limit, timeout, opener=None):
    opener = opener or urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            if response.status != 200:
                raise UpstreamError("unexpected upstream status")
            header = response.getheader("Content-Length")
            length = int(header) if header is not None else None
            if length is not None and not 0 <= length <= limit:
                raise UpstreamError("invalid upstream length")
            raw = response.read(limit + 1)
        # A bounded read can return short at EOF, even after a complete JSON object.
        if len(raw) > limit or (length is not None and len(raw) != length):
            raise UpstreamError("invalid upstream length")
        value = json.loads(raw)
    except (http.client.HTTPException, ValueError, RecursionError):
        raise UpstreamError("invalid upstream response") from None
    if not isinstance(value, dict):
        raise UpstreamError("invalid upstream object")
    return value


class GpsClient:
    def __init__(self, token):
        self.token = token

    def latest(self, user_id):
        request = urllib.request.Request(
            f"http://127.0.0.1:8767/v1/gps/latest?user_id={user_id}",
            headers={"Authorization": "Bearer " + self.token, "Accept": "application/json"},
        )
        try:
            return read_json(request, 32768, 4)
        except (OSError, ValueError):
            raise UpstreamError("GPS API unavailable") from None


class NaverClient:
    URL = "https://maps.apigw.ntruss.com/map-reversegeocode/v2/gc"

    def __init__(self, env_file):
        self.env_file = Path(env_file)

    def credentials(self):
        # Reload keys on each request so initial setup needs no service restart.
        try:
            settings = read_env(self.env_file)
        except (OSError, ValueError):
            return None
        values = tuple(settings.get(key, "") for key in
                       ("NAVER_MAPS_CLIENT_ID", "NAVER_MAPS_CLIENT_SECRET"))
        if not all(value and value.isascii() and not any(c.isspace() for c in value) for value in values):
            return None
        return values

    def reverse(self, latitude, longitude):
        credentials = self.credentials()
        if credentials is None:
            return pb.NOT_CONFIGURED, None
        query = urllib.parse.urlencode({"coords": f"{longitude:.8f},{latitude:.8f}",
                                      "sourcecrs": "EPSG:4326", "output": "json",
                                      "orders": "roadaddr,addr,admcode,legalcode"})
        request = urllib.request.Request(self.URL + "?" + query, headers={
            "x-ncp-apigw-api-key-id": credentials[0],
            "x-ncp-apigw-api-key": credentials[1], "Accept": "application/json",
        })
        try:
            return pb.OK, read_json(request, 65536, 4)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                return pb.AUTH_ERROR, None
            if error.code == 429:
                return pb.RATE_LIMITED, None
            return pb.UPSTREAM_ERROR, None
        except (OSError, ValueError, UpstreamError):
            return pb.UPSTREAM_ERROR, None


class EnvironmentStore:
    """Appends STM32 room readings to app.environment using an insert-only role."""

    def __init__(self, env_file):
        self.env_file = Path(env_file)

    def record(self, temperature_c, humidity_pct, light_pct):
        try:
            password = read_env(self.env_file)["ARGOS_ENVIRONMENT_DB_PASSWORD"]
            with psycopg.connect(host="127.0.0.1", port=5432, dbname="argos", user="argos_environment_writer",
                                 password=password, connect_timeout=2) as db:
                db.execute("SET LOCAL statement_timeout='3s'")
                db.execute("INSERT INTO app.environment (device,temperature_c,humidity_pct,light_pct) "
                           "VALUES ('stm32',%s,%s,%s)", (temperature_c, humidity_pct, light_pct))
        except (OSError, ValueError, KeyError, psycopg.Error):
            raise UpstreamError("environment database unavailable") from None
