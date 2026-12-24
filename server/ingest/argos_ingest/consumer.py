"""One rider's GPS consumer: take a message from JetStream, store it, acknowledge it.

A message is acknowledged only after its points are committed, so nothing is
lost if the database or this process stops in between.
"""
import asyncio
from dataclasses import dataclass
import logging

import nats
from nats.js.api import AckPolicy, ConsumerConfig
from nats.js.errors import NotFoundError
import psycopg

from .decoder import InvalidBatch, decode
from .store import SessionConflict, UnknownUser, ingest

log = logging.getLogger(__name__)


@dataclass
class Worker:
    """A consumer with a broker subscription and a task waiting for permission to fetch."""
    nc: object
    subscription: object
    task: asyncio.Task
    stop: asyncio.Event
    ready: asyncio.Event

    def start(self):
        self.ready.set()

    async def close(self):
        self.stop.set()
        self.ready.set()  # Release a paused task so it exits without fetching.
        try:
            await self.task
        finally:
            # Pull inboxes may contain expired fetch status messages. Unsubscribe
            # after processing stops, then flush acknowledgements before closing.
            await self.subscription.unsubscribe()
            await self.nc.drain()


async def handle(msg, dsn, expected_user_id):
    """Store one message, then tell JetStream what to do with it."""
    sequence = msg.metadata.sequence.stream
    try:
        batch = decode(msg.data)
        if expected_user_id is not None and batch.user_id != expected_user_id:
            raise InvalidBatch("publisher is not allowed to write for this user")
        result = await asyncio.to_thread(ingest, dsn, batch)
    except (InvalidBatch, SessionConflict) as exc:
        # The message can never be stored. TERM stops redelivery; the original
        # stays in the stream.
        log.error("Rejected stream sequence %s: %s", sequence, str(exc))
        await msg.term()
    except (psycopg.Error, UnknownUser) as exc:
        # The database is unavailable or the user is not registered yet: try again.
        log.error("Write deferred for sequence %s: %s", sequence, type(exc).__name__)
        await msg.nak(delay=5)
    else:
        await msg.ack_sync()
        log.info("Committed GPS session %s (%s points)",
                 result["session_id"], result["point_count"])


async def subscribe(dsn, servers, credentials, subject, stream, durable, expected_user_id=None, *, autostart=True):
    """Connect to the broker and return a Worker for `stream`.

    The stream must already exist (server/nats/setup.py creates it); the
    durable consumer is created here when missing. `credentials` is the user
    and password of the broker login. With `expected_user_id`, a batch for any
    other user is rejected. With autostart=False, fetching waits for Worker.start().
    """
    async def error_cb(error):
        log.error("NATS error: %s", type(error).__name__)

    async def disconnected_cb():
        # NATS also calls this on a deliberate close.
        if nc.is_reconnecting:
            log.warning("NATS disconnected, reconnecting")

    async def reconnected_cb():
        log.info("NATS reconnected")

    nc = nats.NATS()
    try:
        await nc.connect(
            **credentials,
            servers=servers, name="argos-mac-gps-ingest",
            max_reconnect_attempts=-1, reconnect_time_wait=2, connect_timeout=5,
            error_cb=error_cb, disconnected_cb=disconnected_cb,
            reconnected_cb=reconnected_cb,
        )
        js = nc.jetstream()
        try:
            await js.stream_info(stream)
        except NotFoundError:
            raise RuntimeError(f"JetStream stream {stream} does not exist; "
                               "create it with server/nats/setup.py") from None
        # One message at a time, redelivered if not acknowledged within two minutes.
        sub = await js.pull_subscribe(
            subject, durable=durable, stream=stream,
            config=ConsumerConfig(ack_policy=AckPolicy.EXPLICIT, ack_wait=120,
                                  max_ack_pending=1),
        )
        # Existing durable consumers must also uphold the acknowledgement contract.
        info = await sub.consumer_info()
        if info.config.ack_policy != AckPolicy.EXPLICIT:
            raise ValueError("durable consumer must use explicit acknowledgements")
    except (Exception, asyncio.CancelledError):
        await nc.close()
        raise
    stop = asyncio.Event()
    ready = asyncio.Event()
    if autostart:
        ready.set()

    async def consume():
        await ready.wait()
        while not stop.is_set():
            try:
                messages = await sub.fetch(1, timeout=1)
            except nats.errors.TimeoutError:
                continue
            for msg in messages:
                if stop.is_set():
                    # The matcher is stopping. Return this late delivery to
                    # JetStream so the next startup can process it.
                    await msg.nak()
                    return
                await handle(msg, dsn, expected_user_id)

    task = asyncio.create_task(consume())
    log.info("Ready: stream=%s subject=%s durable=%s", stream, subject, durable)
    return Worker(nc, sub, task, stop, ready)
