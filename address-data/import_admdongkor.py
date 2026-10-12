"""Import a pinned nationwide administrative-dong GeoJSON into PostGIS.

Default mode validates only. --download fetches the pinned data (no upstream
code is executed). --apply atomically activates the complete validated snapshot.
"""
import argparse
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path
import re
import urllib.request

import psycopg

from import_juso import connection_options


SOURCE_COMMIT = "dd1881663fcabc69b81393604e91ebf3a4202e9a"
SOURCE_DATE = date(2026, 7, 1)
FILENAME = "HangJeongDong_ver20260701.geojson"
SOURCE_URL = f"https://raw.githubusercontent.com/vuski/admdongkor/{SOURCE_COMMIT}/ver20260701/{FILENAME}"
SOURCE_BYTES = 34648875
SOURCE_GIT_BLOB = "005426a185de69ddfde6792f4e2f9252743755fe"
CACHE = Path.home() / ".local/share/argos/admdongkor/2026-07-01" / FILENAME
ATTRIBUTION = (
    "This data is derived from administrative-dong boundaries released by Statistics "
    "Korea SGIS (https://sgis.kostat.go.kr) under KOGL Type 1, modified by "
    "vuski/admdongkor (https://github.com/vuski/admdongkor), distributed under CC BY 4.0."
)


def verify_pinned(raw):
    digest = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
    if len(raw) != SOURCE_BYTES or digest != SOURCE_GIT_BLOB:
        raise ValueError("file does not match the pinned upstream Git blob")


def download(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        verify_pinned(path.read_bytes())
        return
    temporary = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(SOURCE_URL, timeout=60) as source, temporary.open("xb") as output:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
                if output.tell() > SOURCE_BYTES:
                    raise ValueError("unexpected download size")
        verify_pinned(temporary.read_bytes())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def text_field(properties, name, allow_empty=False):
    value = properties.get(name)
    if (not isinstance(value, str) or (not value.strip() and not allow_empty)
            or len(value) > 200
            or any(ord(c) < 32 or ord(c) == 127 or c in "@[]\u2028\u2029" for c in value)):
        raise ValueError(f"invalid {name}")
    value.encode("utf-8")
    return value.strip()


def geometry_json(geometry):
    if not isinstance(geometry, dict) or geometry.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("expected polygon geometry")
    if "crs" in geometry:
        raise ValueError("per-geometry CRS is unsupported")
    polygons = geometry.get("coordinates")
    if geometry["type"] == "Polygon":
        polygons = [polygons]
    if not isinstance(polygons, list) or not polygons:
        raise ValueError("empty geometry")
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise ValueError("empty polygon")
        for ring in polygon:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("invalid polygon ring")
            for coordinate in ring:
                if (not isinstance(coordinate, list) or len(coordinate) != 2
                        or any(type(v) not in (int, float) or not math.isfinite(v) for v in coordinate)
                        or not 120 <= coordinate[0] <= 135 or not 30 <= coordinate[1] <= 40):
                    raise ValueError("expected South Korean WGS84 longitude/latitude coordinates")
    return json.dumps(geometry, ensure_ascii=False, allow_nan=False)


def read_snapshot(path):
    if path.stat().st_size > 100_000_000:
        raise ValueError("oversized source")
    raw = path.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError("expected a GeoJSON FeatureCollection")
    crs = data.get("crs")
    if crs is not None and crs != {
        "type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}
    }:
        raise ValueError("source must use WGS84 CRS84 longitude/latitude")
    features = data.get("features")
    if not isinstance(features, list) or not 1 <= len(features) <= 10000:
        raise ValueError("invalid feature count")
    rows, codes, provinces = [], set(), set()
    for index, feature in enumerate(features):
        try:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("invalid feature")
            properties = feature["properties"]
            code, ministry_code = properties["adm_cd"], properties["adm_cd2"]
            if (not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code)
                    or not isinstance(ministry_code, str) or not re.fullmatch(r"[0-9]{10}", ministry_code)
                    or code in codes):
                raise ValueError("invalid or duplicate administrative code")
            codes.add(code)
            name = text_field(properties, "adm_nm")
            sido = text_field(properties, "sidonm")
            sigungu = text_field(properties, "sggnm", allow_empty=True)
            provinces.add(sido)
            rows.append((code, ministry_code, name, sido, sigungu, name.rsplit(" ", 1)[-1],
                         geometry_json(feature["geometry"])))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid feature {index}: {exc}") from None
    return rows, {"sha256": hashlib.sha256(raw).hexdigest(), "rows": len(rows),
                  "size_bytes": len(raw), "province_count": len(provinces)}


