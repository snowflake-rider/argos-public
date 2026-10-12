import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from argos_ingest import match_store, matcher


def fix(row, ts_ms, lat, lon, session="r1-ride"):
    return {"row": row, "ts_ms": ts_ms, "latitude": lat, "longitude": lon, "session": session}


A, B, C = fix(10, 1700000000000, 37.0, 127.0), fix(12, 1700000010000, 37.0, 127.0004), fix(13, 1700000020000, 37.0, 127.0008)


def step(coordinates, mode="cycling"):
    return {"mode": mode, "geometry": {"type": "LineString", "coordinates": coordinates}}


def response(legs, confidence=0.9, distances=None):
    count = len(legs) + 1
    return {"code": "Ok", "matchings": [{"confidence": confidence, "legs": [
                {"distance": 35.0, "steps": steps} for steps in legs],
                "geometry": {"type": "LineString", "coordinates": [[127.0, 37.0], [127.0004, 37.0]]}}],
            "tracepoints": [{"matchings_index": 0, "waypoint_index": i, "location": [127.0, 37.0],
                             "distance": (distances or [3.0] * count)[i]} for i in range(count)]}


ONE_LEG = [[step([[127.0, 37.0], [127.0002, 37.0]]), step([[127.0002, 37.0], [127.0004, 37.0]])]]


class PolicyTests(unittest.TestCase):
    def test_boundaries(self):
        self.assertIsNone(matcher.boundary(A, B))
        self.assertEqual(matcher.boundary(A, dict(B, session="r1-other")), "session_change")
        self.assertEqual(matcher.boundary(A, dict(B, ts_ms=A["ts_ms"] + 900)), "non_monotonic")
        self.assertEqual(matcher.boundary(A, dict(B, ts_ms=A["ts_ms"] + 120001)), "gap_too_long")
        self.assertEqual(matcher.boundary(A, dict(B, longitude=127.01)), "implausible_speed")

    def test_validation_statuses(self):
        self.assertEqual(matcher.validate(response(ONE_LEG), [A, B]), "matched")
        self.assertEqual(matcher.validate({"code": "NoMatch"}, [A, B]), "no_match")
        self.assertEqual(matcher.validate(None, [A, B]), "invalid_response")
        self.assertEqual(matcher.validate(response(ONE_LEG, confidence=0.49), [A, B]), "low_confidence")
        self.assertEqual(matcher.validate(response(ONE_LEG, distances=[3, 51]), [A, B]), "snap_too_far")
        self.assertEqual(matcher.validate(response([[step([[127.0, 37.0], [127.0004, 37.0]], "ferry")]]), [A, B]),
                         "non_bicycle_mode")
        split = response(ONE_LEG)
        split["matchings"].append(split["matchings"][0])
        self.assertEqual(matcher.validate(split, [A, B]), "split_match")
        fast = response(ONE_LEG)
        fast["matchings"][0]["legs"][0]["distance"] = 151.0
        self.assertEqual(matcher.validate(fast, [A, B]), "implausible_speed")


class TimedPointTests(unittest.TestCase):
    def test_uniform_times_and_shared_step_endpoint(self):
        points = matcher.timed_points(response(ONE_LEG), [A, B])
        self.assertEqual([(p["point_index"], p["ts_ms"] - A["ts_ms"], p["longitude"]) for p in points],
                         [(0, 0, 127.0), (1, 5000, 127.0002), (2, 10000, 127.0004)])
        self.assertTrue(all(p["after_row"] == 10 and p["before_row"] == 12 for p in points))

    def test_stationary_pair_keeps_both_times(self):
        points = matcher.timed_points(response([[step([[127.0, 37.0], [127.0, 37.0]])]]), [A, B])
        self.assertEqual([p["ts_ms"] for p in points], [A["ts_ms"], B["ts_ms"]])

    def test_exact_shared_observation_emitted_once_across_legs(self):
        legs = ONE_LEG + [[step([[127.0004, 37.0], [127.0008, 37.0]])]]
        points = matcher.timed_points(response(legs), [A, B, C])
        self.assertEqual([p["longitude"] for p in points], [127.0, 127.0002, 127.0004, 127.0008])
        self.assertEqual(points[-1]["ts_ms"], C["ts_ms"])

    def test_rounds_to_nearest_millisecond(self):
        b = dict(B, ts_ms=A["ts_ms"] + 1001, longitude=127.00002)
        leg = [[step([[127.0, 37.0], [127.0001, 37.0], [127.0002, 37.0]])]]
        self.assertEqual(matcher.timed_points(response(leg), [A, b])[1]["ts_ms"], A["ts_ms"] + 501)

    def test_points_pass_the_storage_check(self):
        match_store.check([A, B], 0.9, matcher.timed_points(response(ONE_LEG), [A, B]))
        legs = ONE_LEG + [[step([[127.0004, 37.0], [127.0008, 37.0]])]]
        match_store.check([A, B, C], 0.9, matcher.timed_points(response(legs), [A, B, C]))

    def test_unusable_path_gives_no_points(self):
        self.assertIsNone(matcher.timed_points(response(ONE_LEG), [A, dict(B, session="r1-other")]))
        too_long = [[step([[127.0, 37.0 + i * 1e-9] for i in range(matcher.MAX_MATCH_POINTS + 1)])]]
        self.assertIsNone(matcher.timed_points(response(too_long), [A, B]))


