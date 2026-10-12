"""Opt-in real broker tests. Use a dedicated, disposable NATS server only."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from argos_sensor_sim.model import Config, Simulation
from argos_sensor_sim.publisher import PublishError, publish

URL = os.environ.get("ARGOS_SIM_TEST_NATS_URL")


@unittest.skipUnless(URL, "Set ARGOS_SIM_TEST_NATS_URL to an isolated test broker")
class NATSTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import nats
        self.connection = await nats.connect(URL, allow_reconnect=False, connect_timeout=3)
        self.key = uuid.uuid4().hex
        self.namespace = f"sim.test_{self.key}"
        self.simulation = Simulation(Config(run_id=self.key, namespace=self.namespace))
        self.stream_name = "SIM_" + self.key
        self.created = False

    async def asyncTearDown(self):
        if self.created:
            await self.connection.jetstream().delete_stream(self.stream_name)
        await self.connection.close()

    async def test_core_nats_native_payloads_and_all_five_subjects(self):
        subscriber = await self.connection.subscribe(self.namespace + ".>")
        await self.connection.flush()
        acks = []
        await publish(self.simulation, "healthy", None, .1, False, URL, False, acks.append)
        messages = [await subscriber.next_msg(timeout=3) for _ in range(5)]
        expected = list(self.simulation.events(.1))
        for message, event in zip(messages, expected):
            self.assertEqual(message.subject, event["subject"])
            self.assertEqual(json.loads(message.data), event["data"])
            self.assertEqual(message.headers["Argos-Synthetic"], "true")
        self.assertEqual(len(acks), 5)
        self.assertTrue(all(ack["delivery"]["flushed"] for ack in acks))
        self.assertTrue(all(ack["delivery"]["persisted"] is None for ack in acks))
        await subscriber.unsubscribe()

    async def test_jetstream_acks_deduplication_and_stored_payloads(self):
        js = self.connection.jetstream()
        await js.add_stream(name=self.stream_name, subjects=[self.namespace + ".>"], max_age=60, max_bytes=1048576)
        self.created = True
        acks = []
        await publish(self.simulation, "healthy", None, .1, False, URL, True, acks.append)
        self.assertEqual(len(acks), 5)
        self.assertEqual((await js.stream_info(self.stream_name)).state.messages, 5)
        self.assertEqual([ack["delivery"]["stream_sequence"] for ack in acks], [1, 2, 3, 4, 5])
        for sequence, event in enumerate(self.simulation.events(.1), 1):
            message = await js.get_msg(self.stream_name, seq=sequence)
            self.assertEqual(json.loads(message.data), event["data"])
        duplicate = []
        await publish(self.simulation, "healthy", None, .1, False, URL, True, duplicate.append)
        self.assertTrue(all(ack["delivery"]["duplicate"] for ack in duplicate))
        self.assertEqual((await js.stream_info(self.stream_name)).state.messages, 5)

    async def test_missing_stream_is_an_error_without_success_ack(self):
        acks = []
        with self.assertRaises(PublishError):
            await publish(self.simulation, "healthy", ["gps"], .1, False, URL, True, acks.append)
        self.assertEqual(acks, [])

    async def test_cli_publishes_and_failure_is_json(self):
        subscriber = await self.connection.subscribe(self.namespace + ".>")
        await self.connection.flush()
        process = await asyncio.create_subprocess_exec(sys.executable, str(ROOT / "argos-sensor-sim"),
            "publish", "--nats-url", URL, "--namespace", self.namespace, "--duration", ".1", "--fast",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(process.communicate(), 8)
        self.assertEqual(process.returncode, 0, err)
        self.assertEqual(len(out.splitlines()), 5)
        self.assertEqual(err, b"")
        messages = [await subscriber.next_msg(timeout=3) for _ in range(5)]
        self.assertTrue(all(json.loads(message.data)["synthetic"] for message in messages))
        await subscriber.unsubscribe()
        process = await asyncio.create_subprocess_exec(sys.executable, str(ROOT / "argos-sensor-sim"),
            "publish", "--nats-url", URL, "--namespace", self.namespace, "--duration", ".1", "--fast", "--jetstream",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(process.communicate(), 8)
        self.assertEqual(process.returncode, 3)
        self.assertEqual(out, b"")
        self.assertEqual(json.loads(err)["error"]["code"], "transport_error")


if __name__ == "__main__":
    unittest.main()
