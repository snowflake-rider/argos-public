"""The offline report shares pair decisions with ingest but never stores points."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from argos_ingest import matcher
from replay import replay


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[3] / "devices/pi/src/fixtures/ilsan-100.json"
        cls.fixture = json.loads(path.read_text())

    def test_outage_is_left_open_and_uncovered_points_keep_their_measured_error(self):
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request, \
                patch.object(matcher, "store") as store:
            result = replay(self.fixture, list(range(40, 55)), "http://osrm")
        store.assert_not_called()
        gaps = [p for p in result["pairs"] if p["skipped_source_rows"]]
        self.assertEqual(len(gaps), 1)
        self.assertEqual((gaps[0]["elapsed_ms"], gaps[0]["status"], gaps[0]["geometry"]),
                         (320000, "gap_too_long", None))
        self.assertEqual(request.call_count, 83)
        self.assertEqual(result["covered"], 0)
        self.assertGreater(result["mean_raw_m"], 0)
        self.assertEqual(result["mean_replay_m"], result["mean_raw_m"])

    def test_reference_endpoints_score_once_per_sample_including_shared_points(self):
        def exact(a, b, url):
            return "matched", 1.0, [(p["ts_ms"], *reversed(p["reference"])) for p in (a, b)]

        with patch.object(matcher, "resolve_pair", side_effect=exact):
            result = replay(self.fixture, self.fixture["dropped_indices"], "http://osrm")
        self.assertEqual(len(result["pairs"]), 89)
        self.assertEqual(sum(p["skipped_source_rows"] for p in result["pairs"]), 10)
        self.assertEqual(result["covered"], 90)
        self.assertEqual(result["mean_replay_m"], 0)
        self.assertEqual(result["max_replay_m"], 0)

    def test_missing_engine_or_non_fixture_stops_the_report(self):
        with patch.object(matcher, "request_match", return_value=(False, None)) as request:
            with self.assertRaises(ValueError):
                replay(dict(self.fixture, synthetic=False), [], "http://osrm")
            request.assert_not_called()
            with self.assertRaises(RuntimeError):
                replay(self.fixture, [], "http://osrm")
