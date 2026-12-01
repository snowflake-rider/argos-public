"""Announces each rider's newest iPhone fix on the broker for live subscribers (the STM32 feed).

Best effort: the database insert is the record. A fix is dropped while the
broker is unreachable, and an upload never waits for or fails on the broker.
"""
import asyncio
import json
import logging
import os
from pathlib import Path
import threading

import nats

log = logging.getLogger(__name__)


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
        self.loop = asyncio.new_event_loop()
        self.loop.create_task(self._connect(servers, credentials))
        # nats-py is asyncio; the API's request threads are not.
        threading.Thread(target=self.loop.run_forever, name='phone-feed', daemon=True).start()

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
            try:
                self.client = await nats.connect(servers, max_reconnect_attempts=-1, **credentials)
            except Exception as error:
                log.warning('Phone feed broker unavailable: %s', type(error).__name__)
                await asyncio.sleep(5)

    def publish(self, user_id, session_id, row):
        client = self.client
        if client is None or not client.is_connected:
            return
        asyncio.run_coroutine_threadsafe(client.publish(*message(user_id, session_id, row)), self.loop)
