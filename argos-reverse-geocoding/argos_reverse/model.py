from datetime import datetime, timezone
import math

from .clients import UpstreamError
from . import location_pb2 as pb


POLL_AFTER_MS = 10000
STALE_AFTER_SECONDS = 10
ADDRESS_LIMITS = {"road_address": 384, "lot_address": 384, "administrative_area": 256,
                  "legal_area": 256, "building_name": 192, "postal_code": 16,
                  "road_name": 192, "building_main_number": 16, "building_sub_number": 16,
                  "province": 96, "city_district": 128, "town": 96, "village": 96,
                  "administrative_code": 16, "legal_code": 16, "road_code": 16}


def clean_text(value, maximum=4096):
    if not isinstance(value, str) or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("invalid text")
    if len(value.encode("utf-8")) > maximum:
        raise ValueError("oversized text")
    return value.strip()


def bounded_text(value, maximum):
    value = clean_text(value)
    encoded = value.encode("utf-8")
    if len(encoded) <= maximum:
        return value, False
    return encoded[:maximum - 3].decode("utf-8", errors="ignore") + "...", True


def number(value, low=None, high=None):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or (low is not None and value < low) or (high is not None and value > high)):
        raise ValueError("invalid numeric field")
    return value


def unsigned(value, maximum=4294967295):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("invalid integer field")
    return value


def utc_time(value):
    clean_text(value, 40)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp lacks timezone")
    return parsed.astimezone(timezone.utc)


def refresh_age(location, now):
    """Account for upstream latency before describing a fix as live."""
    if location.HasField("point") and location.point.HasField("recorded_at"):
        location.age_seconds = (now - utc_time(location.point.recorded_at)).total_seconds()
        location.stale = not 0 <= location.age_seconds < STALE_AFTER_SECONDS
    if location.has_fix:
        location.state = pb.STALE if location.stale else pb.LIVE


def location_from_gps(user_id, payload, now):
    try:
        if (not isinstance(payload, dict) or type(payload.get("user_id")) is not int
                or payload["user_id"] != user_id or type(payload.get("has_fix")) is not bool
                or type(payload.get("stale")) is not bool):
            raise ValueError("invalid GPS envelope")
        location = pb.Location(user_id=user_id, state=pb.NO_DATA, has_fix=False, stale=True,
                               display_text="No GPS data")
        location.address.CopyFrom(pb.Address(status=pb.NOT_REQUESTED, provider="naver",
                                             selected_kind=pb.NONE, truncated=False))
        source = payload["point"]
        if source is None:
            return location
        batch = source["batch_id"]
        if isinstance(batch, str) and batch.isascii() and batch.isdecimal() and len(batch) <= 20:
            batch = int(batch)
        # Samples outside an iOS ride have no session; the board does not display this field.
        point = pb.GpsPoint(session_id=clean_text(source["session_id"] or "", 512),
                            batch_id=unsigned(batch, 18446744073709551615),
                            point_index=unsigned(source["point_index"]),
                            received_at=clean_text(source["received_at"], 40))
        utc_time(point.received_at)
        for field in ("altitude_m", "speed_kmh", "course_deg", "hdop"):
            if source.get(field) is not None:
                setattr(point, field, number(source[field]))
        for field in ("satellites_used", "fix_quality"):
            if source.get(field) is not None:
                setattr(point, field, unsigned(source[field]))
        for field, bound in (("latitude_deg", 90), ("longitude_deg", 180)):
            if source.get(field) is not None:
                setattr(point, field, number(source[field], -bound, bound))
        if source.get("recorded_at") is not None:
            point.recorded_at = clean_text(source["recorded_at"], 40)
            location.age_seconds = (now - utc_time(point.recorded_at)).total_seconds()
            location.stale = not 0 <= location.age_seconds < STALE_AFTER_SECONDS
        location.has_fix = payload["has_fix"] and point.HasField("latitude_deg") and point.HasField("longitude_deg")
        location.point.CopyFrom(point)
        if not location.has_fix:
            location.state, location.display_text = pb.NO_FIX, "No valid GPS fix"
        else:
            location.state = pb.STALE if location.stale else pb.LIVE
            location.display_text = f"{point.latitude_deg:.6f}, {point.longitude_deg:.6f}"
        return location
    except (KeyError, TypeError, ValueError, OverflowError):
        raise UpstreamError("invalid GPS response") from None


