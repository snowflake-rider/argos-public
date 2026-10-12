import asyncio
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from argos_ingest import service

ENV = {"POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p", "NATS_URL": "nats://example:4222",
       "NATS_AUTH_FILE": os.devnull}


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, gps_tasks):
        workers = [MagicMock(task=task, close=AsyncMock()) for task in gps_tasks]
        subscribe = AsyncMock(side_effect=workers)
        connection = MagicMock(drain=AsyncMock())
        connection.jetstream = MagicMock()

        async def consume(js, stream, durable, stop, dsn):
            self.events_dsn = dsn
            await stop.wait()

        async def match(stop, dsn, base_url=None):
            self.matcher_dsn = dsn
            await stop.wait()

        patches = [patch.dict(os.environ, ENV), patch.object(service, "subscribe", subscribe),
                   patch.object(service.nats, "connect", AsyncMock(return_value=connection)),
                   patch.object(service.db, "connect", MagicMock()),
                   patch.object(service.events, "consume", consume),
                   patch.object(service.matcher, "run", match),
                   patch.object(service.json, "loads", return_value={})]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        return subscribe, workers, connection

    async def test_each_rider_keeps_its_own_stream_consumer_and_user(self):
        loop = asyncio.get_running_loop()
        ended = loop.create_future()
        ended.set_result(None)
        subscribe, workers, connection = await self.start([ended, loop.create_future()])
        self.assertFalse(await service.run())
        self.assertEqual([call.kwargs for call in subscribe.await_args_list], [
            dict(subject="argos.rider1.gps.batch", stream="ARGOS_RIDER1_GPS",
                 durable="rider1-postgres", expected_user_id=1),
            dict(subject="argos.rider2.gps.batch", stream="ARGOS_RIDER2_GPS",
                 durable="rider2-postgres", expected_user_id=2)])
        # GPS and events log in as POSTGRES_USER; the matcher as its own PG* role.
        gps_dsn = subscribe.await_args.args[0]
        self.assertIn("user=u", gps_dsn)
        self.assertEqual(self.events_dsn, gps_dsn)
        self.assertEqual(self.matcher_dsn, service.db.MATCHER_DSN)
        for worker in workers:
            worker.close.assert_awaited_once()
        connection.drain.assert_awaited_once()

    async def test_requested_stop_closes_every_consumer(self):
        loop = asyncio.get_running_loop()
        subscribe, workers, connection = await self.start([loop.create_future(), loop.create_future()])
        running = asyncio.create_task(service.run())
        await asyncio.sleep(0.05)
        os.kill(os.getpid(), 15)
        self.assertTrue(await asyncio.wait_for(running, 2))
        for worker in workers:
            worker.close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
