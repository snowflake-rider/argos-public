import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import http.client
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
import urllib.error

from google.protobuf.json_format import ParseDict

from argos_reverse import location_pb2 as pb
from argos_reverse.app import create_app
from argos_reverse.clients import GpsClient, NaverClient, UpstreamError
from argos_reverse.model import location_from_gps, parse_address
from argos_reverse.phone import PhoneSubscriber, newer, payload_from_fix
from fixtures import gps, naver_payload, naver_result


AUTH = {"Authorization": "Bearer " + "a" * 64}


class APITests(unittest.TestCase):
    def setUp(self):
        self.gps, self.naver = Mock(), Mock()
        self.gps.latest.side_effect = lambda user: gps(user)
        self.naver.reverse.return_value = (pb.OK, naver_payload())
        self.client = create_app(self.gps, self.naver, "a" * 64, minimum_interval=0).test_client()

    def get(self, query=""):
        return self.client.get("/v1/locations/latest" + query, headers=AUTH)

    def test_json_and_protobuf_share_the_contract(self):
        data = self.get().json
        packet = ParseDict(data, pb.LocationResponse())
        self.assertEqual([p.user_id for p in packet.locations], [1, 2])
        self.assertEqual(data["locations"][0]["point"]["batch_id"], "9007199254740993")
        self.assertEqual(packet.locations[0].address.road_address, "경기도 테스트시 테스트로 10-2")
        response = self.get("?format=protobuf&user_id=2")
        self.assertEqual(response.content_type, "application/x-protobuf")
        binary = pb.LocationResponse.FromString(response.data)
        self.assertEqual(len(binary.locations), 1)
        self.assertEqual(binary.locations[0].user_id, 2)
        self.assertEqual(binary.locations[0].address, packet.locations[1].address)
        self.assertEqual(response.headers["Cache-Control"], "no-store, max-age=0")

    def test_device_reading_is_stored_once_and_never_blocks_locations(self):
        store = Mock()
        client = create_app(self.gps, self.naver, "a" * 64, minimum_interval=0, environment=store).test_client()
        def get(query):
            return client.get("/v1/locations/latest?format=protobuf" + query, headers=AUTH)
        self.assertEqual(get("&t10=253&rh=41&light=67").status_code, 200)
        store.record.assert_called_once_with(Decimal("25.3"), 41, 67)
        self.assertEqual(get("&t10=-5&rh=100").status_code, 200)
        store.record.assert_called_with(Decimal("-0.5"), 100, None)
        self.assertEqual(get("").status_code, 200)
        self.assertEqual(store.record.call_count, 2)
        for query in ("&t10=253", "&rh=41&light=3", "&t10=25.3&rh=41", "&t10=801&rh=41", "&t10=253&rh=101",
                      "&t10=253&rh=41&light=-1", "&t10=253&rh=41&light=", "&t10=253&t10=254&rh=41"):
            with self.subTest(query=query):
                self.assertEqual(get(query).status_code, 400)
        self.assertEqual(store.record.call_count, 2)
        store.record.side_effect = UpstreamError("down")
        response = get("&t10=253&rh=41&light=67")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(pb.LocationResponse.FromString(response.data).locations), 2)
        # Without a configured store the values are accepted and dropped.
        self.assertEqual(self.get("?t10=253&rh=41&light=67").status_code, 200)

    def test_point_outside_a_ride_has_no_session_and_is_still_served(self):
        def outside(user):
            payload = gps(user)
            payload["point"]["session_id"] = None
            return payload
        self.gps.latest.side_effect = outside
        response = self.get("?format=protobuf")
        self.assertEqual(response.status_code, 200)
        packet = pb.LocationResponse.FromString(response.data)
        self.assertEqual([p.point.session_id for p in packet.locations], ["", ""])
        self.assertTrue(all(p.has_fix for p in packet.locations))

    def test_auth_validation_and_methods_never_call_provider(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            self.assertEqual(self.client.get("/v1/locations/latest", headers=headers).status_code, 401)
        for query in ("?user_id=3", "?user_id=-1", "?user_id=01", "?user_id=1&user_id=2",
                      "?format=xml", "?surprise=1", "?format=json&format=protobuf"):
            self.assertEqual(self.get(query).status_code, 400)
        for method in ("post", "put", "patch", "delete", "options"):
            self.assertEqual(getattr(self.client, method)("/v1/locations/latest", headers=AUTH).status_code, 405)
        self.assertEqual(self.client.head("/v1/locations/latest", headers=AUTH).status_code, 200)
        self.naver.reverse.assert_not_called()

    def test_missing_data_and_no_fix_skip_naver(self):
        self.gps.latest.side_effect = lambda user: ({"user_id": 1, "point": None, "has_fix": False, "stale": True}
                                                   if user == 1 else gps(user=2, fix=False))
        data = self.get().json
        self.assertEqual([p["state"] for p in data["locations"]], ["NO_DATA", "NO_FIX"])
        self.naver.reverse.assert_not_called()

    def test_provider_failure_keeps_gps_and_stale_state(self):
        old = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        self.gps.latest.side_effect = lambda user: gps(user, timestamp=old)
        for status in (pb.NOT_CONFIGURED, pb.AUTH_ERROR, pb.RATE_LIMITED, pb.UPSTREAM_ERROR):
            self.naver.reverse.return_value = (status, None)
            data = self.get().json["locations"][0]
            self.assertEqual(data["state"], "STALE")
            self.assertEqual(data["address"]["status"], pb.AddressStatus.Name(status))
            self.assertIn("37.500000", data["display_text"])

    def test_source_failure_is_sanitized_and_not_a_false_no_data(self):
        self.gps.latest.side_effect = UpstreamError("secret/coordinates")
        response = self.get()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.text)
        self.naver.reverse.assert_not_called()

    def test_response_is_not_cached(self):
        self.get("?user_id=1")
        self.get("?user_id=1")
        self.assertEqual(self.naver.reverse.call_count, 2)

    def test_freshness_includes_time_spent_at_provider(self):
        started = datetime.now(timezone.utc)
        finished = started + timedelta(seconds=3)
        self.gps.latest.side_effect = lambda user: gps(user, timestamp=(started - timedelta(seconds=8)).isoformat())
        with patch("argos_reverse.app.datetime") as clock:
            clock.now.side_effect = [started, finished]
            data = self.get().json
        self.assertEqual(data["locations"][0]["state"], "STALE")
        self.assertEqual(data["locations"][0]["age_seconds"], 11)
        self.assertEqual(data["generated_at"], finished.isoformat().replace("+00:00", "Z"))

    def test_old_receipt_cannot_look_live_when_a_bad_clock_catches_up(self):
        now = datetime.now(timezone.utc)
        sample = gps(timestamp=(now - timedelta(seconds=1)).isoformat())
        sample["point"]["received_at"] = (now - timedelta(hours=2)).isoformat()
        self.gps.latest.return_value = sample
        self.gps.latest.side_effect = None
        self.assertEqual(location_from_gps(1, sample, now).state, pb.STALE)
        result = self.get("?user_id=1&format=protobuf")
        packet = pb.LocationResponse.FromString(result.data)
        self.assertEqual(packet.locations[0].state, pb.STALE)

    def test_rate_limit_does_not_spend_an_extra_call(self):
        client = create_app(self.gps, self.naver, "a" * 64, minimum_interval=60).test_client()
        self.assertEqual(client.get("/v1/locations/latest?user_id=1", headers=AUTH).status_code, 200)
        self.assertEqual(client.get("/v1/locations/latest?user_id=1", headers=AUTH).status_code, 429)
        self.assertEqual(self.naver.reverse.call_count, 1)


