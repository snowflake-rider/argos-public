#!/usr/bin/env python3
"""data/ 폴더에 쌓인 기존 JSON 파일을 SQLite 데이터베이스로 옮긴다.

logger.py가 만든 JSON은 C 프로그램과 칸 이름이 다르다. 여기서 맞춰준다.
    recorded_at       -> recorded_at_ms   (파이 자신의 시계)
    gps_time_utc      -+
    gps_date_ddmmyy   -+-> ts_ms          (GPS가 알려준 UTC 시각)
    raw_nmea          -> nmea 표에 따로

파일 이름에서 세션 id를 꺼낸다:
    20261006T112255Z-547c48_20261006T1122.json
    ^^^^^^^^^^^^^^^^^^^^^^^ 이 부분

사용법:
    python3 backfill.py [데이터폴더] [데이터베이스파일] [--with-nmea]
"""
import glob
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

INSERT_FIX = """
INSERT INTO fix (session, source, ts_ms, recorded_at_ms, fix_valid,
                 latitude, longitude, altitude_m, speed_kmh, course_deg,
                 satellites_used, hdop, fix_quality, connected, nmea_fresh)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
"""


def recorded_at_ms(value):
    """ "2026-10-07T05:55:06.727+00:00" -> 1970년부터 센 밀리초. 모르면 None."""
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(value).timestamp() * 1000)
    except ValueError:
        return None


def gps_ts_ms(time_utc, date_ddmmyy):
    """NMEA의 시각과 날짜를 합쳐 1970년부터 센 밀리초로 바꾼다. 모르면 None.

    time_utc    "055506.00"  -> 05시 55분 06.00초 (UTC)
    date_ddmmyy "071026"     -> 2026년 10월 7일

    NMEA는 연도를 두 자리로만 보내서, 2000을 더해 2026년으로 읽는다.
    """
    if not time_utc or not date_ddmmyy:
        return None
    try:
        hh, mm = int(time_utc[0:2]), int(time_utc[2:4])
        ss = float(time_utc[4:])
        day, month, year = (
            int(date_ddmmyy[0:2]),
            int(date_ddmmyy[2:4]),
            2000 + int(date_ddmmyy[4:6]),
        )
        whole = datetime(
            year, month, day, hh, mm, int(ss), tzinfo=timezone.utc
        ).timestamp()
        return int(whole * 1000 + round((ss - int(ss)) * 1000))
    except (ValueError, IndexError):
        return None


def as_int_or_none(value):
    """True/False를 1/0으로, 없으면 None으로 바꾼다."""
    return None if value is None else (1 if value else 0)


def session_of(path):
    return os.path.basename(path).split("_")[0]


def main(data_dir, db_path, with_nmea):
    con = sqlite3.connect(db_path)
    # 표는 C 프로그램이 만든 것과 똑같아야 한다. 여기서는 만들지 않고, 없으면 알려준다.
    exists = con.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='fix'"
    ).fetchone()[0]
    if not exists:
        print(
            f"'{db_path}'에 fix 표가 없다. gps-sensor-c를 한 번 실행해서 표를 만든 뒤에 다시 돌려라.",
            file=sys.stderr,
        )
        return 1

    files = sorted(glob.glob(os.path.join(data_dir, "*.json")))
    rows_total = nmea_total = skipped = 0

    for path in files:
        try:
            with open(path) as handle:
                points = json.load(handle)
        except (json.JSONDecodeError, OSError) as exc:
            print(f"  건너뜀 {os.path.basename(path)}: {exc}", file=sys.stderr)
            skipped += 1
            continue

        # latest.json처럼 목록이 아닌 파일은 측정 기록이 아니므로 건너뛴다.
        if not isinstance(points, list):
            skipped += 1
            continue

        session = session_of(path)
        cur = con.cursor()
        for point in points:
            if not isinstance(point, dict):
                continue
            hdop = point.get("hdop")
            cur.execute(
                INSERT_FIX,
                (
                    session,
                    "logger.py",
                    gps_ts_ms(point.get("gps_time_utc"), point.get("gps_date_ddmmyy")),
                    recorded_at_ms(point.get("recorded_at")),
                    1 if point.get("fix_valid") else 0,
                    point.get("latitude"),
                    point.get("longitude"),
                    point.get("altitude_m"),
                    point.get("speed_kmh"),
                    point.get("course_deg"),
                    point.get("satellites_used") or 0,
                    # hdop은 0일 수가 없는 값이라서, 0이면 모른다는 뜻으로 보고 NULL로 둔다.
                    hdop if hdop else None,
                    point.get("fix_quality") or 0,
                    as_int_or_none(point.get("connected")),
                    as_int_or_none(point.get("nmea_fresh")),
                ),
            )
            rows_total += 1

            if with_nmea:
                fix_id = cur.lastrowid
                sentences = point.get("raw_nmea") or []
                cur.executemany(
                    "INSERT INTO nmea (fix_id, sentence) VALUES (?,?)",
                    [(fix_id, s) for s in sentences],
                )
                nmea_total += len(sentences)
        # 파일 하나를 한 덩어리로 묶어서 저장한다.
        con.commit()

    # WAL 기록장에 쌓인 것을 본 파일로 옮기고 기록장을 비운다.
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()

    print(f"{len(files) - skipped}개 파일에서 측정값 {rows_total}개를 {db_path}에 넣었다.")
    if with_nmea:
        print(f"NMEA 문장 {nmea_total}개도 함께 넣었다.")
    if skipped:
        print(f"건너뛴 파일: {skipped}개")
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(
        main(
            args[0] if len(args) > 0 else "data",
            args[1] if len(args) > 1 else "gps.db",
            "--with-nmea" in sys.argv,
        )
    )
