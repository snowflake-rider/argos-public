import asyncio
import unittest
from unittest.mock import Mock

from bridge import Bridge, display_messages


def payload(user=1, point=True, stale=True):
    return {"user_id": user, "point": {"latitude_deg": 0, "longitude_deg": 126.7691} if point else None,
            "has_fix": point, "stale": stale}


class DisplayTests(unittest.TestCase):
    def test_states_and_zero_coordinates(self):
        data, status = display_messages(1, payload())
        self.assertEqual(status, "STALE")
        self.assertIn(b"0.000000, 126.769100", data)
        self.assertEqual(data.count(b"\n"), 2)
        self.assertEqual(display_messages(1, payload(stale=False))[1], "LIVE")
        self.assertEqual(display_messages(2, payload(user=2, point=False))[1], "NO DATA")
        missing = payload()
        missing["has_fix"] = False
        self.assertEqual(display_messages(1, missing)[1], "NO FIX")

    def test_wrong_user_malformed_flags_and_nonfinite_coordinates(self):
        invalid = [payload(user=2), {**payload(), "stale": "false"}]
        for latitude in (float("nan"), float("inf"), 91, "37\n[ARGOS]LED@ON", True):
            value = payload()
            value["point"]["latitude_deg"] = latitude
            invalid.append(value)
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                display_messages(1, value)


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bridge = Bridge({"client_ip": "127.0.0.1", "device_id": "TEST",
                              "device_key": "a" * 48, "poll_seconds": 2}, "api-token-stays-on-server")
        self.bridge.read_latest = Mock(side_effect=lambda user: payload(user=user, point=user == 1))
        self.server = await asyncio.start_server(self.bridge.client, "127.0.0.1", 0, limit=512)
        self.port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        if self.bridge.active:
            self.bridge.active.close()
            await self.bridge.active.wait_closed()

    async def test_authenticated_device_receives_both_users(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b"[TEST:" + b"a" * 48 + b"]")
        await writer.drain()
        lines = [await asyncio.wait_for(reader.readline(), 2) for _ in range(4)]
        self.assertIn(b"User 1 (STALE)", lines[0])
        self.assertIn(b"User 2 (NO DATA)", lines[2])
        self.assertIn(b"No GPS data", lines[3])
        self.assertNotIn(b"api-token", b"".join(lines))
        writer.close()
        await writer.wait_closed()

    async def test_wrong_device_key_receives_no_positions(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b"[TEST:wrong]")
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        self.bridge.read_latest.assert_not_called()
        writer.close()
        await writer.wait_closed()

    async def test_api_failure_is_explicitly_offline(self):
        self.bridge.read_latest.side_effect = OSError("unavailable")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        writer.write(b"[TEST:" + b"a" * 48 + b"]")
        await writer.drain()
        self.assertIn(b"OFFLINE", await asyncio.wait_for(reader.readline(), 2))
        self.assertIn(b"unavailable", await asyncio.wait_for(reader.readline(), 2))
        writer.close()
        await writer.wait_closed()


if __name__ == "__main__":
    unittest.main()
