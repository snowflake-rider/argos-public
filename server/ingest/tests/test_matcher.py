import asyncio
import json
import os
from pathlib import Path
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from argos_ingest import matcher


def fix(row, ts_ms, lat, lon, session="r1-ride", ride="ride-1", device="pi0805"):
    return {"row": row, "ts_ms": ts_ms, "latitude": lat, "longitude": lon,
            "session": session, "ride": ride, "device": device, "resumed_at": None}


A, B = fix(10, 1700000000000, 37.0, 127.0), fix(12, 1700000010000, 37.0, 127.0004)


def step(coordinates, mode="cycling"):
    return {"mode": mode, "geometry": {"type": "LineString", "coordinates": coordinates}}


def response(legs, confidence=0.9, distances=None):
    return {"code": "Ok", "matchings": [{"confidence": confidence, "legs": [
                {"distance": 35.0, "steps": steps} for steps in legs],
                "geometry": {"type": "LineString", "coordinates": [[127.0, 37.0], [127.0004, 37.0]]}}],
            "tracepoints": [{"matchings_index": 0, "waypoint_index": i, "location": [127.0, 37.0],
                             "distance": (distances or [3.0, 3.0])[i]} for i in range(2)]}


ONE_LEG = [[step([[127.0, 37.0], [127.0002, 37.0]]), step([[127.0002, 37.0], [127.0004, 37.0]])]]


class PolicyTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertIsNone(matcher.boundary(A, B))
        self.assertEqual(matcher.boundary(A, dict(B, session="r1-other")), "session_change")
        self.assertEqual(matcher.boundary(A, dict(B, ride="ride-2")), "ride_change")
        resumed = datetime.fromtimestamp(1700000005, timezone.utc)
        self.assertEqual(matcher.boundary(A, dict(B, resumed_at=resumed)), "pause")
        self.assertEqual(matcher.boundary(A, dict(B, ts_ms=A["ts_ms"] + 900)), "non_monotonic")
        self.assertEqual(matcher.boundary(A, dict(B, ts_ms=A["ts_ms"] + 120001)), "gap_too_long")
        self.assertEqual(matcher.boundary(A, dict(B, longitude=127.01)), "implausible_speed")

    def test_validation_statuses(self):
        self.assertEqual(matcher.validate(response(ONE_LEG), A, B), "matched")
        self.assertEqual(matcher.validate({"code": "NoMatch"}, A, B), "no_match")
        self.assertEqual(matcher.validate(None, A, B), "invalid_response")
        self.assertEqual(matcher.validate(response(ONE_LEG, confidence=0.49), A, B), "low_confidence")
        self.assertEqual(matcher.validate(response(ONE_LEG, distances=[3, 51]), A, B), "snap_too_far")
        self.assertEqual(matcher.validate(response([[step([[127.0, 37.0], [127.0004, 37.0]], "ferry")]]), A, B),
                         "non_bicycle_mode")
        split = response(ONE_LEG)
        split["matchings"].append(split["matchings"][0])
        self.assertEqual(matcher.validate(split, A, B), "split_match")
        fast = response(ONE_LEG)
        fast["matchings"][0]["legs"][0]["distance"] = 151.0
        self.assertEqual(matcher.validate(fast, A, B), "implausible_speed")


class TimedPointTests(unittest.TestCase):
    def test_uniform_times_and_shared_step_endpoint(self):
        points = matcher.timed_points(response(ONE_LEG), A, B)
        self.assertEqual([(ts_ms - A["ts_ms"], lat, lon) for ts_ms, lat, lon in points],
                         [(0, 37.0, 127.0), (5000, 37.0, 127.0002), (10000, 37.0, 127.0004)])

    def test_stationary_pair_keeps_both_times(self):
        points = matcher.timed_points(response([[step([[127.0, 37.0], [127.0, 37.0]])]]), A, B)
        self.assertEqual([p[0] for p in points], [A["ts_ms"], B["ts_ms"]])

    def test_rounds_to_nearest_millisecond(self):
        b = dict(B, ts_ms=A["ts_ms"] + 1001, longitude=127.00002)
        leg = [[step([[127.0, 37.0], [127.0001, 37.0], [127.0002, 37.0]])]]
        self.assertEqual(matcher.timed_points(response(leg), A, b)[1][0], A["ts_ms"] + 501)

    def test_too_long_path_gives_no_points(self):
        too_long = [[step([[127.0, 37.0 + i * 1e-9] for i in range(matcher.MAX_MATCH_POINTS + 1)])]]
        self.assertIsNone(matcher.timed_points(response(too_long), A, B))


