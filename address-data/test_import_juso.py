"""Synthetic fixtures only; never import these into the Argos database."""
from datetime import date
import os
from pathlib import Path
import tempfile
import unittest
import uuid

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from import_juso import import_snapshot, month, parse_row, validate


def fixture(x=950000, y=1950000, road="테스트로", number="10"):
    return "|".join(["41131", "1", "4113110100", "경기도", "테스트시", "테스트동",
                     "411313123456", road, "0", number, "0", "시험건물", "12345",
                     "주택", "0", "테스트동", str(x), str(y)])


class ParseTests(unittest.TestCase):
    def test_official_layout_and_compact_korean_address(self):
        row = parse_row(fixture() + "|\r\n")
        self.assertEqual(row[7:9], ("경기도 테스트시 테스트로 10", "테스트로 10"))
        self.assertEqual(month("2026-09"), date(2026, 9, 1))
        for value in ("2026-9", "2026-13", "bad"):
            with self.assertRaises(ValueError):
                month(value)

    def test_withheld_coordinates_and_invalid_layouts(self):
        self.assertIsNone(parse_row(fixture(0, 0)))
        self.assertIsNone(parse_row(fixture("", "")))
        for row in (fixture(127, 37), fixture(float("nan"), 1950000), fixture(1950000, 950000),
                    fixture() + "|extra", fixture(road="bad\troad"), fixture(number="0")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                parse_row(row)

    def test_cp949_file_and_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.txt"
            path.write_text(fixture() + "\n" + fixture(0, 0), encoding="cp949")
            stats = validate(path, "cp949")
            self.assertEqual(stats["rows"], 1)
            self.assertEqual(stats["missing_coordinates"], 1)
            self.assertEqual(stats["province_codes"], ["41"])
            self.assertEqual(len(stats["sha256"]), 64)


@unittest.skipUnless(os.getenv("ARGOS_TEST_ADMIN_DSN"), "requires a disposable PostgreSQL database")
class SpatialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = psycopg.connect(os.environ["ARGOS_TEST_ADMIN_DSN"], autocommit=True)
        cls.name = "argos_address_test_" + uuid.uuid4().hex
        cls.admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.name)))
        cls.addClassCleanup(cls.cleanup_database)
        cls.conn = psycopg.connect(make_conninfo(os.environ["ARGOS_TEST_ADMIN_DSN"], dbname=cls.name),
                                    autocommit=True)
        cls.addClassCleanup(cls.conn.close)
        cls.conn.execute("CREATE EXTENSION postgis")
        cls.conn.execute(Path(__file__).with_name("schema.sql").read_text())

    @classmethod
    def cleanup_database(cls):
        cls.admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.name)))
        cls.admin.close()

    def setUp(self):
        self.conn.execute("TRUNCATE geo.road_addresses, geo.address_sources")
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "synthetic.txt"
        self.x, self.y = self.conn.execute("""SELECT ST_X(g), ST_Y(g) FROM (
            SELECT ST_Transform(ST_SetSRID(ST_MakePoint(127,37.5),4326),5179) AS g) s""").fetchone()

    def seed(self, road="테스트로", source_month=date(2026,9,1)):
        self.path.write_text(fixture(self.x, self.y, road), encoding="cp949")
        return import_snapshot(self.conn, self.path, source_month)

    def lookup(self, lat=37.5, lon=127):
        return self.conn.execute("SELECT geo.lookup_road_address(%s,%s)", (lat, lon)).fetchone()[0]

    def test_coordinate_transform_nearest_and_provenance(self):
        self.assertEqual(self.lookup(), {"status": "not_loaded"})
        stats = self.seed()
        result = self.lookup()
        self.assertEqual(result["status"], "nearby")
        self.assertEqual(result["match_type"], "nearest_entrance")
        self.assertEqual(result["source_month"], "2026-09")
        self.assertEqual(result["source_sha256"], stats["sha256"])
        self.assertEqual(result["road_address"], "경기도 테스트시 테스트로 10")
        self.assertLess(result["distance_m"], 0.1)
        self.assertEqual(self.lookup(0,0), {"status": "no_match"})
        self.assertEqual(self.lookup(91,0), {"status": "no_match"})
        self.assertIsNone(self.lookup(None,None))

    def test_radius_stops_distant_address_matches(self):
        self.seed()
        lat, lon = self.conn.execute("""SELECT ST_Y(g::geometry),ST_X(g::geometry)
            FROM (SELECT ST_Project(ST_SetSRID(ST_MakePoint(127,37.5),4326)::geography,
                                   110, 0) AS g) s""").fetchone()
        self.assertEqual(self.lookup(lat,lon), {"status": "no_match"})

    def test_atomic_duplicate_rejection_and_idempotent_reimport(self):
        stats = self.seed()
        again = self.seed()
        self.assertEqual(stats["sha256"], again["sha256"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM geo.road_addresses").fetchone()[0], 1)
        duplicate = fixture(self.x, self.y, "중복로", "20")
        self.path.write_text(duplicate + "\n" + duplicate, encoding="cp949")
        with self.assertRaises(psycopg.errors.UniqueViolation):
            import_snapshot(self.conn, self.path, date(2026,9,1))
        self.assertEqual(self.lookup()["display_address"], "테스트로 10")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM geo.address_sources").fetchone()[0], 1)

    def test_older_data_cannot_replace_newer_source(self):
        self.seed()
        result = self.seed("이전로", date(2026,8,1))
        self.assertEqual(result["written"], 0)
        self.assertEqual(self.lookup()["display_address"], "테스트로 10")

    def test_reader_can_lookup_but_cannot_write(self):
        self.seed()
        with self.conn.transaction():
            self.conn.execute("SET LOCAL ROLE argos_api_reader")
            self.assertEqual(self.lookup()["status"], "nearby")
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.conn.transaction():
            self.conn.execute("SET LOCAL ROLE argos_api_reader")
            self.conn.execute("DELETE FROM geo.road_addresses")


if __name__ == "__main__":
    unittest.main()
