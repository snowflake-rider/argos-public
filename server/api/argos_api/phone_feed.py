"""Live iPhone messages on Core NATS, without streams or replay.

The STM32 feed listens for GPS. The API replicas listen for opted-in sensor
summaries. A broker outage never blocks the database or the phone's GPS reply.
"""
import asyncio
import json
import logging
import os
from pathlib import Path
import threading

import nats

from . import sensors
from .devices import PI_BY_RIDER

log = logging.getLogger(__name__)
SENSOR_SUBJECTS = {f'argos.rider{user}.phone.sensors': user for user in PI_BY_RIDER}


def message(user_id, session_id, row):
    """Subject and JSON body of one phone_point row, in GET /v1/gps/latest field names."""
    stamp, lat, lon, altitude_m, speed_kmh, course_deg, accuracy_m = row
    body = dict(user_id=user_id, session_id=session_id,
                recorded_at=stamp.isoformat().replace('+00:00', 'Z'),
                latitude_deg=lat, longitude_deg=lon, altitude_m=altitude_m,
                speed_kmh=speed_kmh, course_deg=course_deg, horizontal_accuracy_m=accuracy_m)
    return f'argos.rider{user_id}.phone.gps', json.dumps(body, separators=(',', ':')).encode()


class PhoneFeed:
    def __init__(self, servers, credentials):
        self.client = None
        self.sensors = sensors.Latest()
        self.loop = asyncio.new_event_loop()
        self.connection = self.loop.create_task(self._connect(servers, credentials))
        # nats-py is asyncio; the API's request threads are not.
        self.thread = threading.Thread(target=self.loop.run_forever, name='phone-feed', daemon=True)
        self.thread.start()

    @classmethod
    def from_environment(cls):
        """None without NATS_URL (tests) or without a readable credential."""
        if not os.environ.get('NATS_URL'):
            return None
        try:
            credentials = json.loads(Path(os.environ['NATS_AUTH_FILE']).read_text())
        except (KeyError, OSError, ValueError):
            log.warning('Phone feed disabled: broker credential unreadable')
            return None
        return cls(os.environ['NATS_URL'].split(','), credentials)

    async def _connect(self, servers, credentials):
        while self.client is None:
            client = None
            try:
                client = await nats.connect(servers, max_reconnect_attempts=-1, **credentials)
                # No queue group. Every replica, including the sender, sees each snapshot.
                await client.subscribe('argos.*.phone.sensors', cb=self._receive,
                                       pending_msgs_limit=32, pending_bytes_limit=131072)
                await client.flush(timeout=2)
                self.client = client
            except asyncio.CancelledError:
                if client:
                    await client.close()
                raise
            except Exception as error:
                if client:
                    await client.close()
                log.warning('Phone feed broker unavailable: %s', type(error).__name__)
                await asyncio.sleep(5)

    async def _receive(self, msg):
        user = SENSOR_SUBJECTS.get(msg.subject)
        if not user or len(msg.data) > 4096:
            return
        try:
            data = json.loads(msg.data)
        except (ValueError, RecursionError):
            return
        if self.sensors.accept(user, data):
            # Forget the last snapshot even when no browser is polling.
            self.loop.call_later(sensors.MAX_AGE / 1000, self.sensors.get, user)

    def _publish(self, subject, data):
        client = self.client
        if client is None or not client.is_connected:
            return False
        asyncio.run_coroutine_threadsafe(client.publish(subject, data), self.loop)
        return True

    def publish(self, user_id, session_id, row):
        self._publish(*message(user_id, session_id, row))

    def publish_sensors(self, user_id, data):
        body = json.dumps(data, separators=(',', ':'), allow_nan=False).encode()
        return self._publish(f'argos.rider{user_id}.phone.sensors', body)

    def close(self):
        async def stop():
            self.connection.cancel()
            await asyncio.gather(self.connection, return_exceptions=True)
            if self.client is not None:
                await self.client.close()
                self.client = None

        asyncio.run_coroutine_threadsafe(stop(), self.loop).result(timeout=5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        self.loop.close()