class PairTests(unittest.TestCase):
    def test_per_fix_phone_accuracy_and_default_for_pi(self):
        def query(first, second):
            with patch.object(matcher, "_fetch_match") as fetch:
                matcher.request_match("http://osrm", [first, second])
                return parse_qs(urlsplit(fetch.call_args.args[0]).query)

        self.assertNotIn("radiuses", query(A, B))
        self.assertEqual(query(dict(A, device="iphone08", accuracy=3.25),
                               dict(B, device="iphone08", accuracy=8.0))["radiuses"], ["3.250;8.000"])
        self.assertEqual(query(dict(A, device="iphone08", accuracy=0),
                               dict(B, device="iphone08", accuracy=3.0))["radiuses"], [";3.000"])
        self.assertNotIn("radiuses", query(dict(A, device="iphone08", accuracy=0),
                                            dict(B, device="iphone08", accuracy=0)))

    def run_pair(self, reply, a=A, b=B):
        with patch.object(matcher, "request_match", return_value=reply) as request, \
                patch.object(matcher, "store", return_value="event") as store:
            return matcher.match_pair(1, a, b, "http://osrm", "test-dsn"), request, store

    def test_boundary_rejection_never_asks_osrm(self):
        status, request, store = self.run_pair((True, response(ONE_LEG)), b=dict(B, session="r1-other"))
        self.assertEqual(status, "session_change")
        request.assert_not_called()
        store.assert_not_called()

    def test_matched_pair_is_stored_once(self):
        status, _, store = self.run_pair((True, response(ONE_LEG)))
        self.assertEqual(status, "matched")
        store.assert_called_once()
        dsn, rider, a, b, confidence, points = store.call_args.args
        self.assertEqual((dsn, rider, a, b, confidence), ("test-dsn", 1, A, B, 0.9))
        self.assertEqual(points, matcher.timed_points(response(ONE_LEG), A, B))

    def test_no_match_is_final_but_unreachable_osrm_retries(self):
        self.assertEqual(self.run_pair((False, {"code": "NoMatch"}))[0], "no_match")
        status, _, store = self.run_pair((False, None))
        self.assertIsNone(status)
        store.assert_not_called()
        self.assertIsNone(self.run_pair((True, {"code": "Unexpected"}))[0])

    def test_invalid_numeric_confidence_is_retryable(self):
        status, _, store = self.run_pair((True, response(ONE_LEG, confidence=10**400)))
        self.assertIsNone(status)
        store.assert_not_called()

    def test_partial_success_is_retryable_but_real_no_match_is_final(self):
        missing_mode = response([[{"geometry": ONE_LEG[0][0]["geometry"]}]])
        broken_trace = response(ONE_LEG)
        broken_trace["tracepoints"][0] = "missing"
        for reply in ({"code": "Ok"}, {"code": "Ok", "matchings": []}, missing_mode, broken_trace):
            with self.subTest(reply=reply):
                status, _, store = self.run_pair((True, reply))
                self.assertIsNone(status)
                store.assert_not_called()
        unmatched = response(ONE_LEG)
        unmatched["tracepoints"][0] = None
        self.assertEqual(self.run_pair((True, unmatched))[0], "unmatched_point")

    def test_invalid_step_paths_are_never_stored_despite_plausible_reported_distances(self):
        off_road = response(ONE_LEG)
        off_road["tracepoints"][1]["location"] = [127.0004, 37.01]
        shifted = response([[step([[127.0, 37.001], [127.0004, 37.001]])]])
        detour = response([[step([[127.0, 37.0], [127.0002, 37.01], [127.0004, 37.0]])]])
        disconnected = response([[ONE_LEG[0][0], step([[127.0003, 37.0], [127.0004, 37.0]])]])
        for reply, expected in [(off_road, "snap_too_far"), (shifted, "snap_too_far"),
                                (detour, "implausible_speed"), (disconnected, None)]:
            with self.subTest(expected=expected):
                status, _, store = self.run_pair((True, reply))
                self.assertEqual(status, expected)
                store.assert_not_called()

    def test_response_deadline_survives_a_trickle_then_recovers(self):
        class Handler(BaseHTTPRequestHandler):
            slow = True

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                if Handler.slow:
                    Handler.slow = False
                    try:
                        for _ in range(100):
                            self.wfile.write(b" ")
                            time.sleep(0.02)
                    except OSError:
                        return
                self.wfile.write(b'{"code":"NoMatch"}')

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}"
            thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                started = time.monotonic()
                _, reply = matcher.request_match(url, [A, B], timeout=0.15)
                self.assertIsNone(reply)
                self.assertLess(time.monotonic() - started, 1)
                self.assertEqual(matcher.resolve_pair(A, B, url)[0], "no_match")
            finally:
                server.shutdown()
                thread.join(timeout=2)

    def test_incomplete_replies_and_server_errors_retry_the_pair(self):
        # OSRM sends ordinary misses on HTTP 400. Server failures must be retried.
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.send_header(*header)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        good = json.dumps(response(ONE_LEG)).encode()
        missed = b'{"code":"NoMatch"}'
        chunked = ("Transfer-Encoding", "chunked")
        length = ("Content-Length", str(len(missed)))
        for status, header, body, expected in [
            (200, chunked, b"10\r\n{}", None),
            (400, chunked, b"10\r\n{}", None),
            (200, ("Content-Length", str(len(good) + 1)), good, None),
            (503, length, missed, None),
            (400, length, missed, "no_match"),
            (200, ("Content-Length", str(len(good))), good, "matched"),
        ]:
            with self.subTest(status=status, header=header), HTTPServer(("127.0.0.1", 0), Handler) as server:
                server.timeout = 1
                thread = threading.Thread(target=server.handle_request, daemon=True)
                thread.start()
                result = matcher.resolve_pair(A, B, f"http://127.0.0.1:{server.server_port}")
                thread.join(timeout=2)
                self.assertEqual(result[0], expected)


