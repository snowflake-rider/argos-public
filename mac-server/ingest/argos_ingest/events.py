"""The ARGOS_EVENTS consumer: store each message in app.telemetry.

The stream carries video clip references (`argos.video.segment.available`).
Every delivered message is kept, including one that is not valid JSON: its
bytes go into raw_payload and the reason into error. The row is committed
before the message is acknowledged.
"""
import asyncio
from datetime import datetime, timezone
import json
import logging
import math
import uuid

import nats
import psycopg
from psycopg.types.json import Jsonb

from . import db
from .config import PI_DEVICES

COLUMNS = ('received_at', 'sample_time', 'record_id', 'kind', 'device', 'user_id',
           'stream', 'sequence', 'subject', 'event_id', 'payload', 'raw_payload', 'error')
INSERT = ('INSERT INTO app.telemetry (' + ','.join(COLUMNS) + ') VALUES ('
          + ','.join(['%s'] * len(COLUMNS)) + ')')


def reject_constant(value):
    """json.loads calls this for NaN and Infinity, which PostgreSQL JSON cannot hold."""
    raise ValueError('non-finite JSON number')


def decode(raw):
    """Parse message bytes. Returns (value, event_id, error).

    A usable message gives (dict, its event_id, None); anything else gives
    (None, None, reason).
    """
    try:
        value = json.loads(raw, parse_constant=reject_constant)
        if not isinstance(value, dict):
            raise ValueError('event must be an object')
        # PostgreSQL JSON/text cannot contain a NUL or unpaired surrogate.
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
        encoded.encode('utf-8')
        pending = [value]
        while pending:
            item = pending.pop()
            if isinstance(item, str) and '\x00' in item:
                raise ValueError('JSON contains a NUL character')
            if isinstance(item, dict):
                pending.extend(item.keys())
                pending.extend(item.values())
            elif isinstance(item, list):
                pending.extend(item)
        identity = value.get('event_id')
        if not isinstance(identity, str) or not 1 <= len(identity) <= 1024:
            raise ValueError('event_id required')
    except (ValueError, UnicodeError, RecursionError) as exc:
        return None, None, str(exc)[:256]
    return value, identity, None


def timestamp_ms(value):
    """A positive millisecond timestamp as a UTC datetime, otherwise None."""
    if type(value) not in (int, float):
        return None
    try:
        if not math.isfinite(value) or value <= 0:
            return None
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def project(subject, value, users):
    """Optional display columns; the complete JSON and original bytes are retained.

    `users` maps a Pi hostname to its rider's user_id. The Pis stopped
    publishing UWB, radar and LoRa on 2026-10-12, so only video clip references
    are recognised; anything else is kept as 'other'.
    """
    value = value if isinstance(value, dict) else {}
    kind, device = 'other', None
    sample = timestamp_ms(value.get('observed_at_ms'))
    if subject.endswith('.video.segment.available'):
        kind = 'video'
        # A clip's source is named after the Pi that filmed it, e.g. "pi0805-webcam".
        source = value.get('source')
        if isinstance(source, str):
            device = next((d for d in PI_DEVICES if source.startswith(d + '-')), None)
        if isinstance(value.get('started_at'), str):
            try:
                stamp = datetime.fromisoformat(value['started_at'])
                sample = stamp.astimezone(timezone.utc) if stamp.tzinfo else None
            except ValueError:
                pass
    return {'kind': kind, 'device': device, 'user_id': users.get(device), 'sample_time': sample}


def event_row(stream, sequence, subject, value, identity, raw, error, received, projection):
    """The INSERT values for one message, in COLUMNS order."""
    row = dict.fromkeys(COLUMNS)
    row.update(projection)
    row.update(received_at=received, record_id=uuid.uuid4(), stream=stream,
               sequence=sequence, subject=subject, event_id=identity,
               payload=Jsonb(value) if value is not None else None,
               raw_payload=raw, error=error)
    return tuple(row[c] for c in COLUMNS)


def store(stream, sequence, subject, raw, dsn):
    """Store one delivered message. Returns False when it was stored before."""
    value, identity, error = decode(raw)
    with db.connect(dsn) as conn:
        conn.execute("SET LOCAL statement_timeout='10s'")
        db.lock_telemetry_inserts(conn)
        # A redelivery of a stored message: same stream and sequence.
        if conn.execute('SELECT 1 FROM app.telemetry WHERE stream=%s AND sequence=%s',
                        (stream, sequence)).fetchone():
            return False
        # The publisher sent the same event twice: same subject and event_id.
        if identity:
            old = conn.execute(
                'SELECT raw_payload FROM app.telemetry WHERE subject=%s AND event_id=%s',
                (subject, identity)).fetchone()
            if old:
                if bytes(old[0]) == raw:
                    return False
                # Same identity, different content: keep both and mark the later one.
                error, identity = 'conflicting event identity', None
        # Pi hostname -> user_id, for each Pi assigned to exactly one rider.
        users = dict(conn.execute(
            'SELECT userpi,min(user_id) FROM app.users WHERE userpi IS NOT NULL '
            'GROUP BY userpi HAVING count(*)=1'))
        projection = project(subject, value, users)
        if projection['user_id'] is not None:
            db.lock_user(conn, projection['user_id'])
        received = conn.execute('SELECT clock_timestamp()').fetchone()[0]
        conn.execute(INSERT, event_row(stream, sequence, subject, value, identity,
                                       raw, error, received, projection))
    return True


async def process_message(msg, stream, dsn):
    """Store one message and acknowledge it; ask for redelivery if either fails."""
    try:
        await asyncio.to_thread(store, stream, msg.metadata.sequence.stream,
                                msg.subject, msg.data, dsn)
        await msg.ack_sync()
    except (psycopg.Error, nats.errors.Error):
        logging.exception('Telemetry commit/ack deferred')
        await msg.nak(delay=5)


async def consume(js, stream, durable, stop, dsn):
    """Process messages of an existing durable consumer until `stop` is set."""
    sub = await js.pull_subscribe_bind(stream=stream, durable=durable)
    try:
        while not stop.is_set():
            try:
                messages = await sub.fetch(1, timeout=1)
            except nats.errors.TimeoutError:
                continue
            for msg in messages:
                await process_message(msg, stream, dsn)
    finally:
        await sub.unsubscribe()
