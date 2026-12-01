"""Each rider's newest iPhone fix, received from the Mac broker as `stm32-subscriber`.

The Mac API announces a fix on `argos.riderN.phone.gps` as it stores it. The
fixes are held in memory only; the database stays the source after a restart.
"""
import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import threading

import nats

from .clients import UpstreamError
from .model import location_from_gps, utc_time

log = logging.getLogger(__name__)
SUBJECT = "argos.*.phone.gps"


def payload_from_fix(subject, data, now):
    """A broker message in the GPS API's shape, or None when it is not a usable fix."""
    match = re.fullmatch(r"argos\.rider([1-9][0-9]{0,8})\.phone\.gps", subject)
    if not match or len(data) > 4096:
        return None
    user_id = int(match[1])
    try:
        fix = json.loads(data)
        if fix["user_id"] != user_id:
            return None
        utc_time(fix["recorded_at"])
        payload = {"user_id": user_id, "has_fix": True, "stale": True, "point": {
            "session_id": fix.get("session_id"), "batch_id": 0, "point_index": 0,
            "recorded_at": fix["recorded_at"], "received_at": now.isoformat().replace("+00:00", "Z"),
            "latitude_deg": fix["latitude_deg"], "longitude_deg": fix["longitude_deg"],
            "altitude_m": fix.get("altitude_m"), "speed_kmh": fix.get("speed_kmh"),
            "course_deg": fix.get("course_deg")}}
        # The same validation the stored point gets, so a held fix can never fail a poll.
        if not location_from_gps(user_id, payload, now).has_fix:
            return None
        return payload
    except (KeyError, TypeError, ValueError, UpstreamError):
        return None


def newer(payload, held):
    """`held` (a phone fix) when it was measured after the stored point in `payload`."""
    if held is None:
        return payload
    try:
        stored = payload["point"]["recorded_at"] if payload["point"] else None
        if stored is not None and utc_time(stored) >= utc_time(held["point"]["recorded_at"]):
            return payload
    except (KeyError, TypeError, ValueError):
        return payload  # Left for location_from_gps to reject.
    return held


class PhoneSubscriber:
    def __init__(self, url, credentials_file):
        self.url, self.credentials_file = url, Path(credentials_file)
        self.fixes, self.client = {}, None
        self.loop = asyncio.new_event_loop()
        self.loop.create_task(self._connect())
        # nats-py is asyncio; the HTTP server's threads are not.
        threading.Thread(target=self.loop.run_forever, name="phone-subscriber", daemon=True).start()

    @property
    def connected(self):
        return self.client is not None and self.client.is_connected

    async def _connect(self):
        while self.client is None:
            try:
                credentials = json.loads(self.credentials_file.read_text())
                client = await nats.connect(self.url, max_reconnect_attempts=-1, **credentials)
                await client.subscribe(SUBJECT, cb=self._receive)
                self.client = client
            except Exception as error:
                log.warning("Phone subscriber waiting for the broker: %s", type(error).__name__)
                await asyncio.sleep(5)

    async def _receive(self, message):
        payload = payload_from_fix(message.subject, message.data, datetime.now(timezone.utc))
        if payload is not None:
            user_id = payload["user_id"]
            # A backlog upload must not replace a newer fix already held.
            self.fixes[user_id] = newer(payload, self.fixes.get(user_id))

    def latest(self, user_id, payload):
        """The GPS API's answer, or the subscribed phone fix when that one is newer."""
        return newer(payload, self.fixes.get(user_id))
