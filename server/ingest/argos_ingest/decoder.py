"""Decode and check one GpsBatch protobuf message from a Pi.

Nothing is invented: an optional field the Pi left out stays absent.
"""
from datetime import datetime, timedelta, timezone
import math

from google.protobuf.message import DecodeError

from .config import MAX_SESSION_ID_BYTES
from .gps_pb2 import GpsBatch

MAX_PAYLOAD_BYTES = 1024 * 1024
MAX_BATCH_POINTS = 10000


class InvalidBatch(ValueError):
    """The message can never be stored; delivering it again would not help."""


def decode(payload):
    """Return the GpsBatch in `payload`, or raise InvalidBatch."""
    if not payload or len(payload) > MAX_PAYLOAD_BYTES:
        raise InvalidBatch("payload must contain 1 to 1048576 bytes")
    batch = GpsBatch()
    try:
        batch.ParseFromString(payload)
    except (DecodeError, UnicodeDecodeError) as exc:
        raise InvalidBatch("malformed protobuf") from exc
    if not batch.IsInitialized():
        missing = ", ".join(batch.FindInitializationErrors()[:10])
        raise InvalidBatch("missing required fields: " + missing)
    if batch.schema_version != 1:
        raise InvalidBatch("unsupported schema_version; expected 1")
    session = batch.session_id
    # Some proto2 runtimes return bytes for a malformed string field.
    if not isinstance(session, str):
        raise InvalidBatch("session_id must be valid UTF-8")
    if not session.strip() or "\x00" in session or len(session.encode()) > MAX_SESSION_ID_BYTES:
        raise InvalidBatch("session_id must be nonblank, NUL-free and at most 512 UTF-8 bytes")
    if batch.user_id <= 0:
        raise InvalidBatch("user_id must be positive")
    if len(batch.points) > MAX_BATCH_POINTS:
        raise InvalidBatch("batch exceeds 10000 points")
    for index, point in enumerate(batch.points):
        try:
            validate_point(point)
        except ValueError as exc:
            raise InvalidBatch(f"points[{index}]: {exc}") from exc
    return batch


def validate_point(point):
    """Raise ValueError for a coordinate, number or UTC time that cannot be real."""
    if point.HasField("position"):
        if not -90 <= point.position.latitude_deg <= 90:
            raise ValueError("latitude_deg out of range")
        if not -180 <= point.position.longitude_deg <= 180:
            raise ValueError("longitude_deg out of range")
    for name in ("altitude_m", "speed_kmh", "course_deg", "hdop"):
        if point.HasField(name) and not math.isfinite(getattr(point, name)):
            raise ValueError(f"{name} must be finite")
    if point.HasField("datetime_utc"):
        utc_timestamp(point.datetime_utc)


def utc_timestamp(dt):
    """Validate the stored timestamp, including carry from a fractional leap second."""
    if not 0 <= dt.second < 61:
        raise ValueError("invalid UTC second")
    minute = datetime(dt.year, dt.month, dt.day, dt.hour, dt.minute, tzinfo=timezone.utc)
    try:
        return minute + timedelta(seconds=dt.second)
    except OverflowError as exc:
        raise ValueError("UTC timestamp out of range") from exc


def point_values(point):
    """Return one point as 14 values: None for absence; explicit zero remains zero.

    Order: latitude, longitude, altitude, speed, course; UTC year, month, day,
    hour, minute, second; satellites used, fix quality, HDOP.
    """
    position = point.position if point.HasField("position") else None
    dt = point.datetime_utc if point.HasField("datetime_utc") else None
    return (
        position.latitude_deg if position is not None else None,
        position.longitude_deg if position is not None else None,
        *(getattr(point, name) if point.HasField(name) else None
          for name in ("altitude_m", "speed_kmh", "course_deg")),
        *(getattr(dt, name) if dt is not None else None
          for name in ("year", "month", "day", "hour", "minute", "second")),
        point.satellites_used,
        point.fix_quality,
        point.hdop if point.HasField("hdop") else None,
    )
