"""Validate/import the official 18-column Juso 위치정보요약DB monthly TXT file.

No network geocoder is used. Default mode validates only. --apply imports an
atomic snapshot via PostgreSQL COPY; existing newer rows are never replaced.
"""
import argparse
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

import psycopg


def month(value):
    if not re.fullmatch(r"\d{4}-\d{2}", value):
        raise ValueError("source month must be YYYY-MM")
    return date.fromisoformat(value + "-01")


def parse_row(line):
    fields = line.rstrip("\r\n").split("|")
    if len(fields) == 19 and fields[-1] == "":
        fields.pop()
    if len(fields) != 18:
        raise ValueError("expected the 18-column position summary layout")
    if any(any(ord(c) < 32 or ord(c) == 127 for c in field) for field in fields):
        raise ValueError("control character in source field")
    sg, entrance, legal, sido, city, town, road_code, road, under, main, sub = fields[:11]
    for value, size in ((sg, 5), (legal, 10), (road_code, 12)):
        if not re.fullmatch(r"[0-9]{" + str(size) + "}", value):
            raise ValueError("invalid official address code")
    if not road_code.startswith(sg) or not legal.startswith(sg):
        raise ValueError("inconsistent region codes")
    if not entrance.isascii() or not entrance.isdecimal() or len(entrance) > 10:
        raise ValueError("invalid entrance serial")
    if under not in ("0", "1", "2", "3") or not re.fullmatch(r"[0-9]{1,5}", main):
        raise ValueError("invalid building number or level")
    if not re.fullmatch(r"[0-9]{0,5}", sub) or int(main) == 0:
        raise ValueError("invalid building number")
    if not sido.strip() or not city.strip() or not road.strip():
        raise ValueError("missing address name")
    building_main, building_sub = int(main), int(sub or 0)
    # Withheld locations are absent or zero in source data; never geocode them.
    x, y = fields[16:18]
    if not x.strip() and not y.strip():
        return None
    try:
        x, y = float(x), float(y)
    except ValueError:
        raise ValueError("invalid projected coordinates") from None
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("nonfinite projected coordinates")
    if x == y == 0:
        return None
    # Catch common wrong-layout, degree/projected, and swapped-axis imports.
    if not 600000 <= x <= 1400000 or not 1300000 <= y <= 2200000:
        raise ValueError("coordinates outside South Korea UTM-K bounds")
    number = str(building_main) + (f"-{building_sub}" if building_sub else "")
    level = {"0": "", "1": "지하", "2": "공중", "3": "수상"}[under]
    local_town = town.strip() if town.strip().endswith(("읍", "면")) else ""
    full = " ".join(v for v in (sido.strip(), city.strip(), local_town, road.strip(), level, number) if v)
    display = " ".join(v for v in (road.strip(), level, number) if v)
    return (road_code, under, building_main, building_sub, legal, sg, entrance,
            full, display, x, y)


def read_rows(path, encoding):
    with path.open(encoding=encoding) as source:
        for number, line in enumerate(source, 1):
            try:
                yield parse_row(line.lstrip("\ufeff") if number == 1 else line)
            except ValueError as exc:
                # No raw source rows (which may contain addresses) in errors.
                raise ValueError(f"line {number}: {exc}") from None


def validate(path, encoding):
    count = missing = 0
    provinces = set()
    for row in read_rows(path, encoding):
        if row is None:
            missing += 1
        else:
            count += 1
            provinces.add(row[5][:2])
    if not count:
        raise ValueError("no address rows with usable coordinates")
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {"sha256": digest, "rows": count, "missing_coordinates": missing,
            "province_codes": sorted(provinces)}


