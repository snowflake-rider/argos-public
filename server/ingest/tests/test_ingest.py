import asyncio
import json
import math
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import nats
import psycopg

from argos_ingest import db, decoder
from argos_ingest.consumer import handle, subscribe
from argos_ingest.decoder import InvalidBatch, decode, point_values
from argos_ingest.gps_pb2 import GpsBatch
from argos_ingest.store import SessionConflict, UnknownUser, ingest


def store(dsn, payload):
    """Decode and store one wire message, as the consumer does."""
    return ingest(dsn, decode(payload))


def batch():
    value = GpsBatch(schema_version=1, session_id="test-" + uuid.uuid4().hex, user_id=1)
    point = value.points.add(satellites_used=0, fix_quality=0)
    point = value.points.add(satellites_used=8, fix_quality=1, speed_kmh=0, altitude_m=0, hdop=0)
    point.position.latitude_deg = 0
    point.position.longitude_deg = 0
    point.datetime_utc.year = 2026
    point.datetime_utc.month = 10
    point.datetime_utc.day = 8
    point.datetime_utc.hour = 1
    point.datetime_utc.minute = 2
    point.datetime_utc.second = 3.123456789123
    return value


class DecoderTests(unittest.TestCase):
    def test_presence_and_fraction(self):
        value = decode(batch().SerializeToString())
        self.assertEqual(point_values(value.points[0]), (None,) * 11 + (0, 0, None))
        present = point_values(value.points[1])
        self.assertEqual(present[:4], (0, 0, 0, 0))
        self.assertEqual(present[10], 3.123456789123)
        self.assertIsNone(present[4])

    def test_required_fields_in_nested_messages(self):
        value = batch()
        value.points[1].datetime_utc.ClearField("second")
        with self.assertRaisesRegex(InvalidBatch, "second"):
            decode(value.SerializePartialToString())
        value.points[0].position.latitude_deg = 10
        with self.assertRaisesRegex(InvalidBatch, "longitude_deg"):
            decode(value.SerializePartialToString())

    def test_invalid_wire_and_size(self):
        for payload in (b"", b"\x22\xff", b"x" * (1048576 + 1)):
            with self.subTest(payload_length=len(payload)), self.assertRaises(InvalidBatch):
                decode(payload)

    def test_version_and_identity(self):
        for field, val in (("schema_version", 2), ("session_id", " "), ("session_id", "x\0y"),
                           ("session_id", "x" * 513), ("user_id", 0)):
            value = batch()
            setattr(value, field, val)
            with self.subTest(field=field, val=val), self.assertRaises(InvalidBatch):
                decode(value.SerializeToString())

    def test_nonfinite_numbers_and_coordinates(self):
        for field in ("speed_kmh", "course_deg", "altitude_m", "hdop"):
            for val in (math.nan, math.inf, -math.inf):
                value = batch()
                setattr(value.points[0], field, val)
                with self.subTest(field=field), self.assertRaises(InvalidBatch):
                    decode(value.SerializeToString())
        for lat, lon in ((91, 0), (0, 181), (math.nan, 0)):
            value = batch()
            value.points[1].position.latitude_deg = lat
            value.points[1].position.longitude_deg = lon
            with self.assertRaises(InvalidBatch):
                decode(value.SerializeToString())

    def test_utc_leap_second_and_invalid_calendar(self):
        value = batch()
        dt = value.points[1].datetime_utc
        dt.second = 60.25
        self.assertEqual(decode(value.SerializeToString()).points[1].datetime_utc.second, 60.25)
        dt.month, dt.day = 2, 30
        with self.assertRaises(InvalidBatch):
            decode(value.SerializeToString())

    def test_batch_point_limit(self):
        value = batch()
        value.ClearField("points")
        for _ in range(3):
            value.points.add(satellites_used=0, fix_quality=0)
        with patch.object(decoder, "MAX_BATCH_POINTS", 3):
            self.assertEqual(len(decode(value.SerializeToString()).points), 3)
        with patch.object(decoder, "MAX_BATCH_POINTS", 2), self.assertRaises(InvalidBatch):
            decode(value.SerializeToString())

    def test_unknown_fields_and_empty_batch(self):
        value = batch()
        value.ClearField("points")
        # An unknown varint field must survive storage of the original payload.
        self.assertEqual(len(decode(value.SerializeToString() + b"\xa0\x06\x01").points), 0)


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_session_and_timestamp_terminate_before_storage(self):
        value = batch()
        invalid_utf8 = value.SerializeToString().replace(b"test-", b"\xffest-", 1)
        dt = value.points[1].datetime_utc
        dt.year, dt.month, dt.day = 9999, 12, 31
        dt.hour, dt.minute, dt.second = 23, 59, 60.25
        for name, payload in (("session", invalid_utf8), ("timestamp", value.SerializeToString())):
            with self.subTest(name=name), patch("argos_ingest.consumer.ingest") as write:
                message = AsyncMock(data=payload)
                with self.assertLogs("argos_ingest.consumer", level="ERROR"):
                    await handle(message, "unused", 1)
                message.term.assert_awaited_once()
                write.assert_not_called()