def import_snapshot(conn, path, source_date=SOURCE_DATE, source_commit=SOURCE_COMMIT, source_url=SOURCE_URL):
    rows, stats = read_snapshot(path)
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(410011,2)")
        conn.execute("SET LOCAL lock_timeout='3s'")
        current = conn.execute("""SELECT s.source_date FROM geo.administrative_sources s
            JOIN geo.administrative_active_source a ON a.source_sha256=s.sha256""").fetchone()
        if current and current[0] > source_date:
            raise ValueError("older snapshot cannot replace the active snapshot")
        existing = conn.execute("""SELECT source_date,source_commit,row_count FROM
            geo.administrative_sources WHERE sha256=%s""", (stats["sha256"],)).fetchone()
        if existing:
            if existing != (source_date, source_commit, stats["rows"]):
                raise ValueError("existing source metadata differs")
            count = conn.execute("SELECT count(*) FROM geo.administrative_areas WHERE source_sha256=%s",
                                 (stats["sha256"],)).fetchone()[0]
            if count != stats["rows"]:
                raise ValueError("existing snapshot is incomplete")
            stats["written"] = 0
        else:
            conn.execute("""CREATE TEMP TABLE adm_stage (
                adm_cd text PRIMARY KEY, adm_cd2 text, name text, sido text,
                sigungu text, dong text, geometry_json text
            ) ON COMMIT DROP""")
            with conn.cursor().copy("COPY adm_stage FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)
            conn.execute("""CREATE TEMP TABLE adm_geometries ON COMMIT DROP AS
                SELECT *,ST_GeomFromGeoJSON(geometry_json) AS geom FROM adm_stage""")
            repaired = conn.execute("SELECT count(*) FROM adm_geometries WHERE NOT ST_IsValid(geom)").fetchone()[0]
            conn.execute("""INSERT INTO geo.administrative_sources
                (sha256,source_date,source_commit,source_url,attribution,license,row_count,repaired_geometries)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (stats["sha256"], source_date, source_commit, source_url, ATTRIBUTION,
                 "CC-BY-4.0; upstream SGIS KOGL Type 1", stats["rows"], repaired))
            # Repair invalid topology only. Keep all original vertices and record
            # repairs; reject empty/collapsed polygons via table constraints.
            result = conn.execute("""INSERT INTO geo.administrative_areas
                SELECT %s,adm_cd,adm_cd2,name,sido,sigungu,dong,
                    ST_Multi(ST_CollectionExtract(CASE WHEN ST_IsValid(geom) THEN geom
                        ELSE ST_MakeValid(geom) END,3)), NOT ST_IsValid(geom)
                FROM adm_geometries""", (stats["sha256"],))
            stats.update(written=result.rowcount, repaired_geometries=repaired)
        # Existing snapshots are retained. Readers see one complete version;
        # activation and imported rows commit together, without touching GPS.
        conn.execute("""INSERT INTO geo.administrative_active_source VALUES (true,%s)
            ON CONFLICT(singleton) DO UPDATE SET source_sha256=excluded.source_sha256""", (stats["sha256"],))
    conn.execute("ANALYZE geo.administrative_areas")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", default=CACHE)
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--docker-container")
    args = parser.parse_args()
    try:
        if args.download:
            download(args.file)
        verify_pinned(args.file.read_bytes())
        if args.apply:
            with psycopg.connect(**connection_options(args.docker_container), autocommit=True) as conn:
                stats = import_snapshot(conn, args.file)
        else:
            _, stats = read_snapshot(args.file)
        print(json.dumps({"mode": "imported" if args.apply else "validated",
                          "source_date": str(SOURCE_DATE), "source_commit": SOURCE_COMMIT,
                          **stats}, ensure_ascii=False))
    except (OSError, ValueError, psycopg.Error) as exc:
        # Connection errors can contain credentials; never echo connection data.
        raise SystemExit(f"Import failed ({type(exc).__name__}); transaction rolled back if active.") from None


if __name__ == "__main__":
    main()
