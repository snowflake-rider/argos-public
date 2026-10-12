from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import Mock, patch

import psycopg

from argos_api.app import create_app


TOKEN = "a" * 64
AUTH = {"Authorization": "Bearer " + TOKEN}


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 11, 6, 0, tzinfo=timezone.utc).astimezone(tz)


NOW = FrozenDatetime.now(timezone.utc)


class LatestBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.client = create_app(self.store, TOKEN).test_client()
        self.row = {
            "user_id": 1, "session_id": "sample", "batch_id": 9007199254740993,
            "point_index": 0, "recorded_at": NOW, "received_at": NOW,
            "latitude_deg": 0.0, "longitude_deg": 0.0, "altitude_m": None,
            "speed_kmh": 0.0, "course_deg": None, "satellites_used": 8,
            "fix_quality": 1, "hdop": None,
        }
        self.store.latest.return_value = self.row

    def get(self, query="user_id=1"):
        return self.client.get("/v1/gps/latest?" + query, headers=AUTH)

    def test_required_integer_filter_and_no_extra_parameters(self):
        for query in ("", "user_id=", "user_id=0", "user_id=-1", "user_id=1.0",
                      "user_id=2147483648", "user_id=1&user_id=2", "user_id=1&limit=1",
                      "user_id=1&cursor=x", "user_id=1%20OR%20true", "user_id=" + "9" * 30):
            with self.subTest(query=query):
                self.assertEqual(self.get(query).status_code, 400)
        self.store.latest.assert_not_called()

    def test_unknown_and_empty_users_are_distinct(self):
        self.store.latest.return_value = None
        response = self.get()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json["error"]["code"], "not_found")
        self.store.latest.return_value = {"user_id": 2, "batch_id": None}
        response = self.get("user_id=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"user_id": 2, "point": None, "has_fix": False,
                                         "age_seconds": None, "stale": True,
                                         "address": {"status": "no_data"}})
        self.store.latest.assert_called_with(2)

    def test_freshness_zero_coordinates_and_large_batch_ids(self):
        with patch("argos_api.app.datetime", FrozenDatetime):
            for age, expected in ((0, False), (9.999, False), (10, True), (3600, True), (-1, True)):
                with self.subTest(age=age):
                    self.row["recorded_at"] = NOW - timedelta(seconds=age)
                    response = self.get()
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json["age_seconds"], age)
                    self.assertEqual(response.json["stale"], expected)
                    self.assertTrue(response.json["has_fix"])
                    self.assertEqual(response.json["point"]["latitude_deg"], 0)
                    self.assertEqual(response.json["point"]["speed_kmh"], 0)
                    self.assertEqual(response.json["point"]["batch_id"], "9007199254740993")
                    self.assertTrue(response.json["point"]["recorded_at"].endswith("Z"))

    def test_missing_time_and_missing_fix_remain_explicit(self):
        self.row.update(recorded_at=None, latitude_deg=None, longitude_deg=None,
                        speed_kmh=None, fix_quality=0)
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json["age_seconds"])
        self.assertTrue(response.json["stale"])
        self.assertFalse(response.json["has_fix"])
        self.assertIsNone(response.json["point"]["recorded_at"])
        self.assertIsNone(response.json["point"]["latitude_deg"])

    def test_auth_methods_head_and_cache(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            response = self.client.get("/v1/gps/latest?user_id=1", headers=headers)
            self.assertEqual(response.status_code, 401)
        for method in ("post", "put", "patch", "delete", "options"):
            self.assertEqual(getattr(self.client, method)("/v1/gps/latest?user_id=1", headers=AUTH).status_code, 405)
        self.store.latest.assert_not_called()
        head = self.client.head("/v1/gps/latest?user_id=1", headers=AUTH)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.data, b"")
        self.assertEqual(head.headers["Cache-Control"], "no-store")

    def test_address_is_separate_from_original_gps_and_keeps_stale_state(self):
        self.row["address"] = {"status": "nearby", "road_address": "경기도 고양시 일산동구 중앙로 1234",
                               "display_address": "중앙로 1234", "distance_m": 35.0,
                               "match_type": "nearest_entrance", "source": "juso_position_summary",
                               "source_month": "2026-09", "source_sha256": "a" * 64}
        self.row["recorded_at"] = NOW - timedelta(days=1)
        with patch("argos_api.app.datetime", FrozenDatetime):
            result = self.get().json
        self.assertEqual(result["address"], self.row["address"])
        self.assertNotIn("address", result["point"])
        self.assertEqual(result["point"]["latitude_deg"], 0)
        self.assertTrue(result["stale"])

    def test_database_errors_do_not_expose_connection_details(self):
        self.store.latest.side_effect = psycopg.OperationalError("secret connection details")
        response = self.get()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["Retry-After"], "5")
        self.assertNotIn("secret", response.text)
