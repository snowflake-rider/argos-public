"""Exercise the real broker permissions and two API replicas on private loopback."""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock

from argos_api import sensors
from argos_api.app import create_app
from argos_api.phone_feed import PhoneFeed
from test_journey_sessions import FakeIdentity
from test_web_ride import READER, proxy
from test_web_sensors import sample


class BrokerTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2]/'nats'/'setup.py'
        spec = importlib.util.spec_from_file_location('broker_setup', path)
        setup = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(setup)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = setup.SECRETS = Path(temp.name)
        setup.credentials()
        self.config = json.loads((self.root/'server.conf').read_text())

    def test_permissions_are_limited_to_the_existing_participants(self):
        users = {u['user']: u['permissions'] for u in self.config['authorization']['users']}
        self.assertEqual(users['api']['subscribe'], {'allow': ['argos.*.phone.sensors']})
        self.assertEqual(users['api']['publish'], {'allow': ['argos.*.phone.gps', 'argos.*.phone.sensors']})
        self.assertEqual(users['stm32-subscriber']['subscribe'], {'allow': ['argos.*.phone.gps']})
        for rider in ('rider1', 'rider2'):
            self.assertEqual(users[rider]['publish'], {'allow': [f'argos.{rider}.gps.batch']})

    def wait_until(self, condition):
        deadline = time.monotonic()+5
        while not condition():
            if time.monotonic() >= deadline:
                self.fail('Local broker did not become ready or deliver a snapshot')
            time.sleep(0.01)

    @unittest.skipUnless(os.getenv('ARGOS_TEST_NATS_SERVER'), 'set ARGOS_TEST_NATS_SERVER to a local nats-server binary')
    def test_shared_ephemeral_reading_crosses_replicas_but_is_never_replayed(self):
        # No JetStream and no production configuration, users or network interfaces.
        self.config.pop('jetstream')
        self.config.update(host='127.0.0.1', port=-1)
        path = self.root/'server.conf'
        path.write_text(json.dumps(self.config))
        log = self.root/'broker.log'
        with log.open('w') as output:
            broker = subprocess.Popen([os.environ['ARGOS_TEST_NATS_SERVER'], '-c', str(path)],
                                      stdout=output, stderr=output)
        self.addCleanup(broker.wait, timeout=5)
        self.addCleanup(broker.terminate)
        self.wait_until(lambda: 'Server is ready' in log.read_text())
        port = re.search(r'client connections on 127\.0\.0\.1:(\d+)', log.read_text()).group(1)

        def replica():
            feed = PhoneFeed([f'nats://127.0.0.1:{port}'], json.loads((self.root/'api.json').read_text()))
            self.addCleanup(feed.close)
            self.wait_until(lambda: feed.client is not None)
            return feed

        sender, other = replica(), replica()
        store = Mock()
        store.rider_for_email.return_value = dict(user_id=1, userpi='pi0805')
        store.latest.return_value = dict(batch_id=None)
        phone = create_app(store, READER, FakeIdentity(), sender).test_client()
        web = create_app(store, READER, FakeIdentity(), other).test_client()
        data = sample(sensors.now_ms())
        result = phone.post('/v1/session/sensors', headers={'Authorization': 'Bearer google-one'}, json=data)
        self.assertEqual(result.status_code, 200, result.text)
        self.wait_until(lambda: sender.sensors.get(1) and other.sensors.get(1))
        read = web.get('/v1/sensors', headers={**proxy(), 'Authorization': 'Bearer '+READER})
        self.assertEqual(read.status_code, 200)
        self.assertTrue(next(s for s in read.json['sensors'] if s['id']=='uwb')['available'])
        self.assertIsNone(other.sensors.get(2))
        new = replica()
        self.assertIsNone(new.sensors.get(1))
        clear = dict(device='pi0805', sent_at_ms=sensors.now_ms())
        self.assertTrue(sender.publish_sensors(1, clear))
        self.wait_until(lambda: all(feed.sensors.get(1) == clear for feed in (new, other, sender)))
