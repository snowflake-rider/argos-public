import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import unittest
import uuid
from unittest.mock import patch

import nats
from nats.aio.msg import Msg
from nats.js.api import ConsumerConfig, AckPolicy
import psycopg
from psycopg.conninfo import make_conninfo

from argos_ingest import events


class ProjectionTests(unittest.TestCase):
    def test_retired_sensor_subjects_are_kept_without_projection(self):
        value = dict(rider_id=1, session='abc', distance_m=0, observed_at_ms=1700000000000)
        for sensor in ('uwb', 'radar', 'lora'):
            row = events.project('argos.rider1.telemetry.' + sensor, value, {'pi0805': 1})
            self.assertEqual((row['kind'], row['device'], row['user_id']), ('other', None, None))
            self.assertEqual(row['sample_time'], datetime.fromtimestamp(1700000000, timezone.utc))

    def test_wrong_timestamps_stay_unknown(self):
        for value in [True, -1, float('inf'), '0', 10**1000]:
            self.assertIsNone(events.project('argos.other', {'observed_at_ms': value}, {})['sample_time'])

    def test_video_metadata_without_fake_sessions(self):
        video = events.project('argos.video.segment.available',
            {'source': 'pi0805-webcam', 'session': 'video-session',
             'started_at': '2026-10-11T12:00:00+09:00'}, {'pi0805': 1})
        self.assertEqual((video['kind'],video['device'],video['user_id']),('video','pi0805',1))
        self.assertEqual(video['sample_time'].hour,3)
        unknown = events.project('argos.video.segment.available', {'source': 'pi9999-webcam'}, {'pi0805': 1})
        self.assertEqual((unknown['kind'],unknown['device'],unknown['user_id']),('video',None,None))

    def test_invalid_json_is_retained_as_error(self):
        for raw in [b'not json', b'[]', b'{}', b'\xff',
                    b'{"event_id":"x","n":NaN}', b'{"event_id":"x","n":1e999}',
                    b'{"event_id":"x","n":"\\u0000"}',
                    b'{"event_id":"x","n":"\\ud800"}']:
            with self.subTest(raw=raw):
                value, identity, error = events.decode(raw)
                self.assertIsNone(value); self.assertIsNone(identity); self.assertTrue(error)

    def test_literal_escape_and_complete_json_survive(self):
        value = {'event_id': 'a', 'text': r'\u0000', 'synthetic': False,
                 'inferred': False, 'nested': {'future_field': [1, None, 0]}}
        self.assertEqual(events.decode(json.dumps(value).encode()), (value,'a',None))


DATABASE = os.environ.get('ARGOS_EVENTS_TEST_DATABASE')
NATS_URL = os.environ.get('ARGOS_TEST_NATS_URL')