class LockTests(unittest.TestCase):
    def test_gps_writes_lock_inserts_before_the_rider(self):
        conn = Mock()
        db.lock_gps_write(conn, 2)
        self.assertEqual([call.args[1] for call in conn.execute.call_args_list],
                         [(8767, 71), (8767, 2)])


DSN = os.environ.get("ARGOS_TEST_DATABASE_URL")
NATS_URL = os.environ.get("ARGOS_TEST_NATS_URL")
DURABLE = "test-postgres"


def broker_credentials():
    """The test broker's user and password, when it needs a login."""
    if os.environ.get("NATS_AUTH_FILE"):
        return json.loads(Path(os.environ["NATS_AUTH_FILE"]).read_text())
    return {}


@unittest.skipUnless(DSN, "set ARGOS_TEST_DATABASE_URL to an isolated test database")
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sql_dir = Path(__file__).resolve().parents[2] / "postgres" / "sql"
        with psycopg.connect(DSN, autocommit=True) as conn:
            for name in ("schema.sql",):
                conn.execute((sql_dir / name).read_text())

    def test_persistence_order_null_geometry_and_precision(self):
        value = batch()
        store(DSN,value.SerializeToString()+b"\xa0\x06\x01")
        with psycopg.connect(DSN) as conn:
            rows=conn.execute("""SELECT lat,lon,(details->'utc'->>5)::float8,ground_speed_kmh,point_time,is_raw,
                    user_id,altitude_m,course_deg,satellites_used,fix_quality,hdop,details->'utc'
                FROM app.gps_points WHERE source_session_id=%s ORDER BY point_id""",(value.session_id,)).fetchall()
        self.assertEqual([r[:4] for r in rows],[(None,None,None,None),(0,0,3.123456789123,0)])
        self.assertIsNone(rows[0][4]); self.assertEqual(rows[1][4].microsecond,123457)
        self.assertTrue(all(r[5] for r in rows))
        self.assertEqual(rows[0][6:],(1,None,None,0,0,None,[None]*6))
        self.assertEqual(rows[1][6:],(1,0,None,8,1,0,[2026,10,8,1,2,3.123456789123]))

    def test_concurrent_retries_all_append(self):
        value=batch(); payload=value.SerializeToString()
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:store(DSN,payload),range(4)))
        self.assertEqual(sum(r['point_count'] for r in results),8)
        with psycopg.connect(DSN) as conn:
            count,unique=conn.execute("SELECT count(*),count(DISTINCT point_id) FROM app.gps_points WHERE source_session_id=%s",(value.session_id,)).fetchone()
        self.assertEqual((count,unique),(8,8))

    def test_conflicting_owner_and_unknown_user(self):
        value = batch()
        store(DSN, value.SerializeToString())
        value.user_id = 2
        with self.assertRaises(SessionConflict):
            store(DSN, value.SerializeToString())
        value.user_id = 2147483647
        with self.assertRaises(UnknownUser):
            store(DSN, value.SerializeToString())

    def test_bad_last_point_inserts_nothing(self):
        value = batch()
        value.points[-1].hdop = math.nan
        with self.assertRaises(InvalidBatch):
            store(DSN, value.SerializeToString())
        with psycopg.connect(DSN) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM app.gps_points WHERE source_session_id=%s", (value.session_id,)).fetchone())

    def test_sql_failure_rolls_back_batch_and_session(self):
        value = batch()
        with patch("argos_ingest.store.point_values", return_value=(None,) * 14):
            with self.assertRaises(psycopg.errors.CheckViolation):
                store(DSN, value.SerializeToString())
        with psycopg.connect(DSN) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM app.gps_points WHERE source_session_id=%s", (value.session_id,)).fetchone())

    @unittest.skipUnless(NATS_URL, "set ARGOS_TEST_NATS_URL to an isolated JetStream server")
    def test_jetstream_commit_retry_poison_and_offline_resume(self):
        asyncio.run(self.jetstream_scenario())

    async def jetstream_scenario(self):
        name = "TEST_" + uuid.uuid4().hex
        subject = "sim.gps." + uuid.uuid4().hex
        auth = broker_credentials()
        publisher = await nats.connect(NATS_URL, **auth)
        js = publisher.jetstream()
        # The consumer never creates a stream: a missing one is a setup error.
        with self.assertRaisesRegex(RuntimeError, name + " does not exist"):
            await subscribe(DSN, [NATS_URL], auth, subject, name, DURABLE)
        await js.add_stream(name=name, subjects=[subject])
        worker = await subscribe(DSN, [NATS_URL], auth, subject, name, DURABLE)
        try:
            value = batch()
            payload = value.SerializeToString()
            # A transient database error must leave the message eligible for retry.
            calls = 0
            def fail_once(*args):
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise psycopg.OperationalError("test outage")
                return ingest(*args)
            with patch("argos_ingest.consumer.ingest", side_effect=fail_once):
                await js.publish(subject, payload)
                await self.wait_ack(js, name, 1)
            self.assertGreaterEqual(calls, 2)
            await js.publish(subject, payload)  # Every new stream delivery appends its points.
            await self.wait_ack(js, name, 2)
            await js.publish(subject, b"\x22\xff")
            await self.wait_ack(js, name, 3)
            await worker.close()
            worker = None
            await js.publish(subject, batch().SerializeToString())
            # Another rider's setup may fail. A subscription that never starts
            # must leave its batch pending for the next successful startup.
            worker = await subscribe(DSN, [NATS_URL], auth, subject, name, DURABLE, autostart=False)
            with self.assertNoLogs("argos_ingest.consumer", level="WARNING"):
                await asyncio.wait_for(worker.close(), 3)
            worker = None
            info = await js.consumer_info(name, DURABLE)
            self.assertEqual((info.num_pending, info.num_ack_pending), (1, 0))
            worker = await subscribe(DSN, [NATS_URL], auth, subject, name, DURABLE, autostart=False)
            worker.start()
            await self.wait_ack(js, name, 4)
            # A pull already in flight can still deliver after the matcher stops.
            async with asyncio.timeout(3):
                while not (await js.consumer_info(name, DURABLE)).num_waiting:
                    await asyncio.sleep(0.01)
            worker.stop.set()
            await js.publish(subject, batch().SerializeToString())
            await worker.close()
            worker = None
            self.assertEqual((await js.consumer_info(name, DURABLE)).ack_floor.stream_seq, 4)
            worker = await subscribe(DSN, [NATS_URL], auth, subject, name, DURABLE)
            await self.wait_ack(js, name, 5)
            with psycopg.connect(DSN) as conn:
                count = conn.execute("SELECT count(*) FROM app.gps_points WHERE source_session_id=%s", (value.session_id,)).fetchone()[0]
            self.assertEqual(count, 4)
        finally:
            if worker is not None:
                await worker.close()
            await js.delete_stream(name)
            await publisher.close()

    async def wait_ack(self, js, stream, seq):
        async with asyncio.timeout(20):
            while True:
                info = await js.consumer_info(stream, DURABLE)
                if info.ack_floor.stream_seq >= seq and info.num_ack_pending == 0:
                    return
                await asyncio.sleep(0.05)

    @unittest.skipUnless(NATS_URL, "set ARGOS_TEST_NATS_URL")
    def test_rider_cannot_claim_another_user(self):
        async def scenario():
            stream='TEST_'+uuid.uuid4().hex
            subject='sim.gps.'+uuid.uuid4().hex
            auth=broker_credentials()
            nc=await nats.connect(NATS_URL,**auth)
            await nc.jetstream().add_stream(name=stream,subjects=[subject])
            worker=await subscribe(DSN,[NATS_URL],auth,subject,stream,DURABLE,expected_user_id=1)
            try:
                value=batch(); value.user_id=2
                await nc.jetstream().publish(subject,value.SerializeToString())
                await self.wait_ack(nc.jetstream(),stream,1)
                with psycopg.connect(DSN) as conn:
                    self.assertIsNone(conn.execute('SELECT 1 FROM app.gps_points WHERE source_session_id=%s',
                                                  (value.session_id,)).fetchone())
            finally:
                await worker.close(); await nc.jetstream().delete_stream(stream); await nc.close()
        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