class PairTests(unittest.TestCase):
    def run_pair(self, reply, a=A, b=B):
        with patch.object(matcher, "request_match", return_value=reply) as request, \
                patch.object(matcher.match_store, "store", return_value="event") as store:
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
        dsn, rider, fixes, confidence, points = store.call_args.args
        self.assertEqual((dsn, rider, fixes, confidence), ("test-dsn", 1, [A, B], 0.9))
        self.assertEqual(points, matcher.timed_points(response(ONE_LEG), [A, B]))

    def test_result_refused_by_the_store_is_final(self):
        with patch.object(matcher, "request_match", return_value=(True, response(ONE_LEG))), \
                patch.object(matcher.match_store, "store",
                             side_effect=match_store.InvalidMatch("refused")), \
                self.assertLogs(matcher.log, level="ERROR") as logs:
            self.assertEqual(matcher.match_pair(1, A, B, "http://osrm", "test-dsn"), "rejected_by_store")
        self.assertIn("Rider 1 pair 10-12 not stored: refused", logs.output[0])

    def test_no_match_is_final_but_unreachable_osrm_retries(self):
        self.assertEqual(self.run_pair((False, {"code": "NoMatch"}))[0], "no_match")
        status, _, store = self.run_pair((False, None))
        self.assertIsNone(status)
        store.assert_not_called()
        self.assertIsNone(self.run_pair((True, {"code": "Unexpected"}))[0])


class StepTests(unittest.TestCase):
    def rows(self):
        time = lambda s: datetime.fromtimestamp(1700000000 + s, timezone.utc)
        return [(101, time(1), None, None, None, None, "r1-ride", "pi0805", None),
                (102, time(2), time(0), 37.0, 127.0, 1.0, "r1-ride", "pi0805", None),
                (103, time(3), time(5), 37.0, 127.0001, 12.0, "r1-ride", "pi0805", None),
                (104, time(4), time(10), 37.0, 127.0004, 1.0, "r1-ride", "pi0805", None)]

    def run_step(self, statuses, state, rows=None):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        conn.execute.return_value.fetchall.return_value = rows or self.rows()
        with patch.object(matcher.db, "connect", return_value=conn), \
                patch.object(matcher, "match_pair", side_effect=statuses) as pair:
            return matcher.step(1, state, "http://osrm", "test-dsn"), pair

    def state(self):
        return {"cursor": 100, "since": None, "previous": {}, "deferrals": 0}

    def test_skips_no_fix_and_poor_hdop_then_pairs_usable_fixes(self):
        (state, caught_up), pair = self.run_step(["matched"], self.state())
        self.assertEqual([call.args[1]["row"] for call in pair.call_args_list], [102])
        self.assertEqual(pair.call_args.args[2]["row"], 104)
        self.assertEqual((state["cursor"], state["previous"]["pi0805"]["row"], caught_up), (104, 104, True))

    def test_deferred_pair_keeps_its_place(self):
        (state, _), _ = self.run_step([None], self.state())
        self.assertEqual((state["cursor"], state["previous"]["pi0805"]["row"], state["deferrals"]), (103, 102, 1))

    def test_phone_and_pi_are_separate_chains_and_phone_uses_accuracy(self):
        time = lambda s: datetime.fromtimestamp(1700000000 + s, timezone.utc)
        rows = [(201, time(1), time(0), 37.0, 127.0, 1.0, "r1-ride", "pi0805", None),
                (202, time(1), time(0), 37.0, 127.0, None, "iphone-ride", "iphone08", 5.0),
                (203, time(2), time(1), 37.0, 127.0001, None, "iphone-ride", "iphone08", 60.0),
                (204, time(2), time(1), 37.0, 127.0001, 1.0, "r1-ride", "pi0805", None),
                (205, time(3), time(2), 37.0, 127.0002, None, "iphone-ride", "iphone08", 5.0)]
        (state, _), pair = self.run_step(["matched", "matched"], self.state(), rows)
        self.assertEqual([(c.args[1]["row"], c.args[2]["row"]) for c in pair.call_args_list], [(201, 204), (202, 205)])
        self.assertEqual({d: f["row"] for d, f in state["previous"].items()}, {"pi0805": 204, "iphone08": 205})

    def test_fix_names_its_source_device_and_session(self):
        (_, _), pair = self.run_step(["matched"], self.state())
        fix = pair.call_args.args[2]
        self.assertEqual((fix["device"], fix["session"], fix["ts_ms"]), ("pi0805", "r1-ride", 1700000010000))


if __name__ == "__main__":
    unittest.main()
