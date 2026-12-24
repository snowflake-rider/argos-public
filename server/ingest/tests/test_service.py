import asyncio
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import psycopg

from argos_ingest import service

ENV = {"NATS_URL": "nats://example:4222", "NATS_AUTH_FILE": os.devnull}


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, gps_tasks):
        workers = [MagicMock(task=task, close=AsyncMock()) for task in gps_tasks]
        subscribe = AsyncMock(side_effect=workers)

        async def match(stop, dsn, base_url=None, *, initial_states=None):
            self.matcher_dsn = dsn
            self.matcher_states = initial_states
            self.matcher_stop = stop
            await stop.wait()

        patches = [patch.dict(os.environ, ENV), patch.object(service, "subscribe", subscribe),
                   patch.object(service.db, "connect", MagicMock()),
                   patch.object(service.matcher, "run", match),
                   patch.object(service.json, "loads", return_value={})]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        return subscribe, workers

    async def test_each_rider_keeps_its_own_stream_consumer_and_user(self):
        loop = asyncio.get_running_loop()
        ended = loop.create_future()
        ended.set_result(None)
        subscribe, workers = await self.start([ended, loop.create_future()])
        self.assertFalse(await service.run())
        self.assertEqual([call.kwargs for call in subscribe.await_args_list], [
            dict(subject="argos.rider1.gps.batch", stream="ARGOS_RIDER1_GPS",
                 durable="rider1-postgres", expected_user_id=1, autostart=False),
            dict(subject="argos.rider2.gps.batch", stream="ARGOS_RIDER2_GPS",
                 durable="rider2-postgres", expected_user_id=2, autostart=False)])
        # Every worker uses the one login that libpq reads from the PG* variables.
        for call in subscribe.await_args_list:
            self.assertEqual(call.args[0], service.db.DSN)
        self.assertEqual(self.matcher_dsn, service.db.DSN)
        for worker in workers:
            worker.start.assert_called_once()
            worker.close.assert_awaited_once()

    async def test_matcher_starts_before_subscribers_can_drain_backlog(self):
        loop = asyncio.get_running_loop()
        ended = loop.create_future()
        ended.set_result(None)
        subscribe, workers = await self.start([ended, loop.create_future()])
        committed = {1: 1, 2: 0}

        def snapshot(conn, rider):
            return {"cursor": committed[rider]}

        async def connect(*args, expected_user_id, **kwargs):
            worker = workers[expected_user_id - 1]

            def drain():
                committed[expected_user_id] += 2

            worker.start.side_effect = drain
            return worker

        subscribe.side_effect = connect
        service.db.connect.side_effect = [psycopg.OperationalError(), MagicMock()]
        with patch.object(service.matcher, "start_state", snapshot), self.assertLogs(service.matcher.log):
            self.assertFalse(await asyncio.wait_for(service.run(), 3))
        self.assertEqual(service.db.connect.call_count, 2)
        self.assertEqual(committed, {1: 3, 2: 2})
        self.assertEqual(self.matcher_states, {1: {"cursor": 1}, 2: {"cursor": 0}})

    async def test_database_unavailable_at_startup_keeps_backlog_and_allows_stop(self):
        loop = asyncio.get_running_loop()
        subscribe, _ = await self.start([loop.create_future(), loop.create_future()])
        attempted = asyncio.Event()

        def unavailable(dsn):
            loop.call_soon_threadsafe(attempted.set)
            raise psycopg.OperationalError("private detail")

        service.db.connect.side_effect = unavailable
        with self.assertLogs(service.matcher.log, level="ERROR") as logs:
            running = asyncio.create_task(service.run())
            await asyncio.wait_for(attempted.wait(), 2)
            os.kill(os.getpid(), 15)
            self.assertTrue(await asyncio.wait_for(running, 2))
        subscribe.assert_not_awaited()
        self.assertNotIn("private detail", " ".join(logs.output))

    async def test_stop_while_connecting_leaves_the_first_subscription_idle(self):
        loop = asyncio.get_running_loop()
        subscribe, workers = await self.start([loop.create_future(), loop.create_future()])
        connecting = asyncio.Event()
        pending = loop.create_future()

        async def connect(*args, expected_user_id, **kwargs):
            if expected_user_id == 1:
                return workers[0]
            connecting.set()
            await pending

        subscribe.side_effect = connect
        running = asyncio.create_task(service.run())
        await asyncio.wait_for(connecting.wait(), 2)
        os.kill(os.getpid(), 15)
        self.assertTrue(await asyncio.wait_for(running, 1))
        self.assertTrue(pending.cancelled())
        workers[0].start.assert_not_called()
        workers[0].close.assert_awaited_once()

    async def test_requested_stop_closes_every_consumer(self):
        loop = asyncio.get_running_loop()
        subscribe, workers = await self.start([loop.create_future(), loop.create_future()])
        stopping = []
        ready = asyncio.Event()

        async def close_first():
            stopping.extend(worker.stop.set.called for worker in workers)
            stopping.append(self.matcher_stop.is_set())

        workers[0].close.side_effect = close_first
        workers[1].start.side_effect = ready.set
        running = asyncio.create_task(service.run())
        await asyncio.wait_for(ready.wait(), 2)
        os.kill(os.getpid(), 15)
        self.assertTrue(await asyncio.wait_for(running, 2))
        self.assertEqual(stopping, [True, True, False])
        self.assertTrue(self.matcher_stop.is_set())
        for worker in workers:
            worker.close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
