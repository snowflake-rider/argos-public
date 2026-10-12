"""Store non-GPS messages in telemetry; commit before acknowledging JetStream."""
import asyncio
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import signal
import uuid

import nats
import psycopg
from psycopg.types.json import Jsonb


COLUMNS = ('received_at', 'sample_time', 'record_id', 'kind', 'device', 'user_id',
           'stream', 'sequence', 'subject', 'event_id', 'payload', 'raw_payload', 'error')
INSERT = ('INSERT INTO app.telemetry (' + ','.join(COLUMNS) + ') VALUES ('
          + ','.join(['%s'] * len(COLUMNS)) + ')')


def reject_constant(value):
    raise ValueError('non-finite JSON number')


def decode(raw):
    value, identity, error = None, None, None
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
        value, identity, error = None, None, str(exc)[:256]
    return value, identity, error


def timestamp_ms(value):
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

    The Pis stopped publishing UWB, radar and LoRa on 2026-10-12, so only video
    clip references are recognised; anything else is kept as 'other'.
    """
    value = value if isinstance(value, dict) else {}
    kind, device = 'other', None
    sample = timestamp_ms(value.get('observed_at_ms'))
    if subject.endswith('.video.segment.available'):
        kind = 'video'
        source = value.get('source')
        device = next((d for d in ('pi0805', 'pi2304')
                       if isinstance(source, str) and source.startswith(d + '-')), None)
        if isinstance(value.get('started_at'), str):
            try:
                stamp = datetime.fromisoformat(value['started_at'])
                sample = stamp.astimezone(timezone.utc) if stamp.tzinfo else None
            except ValueError:
                pass
    return {'kind': kind, 'device': device, 'user_id': users.get(device), 'sample_time': sample}


def event_row(stream, sequence, subject, value, identity, raw, error, received, users):
    row = dict.fromkeys(COLUMNS)
    row.update(project(subject, value, users))
    row.update(received_at=received, record_id=uuid.uuid4(), stream=stream,
               sequence=sequence, subject=subject, event_id=identity,
               payload=Jsonb(value) if value is not None else None,
               raw_payload=raw, error=error)
    return tuple(row[c] for c in COLUMNS)


def connect(dsn=None):
    if dsn is not None:
        return psycopg.connect(dsn, connect_timeout=5)
    return psycopg.connect(dbname=os.environ.get('PGDATABASE', 'argos'),
                          user=os.environ['POSTGRES_USER'],
                          password=os.environ['POSTGRES_PASSWORD'], connect_timeout=5)


def store(stream, sequence, subject, raw, dsn=None):
    # Retired task-result subjects must never re-enter the sensor database.
    if '.ai.' in subject or stream.startswith('ARGOS_AI_'):
        return False
    value, identity, error = decode(raw)
    with connect(dsn) as db:
        db.execute("SET LOCAL statement_timeout='10s'")
        # Keep existing event retry semantics across Timescale partitions.
        # Consumer instances serialize delivery identity checks.
        db.execute('SELECT pg_advisory_xact_lock(8767,72)')
        if db.execute('SELECT 1 FROM app.telemetry WHERE stream=%s AND sequence=%s',
                      (stream, sequence)).fetchone():
            return False
        if identity:
            old = db.execute('SELECT raw_payload FROM app.telemetry WHERE subject=%s AND event_id=%s',
                             (subject, identity)).fetchone()
            if old:
                if bytes(old[0]) == raw:
                    return False
                error, identity = 'conflicting event identity', None
        users = dict(db.execute('SELECT userpi,min(user_id) FROM app.users WHERE userpi IS NOT NULL GROUP BY userpi HAVING count(*)=1'))
        owner = project(subject,value,users)['user_id']
        if owner is not None:
            db.execute('SELECT pg_advisory_xact_lock(8767,%s)',(owner,))
        received = db.execute('SELECT clock_timestamp()').fetchone()[0]
        db.execute(INSERT, event_row(stream, sequence, subject, value, identity,
                                    raw, error, received, users))
    return True


async def process_message(msg, stream, dsn=None):
    try:
        await asyncio.to_thread(store, stream, msg.metadata.sequence.stream,
                                msg.subject, msg.data, dsn)
        await msg.ack_sync()
    except (psycopg.Error, nats.errors.Error):
        logging.exception('Telemetry commit/ack deferred')
        await msg.nak(delay=5)


async def consume(js, stream, durable, stop, dsn=None):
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


async def run():
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    # Schema changes belong to explicit migrations, never consumer startup.
    with connect() as db:
        db.execute('SELECT ' + ','.join(COLUMNS) + ' FROM app.telemetry LIMIT 0')
    nc = await nats.connect(os.environ['NATS_URL'],
        **json.loads(Path(os.environ['NATS_AUTH_FILE']).read_text()), max_reconnect_attempts=-1)
    try:
        js = nc.jetstream()
        await consume(js, 'ARGOS_EVENTS', 'events-postgres', stop)
    finally:
        await nc.drain()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