class StepTests(unittest.TestCase):
    def rows(self):
        time = lambda s: datetime.fromtimestamp(1700000000 + s, timezone.utc)
        return [(101, time(1), None, None, None, None, "r1-ride", "pi0805", None, "ride-1", None),
                (102, time(2), time(0), 37.0, 127.0, 1.0, "r1-ride", "pi0805", None, "ride-1", None),
                (103, time(3), time(5), 37.0, 127.0001, 12.0, "r1-ride", "pi0805", None, "ride-1", None),
                (104, time(4), time(10), 37.0, 127.0004, 1.0, "r1-ride", "pi0805", None, "ride-1", None)]

    def run_step(self, statuses, state, rows=None):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        conn.execute.return_value.fetchall.return_value = rows or self.rows()
        with patch.object(matcher.db, "connect", return_value=conn), \
                patch.object(matcher, "match_pair", side_effect=statuses) as pair:
            return matcher.step(1, state, "http://osrm", "test-dsn"), pair

    def state(self):
        return {"cursor": 100, "since": None, "previous": {}, "recent": {}, "deferrals": 0}

    def test_skips_no_fix_and_poor_hdop_then_pairs_usable_fixes(self):
        (state, caught_up), pair = self.run_step(["matched"], self.state())
        self.assertEqual([call.args[1]["row"] for call in pair.call_args_list], [102])
        self.assertEqual(pair.call_args.args[2]["row"], 104)
        self.assertEqual((state["cursor"], state["previous"]["pi0805"]["row"], caught_up), (104, 104, True))

    def test_deferred_pair_keeps_its_place(self):
        (state, _), _ = self.run_step([None], self.state())
        self.assertEqual((state["cursor"], state["previous"]["pi0805"]["row"], state["deferrals"]), (103, 102, 1))

    def test_late_and_repeated_samples_do_not_rewind_a_source(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)

        def row(index, seconds, source="boot", ride="first", resume=None):
            return (index, start + timedelta(seconds=index), start + timedelta(seconds=seconds),
                    37.0, 127.0, 1.0, source, "pi0805", None, ride, resume)

        resumed = start + timedelta(seconds=8)
        rows = [row(101, 0), row(102, 5), row(103, 10),
                row(104, 0), row(105, 5), row(106, 10), row(107, 15),  # replay then a new fix
                row(108, 1, "reboot"), row(109, 6, "reboot"),
                row(110, 0, "reboot", "second"), row(111, 5, "reboot", "second"),
                row(112, 10, "reboot", "second", resumed), row(113, 5, "reboot", "second"),
                row(114, 15, "reboot", "second", resumed)]
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
            (state, _), _ = self.run_step(matcher.match_pair, self.state(), rows)
        self.assertEqual([tuple(f["row"] for f in c.args[1]) for c in request.call_args_list],
                         [(101, 102), (102, 103), (103, 107), (108, 109), (110, 111), (112, 114)])
        self.assertEqual(state["cursor"], 114)

    def test_clock_correction_recovers_after_a_future_fix(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        rows = [(index, start + timedelta(seconds=index), start + timedelta(seconds=seconds),
                 37.0, 127.0, 1.0, "boot", "pi0805", None, "first", None)
                for index, seconds in enumerate((0, 7200, 5, 10), 101)]
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
            self.run_step(matcher.match_pair, self.state(), rows)
        request.assert_called_once()
        self.assertEqual([f["row"] for f in request.call_args.args[1]], [103, 104])

    def test_rounding_a_fix_past_receipt_does_not_let_a_replay_rewind_it(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        middle = start + timedelta(seconds=5, microseconds=700)
        received = middle + timedelta(microseconds=150)
        last = start + timedelta(seconds=10)
        rows = [(index, arrival, stamp, 37.0, 127.0, 1.0, "boot", "pi0805", None, "ride", None)
                for index, stamp, arrival in [(101, start, received), (102, middle, received),
                                              (103, start, received), (104, last, last)]]
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
            self.run_step(matcher.match_pair, self.state(), rows)
        self.assertEqual([tuple(f["row"] for f in c.args[1]) for c in request.call_args_list],
                         [(101, 102), (102, 104)])

    def test_replaying_a_previous_source_or_ride_keeps_the_active_pair(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for device, source, ride in [("pi0805", "new-boot", "ride"),
                                     ("pi0805", "first", "new-ride"),
                                     ("iphone08", "iphone-ride", "ride")]:
            def row(index, seconds, session="first", recording="ride"):
                return (index, start + timedelta(seconds=index), start + timedelta(seconds=seconds),
                        37.0, 127.0, 1.0, session, device, 5.0, recording, None)

            batches = [[row(101, 0), row(102, 5), row(103, 10, source, ride), row(104, 15, source, ride)],
                       [row(105, 0), row(106, 5), row(107, 20, source, ride)]]
            with self.subTest(device=device, source=source, ride=ride), \
                    patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
                state = self.state()
                for batch in batches:
                    (state, _), _ = self.run_step(matcher.match_pair, state, batch)
                self.assertEqual([tuple(f["row"] for f in c.args[1]) for c in request.call_args_list],
                                 [(101, 102), (103, 104), (104, 107)])
                self.assertEqual(state["cursor"], 107)

    def test_phone_and_pi_are_separate_chains_and_phone_uses_accuracy(self):
        time = lambda s: datetime.fromtimestamp(1700000000 + s, timezone.utc)
        rows = [(201, time(1), time(0), 37.0, 127.0, 1.0, "r1-ride", "pi0805", None, "ride-1", None),
                (202, time(1), time(0), 37.0, 127.0, None, "iphone-ride", "iphone08", 5.0, "ride-1", None),
                (203, time(2), time(1), 37.0, 127.0001, None, "iphone-ride", "iphone08", 60.0, "ride-1", None),
                (204, time(2), time(1), 37.0, 127.0001, 1.0, "r1-ride", "pi0805", None, "ride-1", None),
                (205, time(3), time(2), 37.0, 127.0002, None, "iphone-ride", "iphone08", 5.0, "ride-1", None)]
        (state, _), pair = self.run_step(["matched", "matched"], self.state(), rows)
        self.assertEqual([(c.args[1]["row"], c.args[2]["row"]) for c in pair.call_args_list], [(201, 204), (202, 205)])
        self.assertEqual(pair.call_args.args[2]["accuracy"], 5)
        self.assertEqual({d: f["row"] for d, f in state["previous"].items()}, {"pi0805": 204, "iphone08": 205})

    def test_fix_names_its_source_device_session_and_ride(self):
        (_, _), pair = self.run_step(["matched"], self.state())
        fix = pair.call_args.args[2]
        self.assertEqual((fix["device"], fix["session"], fix["ride"], fix["ts_ms"]),
                         ("pi0805", "r1-ride", "ride-1", 1700000010000))

    def test_only_points_of_a_ride_are_read(self):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        conn.execute.return_value.fetchall.return_value = []
        with patch.object(matcher.db, "connect", return_value=conn):
            matcher.step(1, self.state(), "http://osrm", "test-dsn")
        self.assertIn("session_id IS NOT NULL", conn.execute.call_args.args[0])


@unittest.skipUnless(os.environ.get("ARGOS_MATCH_TEST_POSTGRES") == "1",
                     "requires disposable PostgreSQL database")
class StoreTests(unittest.TestCase):
    POINTS = [(A["ts_ms"], 37.0, 127.0), (A["ts_ms"] + 5000, 37.0, 127.0002), (B["ts_ms"], 37.0, 127.0004)]

    @classmethod
    def setUpClass(cls):
        cls.database = "argos_matched_test_" + uuid.uuid4().hex[:12]
        # The maintenance database is used only to create and drop the test database.
        # Host, port, user and password come from the PG* variables.
        cls.admin_dsn = make_conninfo(dbname="postgres")
        cls.dsn = make_conninfo(cls.admin_dsn, dbname=cls.database)
        with psycopg.connect(cls.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.database)))
        try:
            with psycopg.connect(cls.dsn, autocommit=True) as conn:
                conn.execute(Path(os.environ["ARGOS_MATCH_SCHEMA"]).read_text())
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        with psycopg.connect(cls.admin_dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.database)))

    def setUp(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("DELETE FROM app.gps_points")

    def matched_rows(self):
        with psycopg.connect(self.dsn) as conn:
            return conn.execute("""SELECT user_id, device, source_session_id, point_time, lat, lon, details,
                    altitude_m, ground_speed_kmh, course_deg, satellites_used, fix_quality, hdop
                FROM app.gps_points WHERE NOT is_raw ORDER BY point_id""").fetchall()

    def test_exact_storage_and_repeats_append(self):
        for _ in range(2):
            self.assertEqual(matcher.store(self.dsn, 1, A, B, 0.95, self.POINTS), "r1:r1-ride:10:12:bike-v2")
        rows = self.matched_rows()
        self.assertEqual(len(rows), 6)
        # Ride history reads after_row and before_row from these details.
        self.assertEqual(rows[1], (
            1, "pi0805", "r1-ride", datetime.fromtimestamp(1700000005, timezone.utc), 37.0, 127.0002,
            {"event_id": "r1:r1-ride:10:12:bike-v2", "after_row": 10, "before_row": 12, "confidence": 0.95},
            None, None, None, None, None, None))

    def test_rows_keep_the_device_they_were_matched_from(self):
        phone = dict(device="iphone08", session="iphone-ride")
        matcher.store(self.dsn, 1, dict(A, **phone), dict(B, **phone), 0.95, self.POINTS)
        self.assertEqual({row[1:3] for row in self.matched_rows()}, {("iphone08", "iphone-ride")})

    def test_startup_skips_committed_history_but_reads_an_inflight_batch(self):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        insert = """INSERT INTO app.gps_points (user_id, device, source_session_id, is_raw,
                        point_time, received_at, lat, lon, hdop, satellites_used, fix_quality)
                    VALUES (1, 'pi0805', 'r1-ride', true, %s, clock_timestamp(), 37, 127, 1, 8, 1)
                    RETURNING point_id"""
        with psycopg.connect(self.dsn) as conn:
            conn.execute("""INSERT INTO app.sessions (user_id, device, started_at, stopped_at)
                VALUES (1, 'pi0805', %s, %s)""", (start, start + timedelta(minutes=1)))
            history = conn.execute(insert, (start,)).fetchone()[0]

        with psycopg.connect(self.dsn) as writer:
            pending = writer.execute(insert, (start + timedelta(seconds=5),)).fetchone()[0]
            # The writer has assigned both point_id and received_at, but hasn't committed.
            state, _ = matcher.step(1, None, "http://osrm", self.dsn)
            self.assertEqual((state["cursor"], state["previous"]), (history, {}))

        state, _ = matcher.step(1, state, "http://osrm", self.dsn)
        self.assertEqual(state["cursor"], pending)
        self.assertEqual(state["previous"]["pi0805"]["row"], pending)

    def test_newer_ids_survive_a_backward_step_of_the_receipt_clock(self):
        start = datetime(2024, 6, 1, tzinfo=timezone.utc)
        with psycopg.connect(self.dsn) as conn:
            state = matcher.start_state(conn, 1)
            received = conn.execute("SELECT clock_timestamp()").fetchone()[0]
            conn.execute("""INSERT INTO app.sessions (user_id, device, started_at, stopped_at)
                VALUES (1, 'pi0805', %s, %s)""", (start, start + timedelta(minutes=1)))
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
            for seconds, offset in [(0, 0), (5, -4), (10, 1)]:
                with psycopg.connect(self.dsn) as conn:
                    conn.execute("""INSERT INTO app.gps_points (user_id, device, source_session_id, is_raw,
                            point_time, received_at, lat, lon, hdop, satellites_used, fix_quality)
                        VALUES (1, 'pi0805', 'r1-ride', true, %s, %s, 37, 127, 1, 8, 1)""",
                        (start + timedelta(seconds=seconds), received + timedelta(seconds=offset)))
                state, _ = matcher.step(1, state, "http://osrm", self.dsn)
        self.assertEqual([[f["ts_ms"] - int(start.timestamp() * 1000) for f in c.args[1]]
                          for c in request.call_args_list], [[0, 5000], [5000, 10000]])

    def test_shutdown_reads_final_commits_without_rematching_history(self):
        start = datetime(2024, 7, 1, tzinfo=timezone.utc)

        def insert(conn, seconds):
            return conn.execute("""INSERT INTO app.gps_points (user_id, device, source_session_id, is_raw,
                    point_time, received_at, lat, lon, hdop, satellites_used, fix_quality)
                VALUES (1, 'pi0805', 'r1-ride', true, %s, clock_timestamp(), 37, 127, 1, 8, 1)
                RETURNING point_id""", (start + timedelta(seconds=seconds),)).fetchone()[0]

        with psycopg.connect(self.dsn) as conn:
            conn.execute("""INSERT INTO app.sessions (user_id, device, started_at, stopped_at)
                VALUES (1, 'pi0805', %s, %s)""", (start, start + timedelta(minutes=1)))
            insert(conn, 0)  # Committed history at startup.
        with psycopg.connect(self.dsn) as conn:
            states = {rider: matcher.start_state(conn, rider) for rider in matcher.RIDERS}
            first, second = insert(conn, 10), insert(conn, 20)
        stationary = response([[step([[127.0, 37.0], [127.0, 37.0]])]])
        with patch.object(matcher, "request_match", return_value=(True, stationary)):
            matcher.step(1, states[1], "http://osrm", self.dsn)
            with psycopg.connect(self.dsn) as writer:
                third, fourth = insert(writer, 30), insert(writer, 40)
            stop = asyncio.Event()
            stop.set()
            with patch.object(matcher, "BATCH_ROWS", 1):
                asyncio.run(matcher.run(stop, self.dsn, "http://osrm", initial_states=states))
        pairs = [(row[6]["after_row"], row[6]["before_row"]) for row in self.matched_rows()]
        self.assertEqual(pairs, [(first, second)] * 2 + [(second, third)] * 2 + [(third, fourth)] * 2)

    def test_pause_breaks_the_chain_even_without_a_fix_while_paused(self):
        start = datetime.fromtimestamp(A["ts_ms"] / 1000, timezone.utc)
        with psycopg.connect(self.dsn) as conn:
            state = matcher.start_state(conn, 1)
            conn.execute("""INSERT INTO app.sessions (user_id, device, started_at, stopped_at, pauses)
                VALUES (1, 'pi0805', %s, %s, tstzmultirange(tstzrange(%s, %s, '[)')))""",
                (start, start + timedelta(minutes=1), start + timedelta(seconds=12),
                 start + timedelta(seconds=20)))
            for seconds in (0, 10, 20, 30):
                conn.execute("""INSERT INTO app.gps_points (user_id, device, source_session_id, is_raw,
                        point_time, received_at, lat, lon, hdop, satellites_used, fix_quality)
                    VALUES (1, 'pi0805', 'r1-ride', true, %s, clock_timestamp(), 37, 127, 1, 8, 1)""",
                    (start + timedelta(seconds=seconds),))
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
            matcher.step(1, state, "http://osrm", self.dsn)
        pairs = [[(fix["ts_ms"] - A["ts_ms"]) // 1000 for fix in call.args[1]]
                 for call in request.call_args_list]
        self.assertEqual(pairs, [[0, 10], [20, 30]])

    def test_matched_endpoints_stay_inside_fractional_ride_and_pause_boundaries(self):
        origin = datetime(2024, 8, 1, tzinfo=timezone.utc)

        def at(seconds, micros):
            return origin + timedelta(seconds=seconds, microseconds=micros)

        # Rounding these endpoints to milliseconds moves each one outside
        # its recording interval, while the interior points still cover both fixes.
        samples = [at(0, 300), at(10, 700), at(20, 300), at(30, 700)]
        with psycopg.connect(self.dsn) as conn:
            state = matcher.start_state(conn, 1)
            ride = conn.execute("""INSERT INTO app.sessions (user_id, device, started_at, stopped_at, pauses)
                VALUES (1, 'pi0805', %s, %s, tstzmultirange(tstzrange(%s, %s, '[)')))
                RETURNING session_id""", (samples[0], samples[-1], at(10, 800), samples[2])).fetchone()[0]
            for stamp in samples:
                conn.execute("""INSERT INTO app.gps_points (user_id, device, source_session_id, is_raw,
                        point_time, lat, lon, hdop, satellites_used, fix_quality)
                    VALUES (1, 'pi0805', 'r1-ride', true, %s, 37, 127, 1, 8, 1)""", (stamp,))
        with patch.object(matcher, "request_match", return_value=(True, response(ONE_LEG))):
            matcher.step(1, state, "http://osrm", self.dsn)
        with psycopg.connect(self.dsn) as conn:
            rows = conn.execute("""SELECT point_time FROM app.gps_points
                WHERE session_id=%s AND NOT is_raw ORDER BY point_id""", (ride,)).fetchall()
        self.assertEqual([row[0] for row in rows], [
            samples[0], at(5, 1000), samples[1], samples[2], at(25, 1000), samples[3]])

    def test_no_fix_or_negative_hdop_cannot_anchor_a_match(self):
        start = datetime(2024, 1, 1, tzinfo=timezone.utc)
        with psycopg.connect(self.dsn) as conn:
            state = matcher.start_state(conn, 1)
            conn.execute("""INSERT INTO app.sessions (user_id, device, started_at, stopped_at)
                VALUES (1, 'pi0805', %s, %s)""", (start, start + timedelta(minutes=1)))
            for seconds, quality, hdop in [(0, 1, 1), (5, 0, 1), (10, 1, -1), (15, 1, 1)]:
                conn.execute("""INSERT INTO app.gps_points (user_id, device, source_session_id, is_raw,
                        point_time, received_at, lat, lon, hdop, satellites_used, fix_quality)
                    VALUES (1, 'pi0805', 'r1-ride', true, %s, clock_timestamp(), 37, 127, %s, 8, %s)""",
                    (start + timedelta(seconds=seconds), hdop, quality))
        with patch.object(matcher, "request_match", return_value=(False, {"code": "NoMatch"})) as request:
            matcher.step(1, state, "http://osrm", self.dsn)
        request.assert_called_once()
        a, b = request.call_args.args[1]
        self.assertEqual(b['ts_ms'] - a['ts_ms'], 15000)

    def test_atomic_rollback_then_retry(self):
        with psycopg.connect(self.dsn) as conn:
            conn.execute("ALTER TABLE app.gps_points ADD CONSTRAINT simulate_full_disk CHECK(lon<>127.0002)")
        try:
            with self.assertRaises(psycopg.errors.CheckViolation):
                matcher.store(self.dsn, 1, A, B, 0.95, self.POINTS)
            self.assertEqual(self.matched_rows(), [])
        finally:
            with psycopg.connect(self.dsn) as conn:
                conn.execute("ALTER TABLE app.gps_points DROP CONSTRAINT simulate_full_disk")
        matcher.store(self.dsn, 1, A, B, 0.95, self.POINTS)
        self.assertEqual(len(self.matched_rows()), 3)


if __name__ == "__main__":
    unittest.main()