@unittest.skipUnless(DATABASE, 'set ARGOS_EVENTS_TEST_DATABASE to an isolated database')
class PersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert DATABASE.startswith('argos_telemetry_test_'), 'refuse a non-test database'
        cls.dsn = make_conninfo(dbname=DATABASE, user=os.environ['POSTGRES_USER'],
                               password=os.environ['POSTGRES_PASSWORD'])
        with psycopg.connect(cls.dsn) as db:
            db.execute((Path(__file__).resolve().parents[2] / 'postgres/sql/schema.sql').read_text())
            db.execute("UPDATE app.users SET userpi=CASE user_id WHEN 1 THEN 'pi0805' ELSE 'pi2304' END")
            db.execute("INSERT INTO app.sessions(session_id,user_id,device,started_at,stopped_at) VALUES ('r1-abc',1,'pi0805','2023-11-14 20:00+00','2023-11-14 23:00+00')")

    def setUp(self):
        self.stream = 'TEST_' + uuid.uuid4().hex
        self.subject = 'sim.' + uuid.uuid4().hex + '.argos.video.segment.available'

    def raw(self, **kw):
        value = dict(event_id=self.stream, source='pi0805-webcam', object='clip.mp4', bytes=0,
                     started_at='2023-11-14T22:13:20+00:00', synthetic=True)
        value.update(kw)
        return json.dumps(value).encode()

    def rows(self):
        with psycopg.connect(self.dsn) as db:
            return db.execute('SELECT kind,session_id,device,payload,raw_payload,error FROM app.telemetry WHERE stream=%s ORDER BY sequence', (self.stream,)).fetchall()

    def test_full_raw_json_and_null_values(self):
        raw = self.raw(extra={'precision':0.12345678912345, 'list':[False,None,0]})
        self.assertTrue(events.store(self.stream,1,self.subject,raw,self.dsn))
        row = self.rows()[0]
        self.assertEqual(row[:3], ('video','r1-abc','pi0805'))
        self.assertEqual(row[3], json.loads(raw))
        self.assertEqual(bytes(row[4]), raw)
        self.assertIsNone(row[5])

    def test_concurrent_redelivery_is_idempotent(self):
        raw = self.raw()
        with ThreadPoolExecutor(max_workers=4) as pool:
            writes = list(pool.map(lambda seq: events.store(self.stream,seq,self.subject,raw,self.dsn), [1,1,2,3]))
        self.assertEqual(sum(writes),1)
        self.assertEqual(len(self.rows()),1)

    def test_identity_collision_keeps_both_payloads_and_error(self):
        events.store(self.stream,1,self.subject,self.raw(bytes=1),self.dsn)
        events.store(self.stream,2,self.subject,self.raw(bytes=2),self.dsn)
        rows=self.rows()
        self.assertEqual([r[3]['bytes'] for r in rows],[1,2])
        self.assertEqual(rows[1][5],'conflicting event identity')
        with psycopg.connect(self.dsn) as db:
            self.assertIsNone(db.execute('SELECT event_id FROM app.telemetry WHERE stream=%s AND sequence=2',(self.stream,)).fetchone()[0])

    def test_bad_payload_does_not_block_the_next_delivery(self):
        events.store(self.stream,1,self.subject,b'\xff',self.dsn)
        events.store(self.stream,2,self.subject,self.raw(),self.dsn)
        rows=self.rows()
        self.assertEqual(bytes(rows[0][4]),b'\xff')
        self.assertTrue(rows[0][5]); self.assertIsNone(rows[1][5])

    def test_video_and_original_file_reference_are_preserved(self):
        for seq,subject,value in [(1,'sim.argos.video.segment.available',dict(event_id=self.stream+'video',source='pi0805-webcam',bucket='b',object='clip.mp4',sha256='a'*64,bytes=123))]:
            raw=json.dumps(value).encode()
            events.store(self.stream,seq,subject,raw,self.dsn)
        rows=self.rows()
        self.assertEqual([r[0] for r in rows],['video'])
        self.assertEqual(rows[0][3]['object'],'clip.mp4')

    def test_existing_detection_insert_contract(self):
        with psycopg.connect(self.dsn) as db:
            row=db.execute("INSERT INTO app.telemetry(sample_time,record_id,session_id,humans,bikes,cars) VALUES(now(),gen_random_uuid(),'r1-abc',0,2,3) RETURNING kind,humans,bikes,cars").fetchone()
        self.assertEqual(row,('detections',0,2,3))

    def test_failed_transaction_does_not_insert(self):
        original=events.event_row
        def broken(*args):
            row=list(original(*args));row[events.COLUMNS.index('kind')]='unknown-kind'
            return row
        with patch('argos_ingest.events.event_row',side_effect=broken):
            with self.assertRaises(psycopg.errors.CheckViolation):
                events.store(self.stream,1,self.subject,self.raw(),self.dsn)
        self.assertEqual(self.rows(),[])
        self.assertTrue(events.store(self.stream,1,self.subject,self.raw(),self.dsn))

    def test_reader_privilege_and_no_events_table(self):
        with psycopg.connect(self.dsn) as db:
            self.assertIsNone(db.execute("SELECT to_regclass('app.events')").fetchone()[0])
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='argos_viewer'").fetchone():
                self.skipTest('this PostgreSQL server has no argos_viewer role')
            db.execute('SET LOCAL ROLE argos_viewer')
            db.execute('SELECT received_at,kind,payload FROM app.telemetry LIMIT 1')

    @unittest.skipUnless(NATS_URL,'set ARGOS_TEST_NATS_URL to an isolated broker')
    def test_broker_retry_lost_ack_and_offline_resume(self):
        asyncio.run(self.broker_scenario())

    async def broker_scenario(self):
        assert 'test-nats' in NATS_URL or NATS_URL=='nats://127.0.0.1:14225', 'refuse production broker'
        nc=await nats.connect(NATS_URL);js=nc.jetstream();stop=asyncio.Event()
        await js.add_stream(name=self.stream,subjects=[self.subject])
        await js.add_consumer(self.stream,ConsumerConfig(durable_name='test',filter_subject=self.subject,ack_policy=AckPolicy.EXPLICIT,ack_wait=1))
        task=None
        original_store,original_ack=events.store,Msg.ack_sync
        stores=acks=0
        def fail_first(*args):
            nonlocal stores
            stores+=1
            if stores==1:raise psycopg.OperationalError('simulated database outage')
            return original_store(*args)
        async def lose_first_ack(msg,*args,**kwargs):
            nonlocal acks
            acks+=1
            if acks==1:raise nats.errors.TimeoutError()
            return await original_ack(msg,*args,**kwargs)
        async def drained(seq):
            async with asyncio.timeout(25):
                while True:
                    info=await js.consumer_info(self.stream,'test')
                    if info.ack_floor.stream_seq>=seq and info.num_ack_pending==0:return
                    await asyncio.sleep(.05)
        try:
            with patch('argos_ingest.events.store',side_effect=fail_first),patch.object(Msg,'ack_sync',new=lose_first_ack):
                task=asyncio.create_task(events.consume(js,self.stream,'test',stop,self.dsn))
                await js.publish(self.subject,self.raw())
                await drained(1)
                self.assertEqual(len(self.rows()),1)
                self.assertGreaterEqual(stores,3)
                stop.set();await task;task=None
            await js.publish(self.subject,b'not json')
            stop=asyncio.Event()
            task=asyncio.create_task(events.consume(js,self.stream,'test',stop,self.dsn))
            await drained(2)
            self.assertEqual(len(self.rows()),2)
            self.assertTrue(self.rows()[1][5])
        finally:
            stop.set()
            if task:await task
            await js.delete_stream(self.stream);await nc.close()


if __name__=='__main__':unittest.main()