def import_snapshot(conn, path, source_month, encoding="cp949"):
    stats = validate(path, encoding)
    with conn.transaction():
        # Serialize administrative imports without locking GPS tables.
        conn.execute("SELECT pg_advisory_xact_lock(410011, 1)")
        conn.execute("""CREATE TEMP TABLE juso_stage (
            road_code text, underground text, building_main integer, building_sub integer,
            legal_code text, sigungu_code text, entrance_id text, road_address text,
            display_address text, x double precision, y double precision,
            PRIMARY KEY(road_code, underground, building_main, building_sub, legal_code)
        ) ON COMMIT DROP""")
        with conn.cursor().copy("COPY juso_stage FROM STDIN") as copy:
            for row in read_rows(path, encoding):
                if row is not None:
                    copy.write_row(row)
        # Ensure the validated file did not change while it was being copied.
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != stats["sha256"]:
                raise ValueError("source changed during import")
        conn.execute("""INSERT INTO geo.address_sources
            (sha256, source_month, filename, row_count, missing_coordinates)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT(sha256) DO NOTHING""",
            (stats["sha256"], source_month, path.name, stats["rows"], stats["missing_coordinates"]))
        recorded = conn.execute("SELECT source_month FROM geo.address_sources WHERE sha256=%s",
                                (stats["sha256"],)).fetchone()[0]
        if recorded != source_month:
            raise ValueError("this file was already imported with a different source month")
        result = conn.execute("""INSERT INTO geo.road_addresses AS old
            SELECT road_code, underground, building_main, building_sub, legal_code,
                   sigungu_code, entrance_id, road_address, display_address,
                   ST_Transform(ST_SetSRID(ST_MakePoint(x,y),5179),4326)::geography,
                   %s::date, %s FROM juso_stage
            ON CONFLICT(road_code, underground, building_main, building_sub, legal_code)
            DO UPDATE SET sigungu_code=excluded.sigungu_code, entrance_id=excluded.entrance_id,
                road_address=excluded.road_address, display_address=excluded.display_address,
                location=excluded.location, source_month=excluded.source_month,
                source_sha256=excluded.source_sha256
            WHERE excluded.source_month >= old.source_month""", (source_month, stats["sha256"]))
        stats["written"] = result.rowcount
    conn.execute("ANALYZE geo.road_addresses")
    return stats


def connection_options(container):
    if not container:
        return {}  # Standard libpq PG* environment or ~/.pgpass.
    info = json.loads(subprocess.check_output(["docker", "inspect", container]))[0]
    env = dict(v.split("=", 1) for v in info["Config"]["Env"] if "=" in v)
    port = info["NetworkSettings"]["Ports"]["5432/tcp"][0]
    if port["HostIp"] not in ("127.0.0.1", "0.0.0.0"):
        raise ValueError("expected PostgreSQL on local loopback")
    return {"host": "127.0.0.1", "port": port["HostPort"], "dbname": "argos",
            "user": env["POSTGRES_USER"], "password": env["POSTGRES_PASSWORD"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+", help="extracted monthly TXT files; not ZIP or change records")
    parser.add_argument("--source-month", required=True, type=month)
    parser.add_argument("--encoding", choices=("cp949", "utf-8-sig"), default="cp949")
    parser.add_argument("--apply", action="store_true", help="write validated rows to the database")
    parser.add_argument("--docker-container", help="read local PostgreSQL credentials in memory from this container")
    args = parser.parse_args()
    try:
        checked = [validate(path, args.encoding) for path in args.files]
        if args.apply:
            with psycopg.connect(**connection_options(args.docker_container), autocommit=True) as conn:
                for path in args.files:
                    result = import_snapshot(conn, path, args.source_month, args.encoding)
                    print(json.dumps({"mode": "imported", **result}, ensure_ascii=False), flush=True)
        else:
            for result in checked:
                print(json.dumps({"mode": "validated", **result}, ensure_ascii=False))
    except (ValueError, OSError, psycopg.Error) as exc:
        # PostgreSQL connection errors can include credentials/connection details.
        raise SystemExit(f"Import failed ({type(exc).__name__}); transaction rolled back if active.") from None


if __name__ == "__main__":
    main()