class MappingTests(unittest.TestCase):
    def test_all_available_address_components(self):
        address = parse_address(naver_payload())
        self.assertEqual(address.selected_kind, pb.ROAD)
        self.assertEqual(address.building_name, "시험건물")
        self.assertEqual(address.postal_code, "12345")
        self.assertEqual(address.road_code, "411313123456")
        self.assertEqual(address.lot_address, "경기도 테스트시 시험동 10-2")
        self.assertEqual(address.administrative_area, "경기도 테스트시 시험동")

    def test_administrative_fallback_sejong_and_no_results(self):
        result = naver_result("admcode")
        result["region"]["area1"]["name"] = "세종특별자치시"
        result["region"]["area2"]["name"] = ""
        address = parse_address({"status": {"code": 0}, "results": [result]})
        self.assertEqual(address.selected_kind, pb.ADMINISTRATIVE)
        self.assertEqual(address.administrative_area, "세종특별자치시 시험동")
        self.assertEqual(parse_address({"status": {"code": 3}}).status, pb.NO_RESULTS)

    def test_utf8_bounds_and_invalid_provider_text(self):
        data = naver_payload()
        data["results"][0]["land"]["name"] = "가" * 300
        address = parse_address(data)
        self.assertTrue(address.truncated)
        self.assertLessEqual(len(address.road_name.encode()), 192)
        self.assertLessEqual(len(address.road_address.encode()), 384)
        data["results"][0]["land"]["name"] = "나\x00라"
        with self.assertRaises(ValueError):
            parse_address(data)

    def test_unknown_time_future_time_and_zero_coordinates(self):
        now = datetime.now(timezone.utc)
        sample = gps()
        sample["point"].update(latitude_deg=0, longitude_deg=0, recorded_at=None)
        loc = location_from_gps(1, sample, now)
        self.assertTrue(loc.has_fix)
        self.assertTrue(loc.stale)
        self.assertFalse(loc.HasField("age_seconds"))
        sample["point"]["recorded_at"] = (now + timedelta(seconds=30)).isoformat()
        self.assertTrue(location_from_gps(1, sample, now).stale)
        sample["point"]["latitude_deg"] = float("nan")
        with self.assertRaises(UpstreamError):
            location_from_gps(1, sample, now)


