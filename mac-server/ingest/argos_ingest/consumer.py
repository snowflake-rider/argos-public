"""Durable JetStream pull consumer; acknowledge only committed GPS messages."""

import asyncio
import logging
import json
import os
from pathlib import Path
from dataclasses import dataclass

import nats
import psycopg
from nats.js.api import AckPolicy, ConsumerConfig, DiscardPolicy, StorageType
from nats.js.errors import NotFoundError

from .decoder import InvalidBatch, MAX_PAYLOAD_BYTES, decode
from .store import SessionConflict, UnknownUser, ingest

log = logging.getLogger(__name__)


@dataclass
class Worker:
    nc: object
    subscription: object
    task: asyncio.Task
    stop: asyncio.Event

    async def close(self):
        self.stop.set()
        try:
            await self.task
        finally:
            # Pull inboxes may contain expired fetch status messages. Unsubscribe
            # after processing stops, then flush acknowledgements before closing.
            await self.subscription.unsubscribe()
            await self.nc.drain()


async def subscribe(dsn, servers, subject, stream,
                    durable="argos-postgres", token=None, expected_user_id=None):
    async def error_cb(error):
        log.error("NATS error: %s", type(error).__name__)

    async def disconnected_cb():
        log.warning("NATS disconnected; reconnecting")

    async def reconnected_cb():
        log.info("NATS reconnected")

    credentials = json.loads(Path(os.environ['NATS_AUTH_FILE']).read_text()) if os.environ.get('NATS_AUTH_FILE') else {}
    nc = await nats.connect(
        **credentials,
        servers=servers, token=token, name="argos-mac-gps-ingest",
        max_reconnect_attempts=-1, reconnect_time_wait=2, connect_timeout=5,
        error_cb=error_cb, disconnected_cb=disconnected_cb,
        reconnected_cb=reconnected_cb,
    )
    try:
        js = nc.jetstream()
        try:
            await js.stream_info(stream)
        except NotFoundError:
            # Reject new publishes when full instead of evicting unprocessed data.
            await js.add_stream(name=stream, subjects=[subject], storage=StorageType.FILE,
                                max_bytes=1024 ** 3, max_msg_size=MAX_PAYLOAD_BYTES,
                                discard=DiscardPolicy.NEW)
        sub = await js.pull_subscribe(
            subject, durable=durable, stream=stream,
            config=ConsumerConfig(ack_policy=AckPolicy.EXPLICIT, ack_wait=120,
                                  max_ack_pending=1),
        )
        # Existing durable consumers must also uphold the acknowledgement contract.
        info = await sub.consumer_info()
        if info.config.ack_policy != AckPolicy.EXPLICIT:
            raise ValueError("durable consumer must use explicit acknowledgements")
    except Exception:
        await nc.close()
        raise
    stop = asyncio.Event()

    async def consume():
        while not stop.is_set():
            try:
                messages = await sub.fetch(1, timeout=1)
            except nats.errors.TimeoutError:
                continue
            for msg in messages:
                try:
                    if expected_user_id is not None and decode(msg.data).user_id != expected_user_id:
                        raise InvalidBatch("publisher is not allowed to write for this user")
                    result = await asyncio.to_thread(ingest, dsn, msg.data)
                except (InvalidBatch, SessionConflict) as exc:
                    # A TERM stops redelivery but retains the original in the stream.
                    log.error("Rejected stream sequence %s: %s", msg.metadata.sequence.stream, str(exc))
                    await msg.term()
                except (psycopg.Error, UnknownUser) as exc:
                    log.error("Write deferred for sequence %s: %s", msg.metadata.sequence.stream, type(exc).__name__)
                    await msg.nak(delay=5)
                else:
                    await msg.ack_sync()
                    log.info("Committed GPS session %s (%s points)",
                             result["session_id"], result["point_count"])

    task = asyncio.create_task(consume())
    log.info("Ready: stream=%s subject=%s durable=%s", stream, subject, durable)
    return Worker(nc, sub, task, stop)
