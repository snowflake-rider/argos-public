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
from .model import STALE_AFTER_SECONDS, location_from_gps, utc_time

log = logging.getLogger(__name__)
SUBJECT = "argos.*.phone.gps"


def payload_from_fix(subject, data, now):
    """A broker message in the GPS API's shape, or None when it is not a usable fix."""
    match = re.fullmatch(r"argos\.rider([12])\.phone\.gps", subject)
    if not match or len(data) > 4096:
        return None
    user_id = int(match[1])
    try:
        fix = json.loads(data)
        if type(fix["user_id"]) is not int or fix["user_id"] != user_id:
            return None
        payload = {"user_id": user_id, "has_fix": True, "stale": True, "point": {
            "session_id": fix.get("session_id"), "batch_id": 0, "point_index": 0,
            "recorded_at": fix["recorded_at"], "received_at": now.isoformat().replace("+00:00", "Z"),
            "latitude_deg": fix["latitude_deg"], "longitude_deg": fix["longitude_deg"],
            "altitude_m": fix.get("altitude_m"), "speed_kmh": fix.get("speed_kmh"),
            "course_deg": fix.get("course_deg")}}
        # The same validation the stored point gets, so a held fix can never fail a poll.
        location = location_from_gps(user_id, payload, now)
        if not location.has_fix or location.stale:
            return None
        return payload
    except (KeyError, TypeError, ValueError, RecursionError, UpstreamError):
        return None


def newer(payload, held):
    """Use a live phone fix only while it is newer than the stored report."""
    if held is None:
        return payload
    try:
        now = datetime.now(timezone.utc)
        measured = utc_time(held["point"]["recorded_at"])
        receipt = utc_time(held["point"]["received_at"])
        if (payload["user_id"] != held["user_id"]
                or not 0 <= (now - measured).total_seconds() < STALE_AFTER_SECONDS
                or not 0 <= (now - receipt).total_seconds() < STALE_AFTER_SECONDS):
            return payload
        stored = payload["point"]
        if stored is None:
            return held
        # Like the GPS API, use receipt order for an undated receiver report.
        received = utc_time(stored["received_at"])
        stamp = utc_time(stored["recorded_at"]) if stored["recorded_at"] is not None else received
        if measured <= stamp <= now and 0 <= (now - received).total_seconds() < STALE_AFTER_SECONDS:
            return payload
    except (KeyError, TypeError, ValueError, OverflowError):
        return payload  # Left for location_from_gps to reject.
    return held


class PhoneSubscriber:
    def __init__(self, url, credentials_file):
        self.url, self.credentials_file = url, Path(credentials_file)
        self.fixes, self.client = {}, None
        self.loop = asyncio.new_event_loop()
        self.connection = self.loop.create_task(self._connect())
        # nats-py is asyncio; the HTTP server's threads are not.
        self.thread = threading.Thread(target=self.loop.run_forever, name="phone-subscriber", daemon=True)
        self.thread.start()

    @property
    def connected(self):
        client = self.client
        return client is not None and client.is_connected

    async def _connect(self):
        while self.client is None:
            try:
                credentials = json.loads(self.credentials_file.read_text())
                client = await nats.connect(self.url, max_reconnect_attempts=-1, **credentials)
                try:
                    await client.subscribe(SUBJECT, cb=self._receive,
                                           pending_msgs_limit=32, pending_bytes_limit=131072)
                    await client.flush(timeout=2)
                except (Exception, asyncio.CancelledError):
                    await client.close()
                    raise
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

    def close(self):
        if self.loop.is_closed():
            return

        async def stop():
            self.connection.cancel()
            await asyncio.gather(self.connection, return_exceptions=True)
            if self.client is not None:
                await self.client.close()
                self.client = None
            self.fixes.clear()

        asyncio.run_coroutine_threadsafe(stop(), self.loop).result(timeout=5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        self.loop.close()