class PhoneSubscriberTests(unittest.TestCase):
    """The broker's iPhone fixes; no broker is contacted."""

    def setUp(self):
        self.now = datetime.now(timezone.utc)

    def fix(self, seconds_ago=0, user=1, **changes):
        stamp = (self.now - timedelta(seconds=seconds_ago)).isoformat().replace("+00:00", "Z")
        return json.dumps({"user_id": user, "session_id": None, "recorded_at": stamp, "latitude_deg": 37.6,
                           "longitude_deg": 126.8, "altitude_m": None, "speed_kmh": 18.0, "course_deg": None,
                           "horizontal_accuracy_m": 5.0, **changes}).encode()

    def test_only_a_valid_fix_on_its_own_riders_subject_is_accepted(self):
        payload = payload_from_fix("argos.rider1.phone.gps", self.fix(), self.now)
        self.assertEqual((payload["user_id"], payload["point"]["latitude_deg"]), (1, 37.6))
        self.assertTrue(location_from_gps(1, payload, self.now).has_fix)
        for subject, data in (("argos.rider2.phone.gps", self.fix()), ("argos.rider1.gps.batch", self.fix()),
                              ("argos.rider3.phone.gps", self.fix(user=3)),
                              ("argos.rider1.phone.gps", self.fix(user=True)),
                              ("argos.rider1.phone.gps", self.fix(latitude_deg=91)),
                              ("argos.rider1.phone.gps", self.fix(latitude_deg=None)),
                              ("argos.rider1.phone.gps", self.fix(speed_kmh="fast")),
                              ("argos.rider1.phone.gps", self.fix(recorded_at="yesterday")),
                              ("argos.rider1.phone.gps", b"[]"), ("argos.rider1.phone.gps", b"\xff"),
                              ("argos.rider1.phone.gps", self.fix() + b" " * 4096)):
            with self.subTest(subject=subject, data=data[:60]):
                self.assertIsNone(payload_from_fix(subject, data, self.now))

    def test_the_newer_of_the_stored_point_and_the_phone_fix_is_shown(self):
        old = (self.now - timedelta(seconds=30)).isoformat().replace("+00:00", "Z")
        held = payload_from_fix("argos.rider1.phone.gps", self.fix(seconds_ago=2), self.now)
        phone = Mock()
        phone.latest.side_effect = lambda user, payload: newer(payload, held if user == 1 else None)
        gps_api, naver = Mock(), Mock()
        gps_api.latest.side_effect = lambda user: gps(user, timestamp=old)
        naver.reverse.return_value = (pb.OK, naver_payload())
        client = create_app(gps_api, naver, "a" * 64, minimum_interval=0, phone=phone).test_client()
        first, second = client.get("/v1/locations/latest", headers=AUTH).json["locations"]
        self.assertEqual((first["point"]["latitude_deg"], first["state"]), (37.6, "LIVE"))
        self.assertEqual((second["point"]["latitude_deg"], second["state"]), (37.5, "STALE"))
        # A stored point measured later wins, and so does anything over no held fix.
        fresh = gps(1)
        self.assertIs(newer(fresh, held), fresh)
        self.assertIs(newer(gps(1, timestamp=old), held), held)
        self.assertIs(newer({"user_id": 1, "has_fix": False, "stale": True, "point": None}, held), held)
        self.assertIs(newer(fresh, None), fresh)

    def test_held_phone_fix_expires_and_cannot_mask_a_newer_undated_no_fix(self):
        held = payload_from_fix("argos.rider1.phone.gps", self.fix(seconds_ago=2), self.now)
        lost = gps(fix=False)
        lost["point"].update(recorded_at=None, received_at=self.now.isoformat())
        self.assertIs(newer(lost, held), lost)
        lost["point"]["received_at"] = (self.now - timedelta(seconds=3)).isoformat()
        self.assertIs(newer(lost, held), held)
        empty = {"user_id": 1, "has_fix": False, "stale": True, "point": None}
        with patch("argos_reverse.phone.datetime") as clock:
            clock.now.return_value = self.now + timedelta(seconds=8)
            self.assertIs(newer(empty, held), empty)

    def test_future_and_expired_phone_messages_cannot_replace_a_current_fix(self):
        for age in (-60, 10, 3600):
            with self.subTest(age=age):
                self.assertIsNone(payload_from_fix("argos.rider1.phone.gps", self.fix(age), self.now))
        held = payload_from_fix("argos.rider1.phone.gps", self.fix(seconds_ago=2), self.now)
        ahead = gps(timestamp=(self.now + timedelta(hours=2)).isoformat())
        self.assertIs(newer(ahead, held), held)

    def test_clock_correction_cannot_make_an_invalid_receipt_win(self):
        held = payload_from_fix("argos.rider1.phone.gps", self.fix(seconds_ago=2), self.now)
        current = gps(timestamp=(self.now - timedelta(seconds=1)).isoformat())
        for when in (self.now + timedelta(minutes=1), self.now - timedelta(minutes=1)):
            with self.subTest(when=when):
                current["point"]["received_at"] = when.isoformat()
                self.assertIs(newer(current, held), held)
                empty = {"user_id": 1, "point": None}
                invalid = dict(held, point=dict(held["point"], received_at=when.isoformat()))
                self.assertIs(newer(empty, invalid), empty)

    def test_health_reports_the_subscription(self):
        phone = Mock(connected=False)
        for subscriber, expected in ((None, "disabled"), (phone, "disconnected")):
            client = create_app(Mock(), Mock(), "a" * 64, phone=subscriber).test_client()
            self.assertEqual(client.get("/health").json["phone_subscriber"], expected)

    def test_close_while_waiting_for_credentials_stops_the_subscriber(self):
        with tempfile.TemporaryDirectory() as folder:
            subscriber = PhoneSubscriber("nats://example:4222", Path(folder) / "missing")
            subscriber.close()
            subscriber.close()
        self.assertFalse(subscriber.connected)
        self.assertFalse(subscriber.thread.is_alive())
        self.assertTrue(subscriber.loop.is_closed())


class SubscriptionSetupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Exercise connection setup on the test loop without a second thread.
        self.phone = PhoneSubscriber.__new__(PhoneSubscriber)
        self.phone.url = "nats://example:4222"
        self.phone.credentials_file = Mock()
        self.phone.credentials_file.read_text.return_value = "{}"
        self.phone.client = None

    async def test_failed_setup_releases_connection_before_retry_and_checks_readiness(self):
        for step in ("subscribe", "flush"):
            with self.subTest(step=step):
                self.phone.client = None
                failed, ready = AsyncMock(), AsyncMock()
                getattr(failed, step).side_effect = OSError("disconnected")
                seen = []
                ready.flush.side_effect = lambda **kw: seen.append(self.phone.connected)
                with patch("argos_reverse.phone.nats.connect", side_effect=[failed, ready]), \
                     patch("argos_reverse.phone.asyncio.sleep", new_callable=AsyncMock) as sleep, \
                     self.assertLogs("argos_reverse.phone", level="WARNING"):
                    await self.phone._connect()
                self.assertEqual(seen, [False])
                failed.close.assert_awaited_once()
                sleep.assert_awaited_once()
                self.assertIs(self.phone.client, ready)
                ready.close.assert_not_called()

    async def test_cancelled_setup_closes_connection_without_retry(self):
        client = AsyncMock()
        client.subscribe.side_effect = asyncio.CancelledError()
        with patch("argos_reverse.phone.nats.connect", return_value=client), self.assertRaises(asyncio.CancelledError):
            await self.phone._connect()
        client.close.assert_awaited_once()
        self.assertFalse(self.phone.connected)


class NaverClientTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "naver.env"
        self.path.write_text("NAVER_MAPS_CLIENT_ID=testing\nNAVER_MAPS_CLIENT_SECRET=testingsecret\n")
        self.client = NaverClient(self.path)

    def test_request_axis_order_and_current_api_host(self):
        with patch("argos_reverse.clients.read_json", return_value=naver_payload()) as read:
            self.assertEqual(self.client.reverse(37.5, 127)[0], pb.OK)
        request = read.call_args.args[0]
        self.assertIn("maps.apigw.ntruss.com/map-reversegeocode/v2/gc?", request.full_url)
        self.assertIn("coords=127.00000000%2C37.50000000", request.full_url)
        self.assertNotIn("testingsecret", request.full_url)
        self.assertEqual(request.get_header("X-ncp-apigw-api-key"), "testingsecret")

    @patch("argos_reverse.clients.urllib.request.build_opener")
    def test_incomplete_or_nested_provider_reply_preserves_coordinates(self, build):
        api = create_app(Mock(latest=gps), self.client, "a" * 64, minimum_interval=0).test_client()
        response = build.return_value.open.return_value.__enter__.return_value
        response.status = 200
        body = json.dumps(naver_payload()).encode()
        for length, result in ((str(len(body) + 1), body), (None, http.client.HTTPException("chunk")),
                               (None, b'[' * 2000 + b']' * 2000), ("bad", body)):
            with self.subTest(length=length, kind=type(result)):
                response.getheader.return_value = length
                response.read.side_effect = [result]
                reply = api.get("/v1/locations/latest?user_id=1", headers=AUTH)
                self.assertEqual(reply.status_code, 200)
                location = reply.json["locations"][0]
                self.assertEqual(location["address"]["status"], "UPSTREAM_ERROR")
                self.assertEqual(location["display_text"], "37.500000, 127.000000")
        for length in (None, str(len(body))):
            response.getheader.return_value = length
            response.read.side_effect = [body]
            self.assertEqual(self.client.reverse(37.5, 127)[0], pb.OK)

    @patch("argos_reverse.clients.urllib.request.build_opener")
    def test_incomplete_gps_reply_is_a_source_outage(self, build):
        api = create_app(GpsClient("testing"), Mock(), "a" * 64, minimum_interval=0).test_client()
        response = build.return_value.open.return_value.__enter__.return_value
        response.status = 200
        body = json.dumps(gps(fix=False)).encode()
        for length, result in ((str(len(body) + 1), body), (None, http.client.HTTPException("chunk"))):
            with self.subTest(length=length):
                response.getheader.return_value = length
                response.read.side_effect = [result]
                reply = api.get("/v1/locations/latest?user_id=1", headers=AUTH)
                self.assertEqual(reply.status_code, 503)
                self.assertNotIn("chunk", reply.text)

    def test_missing_keys_skip_network_and_http_errors_are_classified(self):
        self.path.write_text("NAVER_MAPS_CLIENT_ID=\nNAVER_MAPS_CLIENT_SECRET=\n")
        with patch("argos_reverse.clients.read_json") as read:
            self.assertEqual(self.client.reverse(37.5,127)[0], pb.NOT_CONFIGURED)
            read.assert_not_called()
        self.path.write_text("NAVER_MAPS_CLIENT_ID=test\nNAVER_MAPS_CLIENT_SECRET=secret\n")
        for code, expected in ((401,pb.AUTH_ERROR),(403,pb.AUTH_ERROR),(429,pb.RATE_LIMITED),(500,pb.UPSTREAM_ERROR)):
            with patch("argos_reverse.clients.read_json", side_effect=urllib.error.HTTPError("url",code,"detail",{},None)):
                self.assertEqual(self.client.reverse(37.5,127)[0], expected)


if __name__ == "__main__":
    unittest.main()
