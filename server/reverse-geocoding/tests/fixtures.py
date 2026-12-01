from datetime import datetime, timezone


def gps(user=1, fix=True, timestamp=None):
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"user_id": user, "has_fix": fix, "stale": True,
            "point": {"session_id": "synthetic-test", "batch_id": "9007199254740993",
                      "point_index": 0, "recorded_at": timestamp or now, "received_at": now,
                      "latitude_deg": 37.5 if fix else None, "longitude_deg": 127.0 if fix else None,
                      "altitude_m": None, "speed_kmh": 8.2, "course_deg": 45,
                      "satellites_used": 9, "fix_quality": 1 if fix else 0, "hdop": 1.2}}


def naver_result(kind="roadaddr"):
    # Entirely synthetic address. Never sent to a real database or the provider.
    return {"name": kind, "code": {"id": "4113110100", "type": "L"},
            "region": {"area1": {"name": "경기도"}, "area2": {"name": "테스트시"},
                       "area3": {"name": "시험동"}, "area4": {"name": ""}},
            "land": {"name": "테스트로", "number1": "10", "number2": "2", "type": "1",
                     "addition0": {"type": "building", "value": "시험건물"},
                     "addition1": {"type": "zipcode", "value": "12345"},
                     "addition2": {"type": "roadGroupCode", "value": "411313123456"}}}


def naver_payload():
    return {"status": {"code": 0}, "results": [naver_result(k) for k in ("roadaddr", "addr", "admcode", "legalcode")]}