def parse_address(payload):
    address = pb.Address(status=pb.NO_RESULTS, provider="naver", selected_kind=pb.NONE, truncated=False)
    status = payload["status"]["code"]
    if type(status) is not int or status not in (0, 3):
        raise ValueError("provider status")
    if status == 3:
        return address
    results = payload["results"]
    if not isinstance(results, list) or len(results) > 4:
        raise ValueError("provider results")
    by_kind = {}
    for result in results:
        kind = result["name"]
        if kind not in ("roadaddr", "addr", "admcode", "legalcode") or kind in by_kind:
            raise ValueError("unknown or repeated provider result")
        region = result["region"]
        parts = [clean_text(region.get(f"area{i}", {}).get("name", "")) for i in range(1, 5)]
        land = result.get("land", {})
        if not isinstance(land, dict):
            raise ValueError("invalid land information")
        by_kind[kind] = (result, parts, land)

    def assign(field, value):
        if value:
            text, truncated = bounded_text(value, ADDRESS_LIMITS[field])
            setattr(address, field, text)
            address.truncated |= truncated

    def building_number(land):
        main, sub = (clean_text(land.get(key, "")) for key in ("number1", "number2"))
        return main + ("-" + sub if sub and sub != "0" else "") if main else ""

    for kind, (result, parts, land) in by_kind.items():
        if kind in ("admcode", "legalcode"):
            assign("administrative_area" if kind == "admcode" else "legal_area", " ".join(p for p in parts if p))
            assign("administrative_code" if kind == "admcode" else "legal_code", result.get("code", {}).get("id", ""))
        elif kind == "addr":
            num = building_number(land)
            if num:
                prefix = "산" if str(land.get("type", "")) == "2" else ""
                assign("lot_address", " ".join([p for p in parts if p] + [prefix + num]))
        elif kind == "roadaddr":
            road = clean_text(land.get("name", ""))
            num = building_number(land)
            if road and num:
                region_parts = parts[:2] + ([parts[2]] if parts[2].endswith(("읍", "면")) else [])
                assign("road_address", " ".join([p for p in region_parts if p] + [road, num]))
                for field, value in (("road_name", road), ("building_main_number", land.get("number1", "")),
                                     ("building_sub_number", land.get("number2", ""))):
                    assign(field, value)
                for i in range(3):
                    addition = land.get(f"addition{i}", {})
                    field = {"building": "building_name", "zipcode": "postal_code", "roadGroupCode": "road_code"}.get(addition.get("type"))
                    if field:
                        assign(field, addition.get("value", ""))
    for field, kind, enum in (("road_address", "roadaddr", pb.ROAD), ("lot_address", "addr", pb.LOT),
                               ("administrative_area", "admcode", pb.ADMINISTRATIVE), ("legal_area", "legalcode", pb.LEGAL)):
        if address.HasField(field):
            address.status, address.selected_kind = pb.OK, enum
            for name, value in zip(("province", "city_district", "town", "village"), by_kind[kind][1]):
                assign(name, value)
            break
    return address


def enrich(location, naver):
    if not location.has_fix:
        return location
    status, payload = naver.reverse(location.point.latitude_deg, location.point.longitude_deg)
    location.address.status = status
    if status != pb.OK:
        return location
    try:
        address = parse_address(payload)
        location.address.CopyFrom(address)
        if address.status == pb.OK:
            field = {pb.ROAD: "road_address", pb.LOT: "lot_address", pb.ADMINISTRATIVE: "administrative_area", pb.LEGAL: "legal_area"}[address.selected_kind]
            location.display_text, truncated = bounded_text(getattr(address, field), 240)
            location.address.truncated |= truncated
    except (KeyError, TypeError, ValueError, AttributeError):
        location.address.CopyFrom(pb.Address(status=pb.UPSTREAM_ERROR, provider="naver", selected_kind=pb.NONE, truncated=False))
    return location
